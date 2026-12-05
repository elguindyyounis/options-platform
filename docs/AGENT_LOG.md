# Agent log

Append-only. One entry per agent run: date, what changed, what was verified, what was not.


## 2026-12-02 (scheduled follow-up): lab-lane signals fired but every entry was skipped; skip now says why

* Live check 13:30 New York (build 47c5a44, #169 live): the lab lanes' signals DID fire (gap-go short 10:03 on AVGO,
  GOOGL, NVDA, TSLA; orb-30 short 10:34 on AVGO, QQQ) and every entry was skipped "no put met the expiry, spread and open
  interest limits". Not believable for NVDA/TSLA/QQQ 7-14 DTE puts, but the cause is not visible from here: the own
  IBKR feed quotes only the 3 strikes nearest spot in the one expiry nearest 14 DTE, open interest is filled from Yahoo
  only for some rows (e.g. SPY 11 of 24), and volume may be missing on streamed rows.
* `optionlanes.why_no_pick`: a skipped entry now lists how many contracts were in the window and which limit removed
  each (no bid/ask, ask cap, spread, open interest unknown/low, volume unknown/low, strike), the DTEs the chain had, and
  the source. Every lane gets it. Test added. Next check reads these at the 2026-12-03 open and fixes the real cause.
* Merged by the agent (owner: fix your own failures; rule 6).

## 2026-12-02 (scheduled follow-up, owner conversation): lab lanes skipped their own signals (own bug, fixed)

* 11:16 New York, first session of `lab-gap-go-short` and `lab-orb-30-short`: both active, 0 trades, and no way to see
  why (their checks were stored but not shown).
* Cause found in code: each check looked only at the NEWEST completed bar. Both setups fire once a day on the first bar
  beyond a level, so when two bars arrived between checks, or bars came late in a batch (5-minute bars for the 6
  non-core names come from Yahoo when the IBKR share is used: 63 refusals in 10 minutes), the signal bar was never seen
  again. Fix: every bar since the last finished one is examined (fresh ones only, 30 minutes); the first signal is tried,
  retried up to 3 checks. `GET /api/lab-lanes` now shows each lane's `last_check` and `last_tried`.
* Regression test replays it (signal on the 10:00 bar, checked at 10:10 with the 10:05 bar newest); it fails on the old
  code. Not verified live: whether today's names did break their opening range before this reaches the Mac.
* Merged by the agent (owner standing instruction: fix your own failures; rule 6).

## 2026-12-02 (owner conversation follow-up): the nightly lab run never fired (own bug, fixed); first lab lanes promoted

* 16:46 New York 2026-12-01: the newest intraday-lab report was still the 12:57 one, so the first after-close run had not
  happened (cause not visible: errors were stored but not shown; the per-day flag was also wrong, see below). Started it
  by hand (`POST /api/intraday-lab/run`, 1,440 random runs): **2 candidates, promoted automatically as paper lanes**:
  `lab-gap-go-short` (holdout 22 trades on 9 days, +0.97%/trade, PF 3.6, p 0.0007) and `lab-orb-30-short` (120 trades
  on 18 days, +0.36%/trade, PF 2.2, p 0.0007). Both buy 7-14 DTE puts. Holdout 2026-11-05..12-01 was a falling market.
* Fix: the run is due when the newest report predates today's 16:15 New York cutoff (a midday run no longer uses up
  the after-close slot); a failed run retries after 30 minutes; `GET /api/intraday-lab` now shows `error` and
  `last_attempt_at`. Regression tests replay the 2026-12-01 timeline and a failing run.
* Merged by the agent with the owner in the conversation (rule 6).

## 2026-12-02 (owner conversation): the lab's random baseline could never be passed (own bug, fixed)

* First real intraday-lab run on the Mac (00:57 Bangkok; 60 sessions 2026-09-08..12-01, 12 names): 0 candidates. Several
  put setups did well in the holdout (gap-go short +0.97%/trade, PF 3.6, 22 trades; orb-30 short +0.37%, PF 2.2, 119;
  prior-day-break short +0.13%, PF 1.47, 93) but were rejected with p = 0.005 against a bar of 0.0028.
* Cause: 200 random runs make the smallest possible p 1/201 = 0.005, so no setup could ever clear the Bonferroni bar for
  18 setup-directions. Fix: `repeats_for(alpha)` uses at least 4/alpha runs (1,440 here). The bar (alpha) is unchanged.
  This criterion was changed after seeing results; it is a resolution bug, not a new bar, and is disclosed here.
* Regression test: the smallest possible p must sit under half the bar for the full setup list. Note for the future:
  check that every pass rule can actually be met before the first real run.
* Merged by the agent with the owner in the conversation (rule 6).

## 2026-12-02 (owner conversation): the platform promotes and pauses its own paper lanes

* Owner: "You should approve on your own to see if it works or not ... if it doesn't work fix it" and "if you're
  failing fix your own code and do better next time". Both recorded in CLAUDE.md ("Automation and ownership").
* `lab_lanes.py`: each intraday-lab CANDIDATE becomes a paper options lane (`lab-<setup>[-long|-short]`) with no owner
  step; it trades on the setup's own signal (same code as the backtest, on stored plus today's bars), exits on the
  setup's own rule, flat by 15:50, 60% premium stop, the lab's cheaper option (0-2 or 7-14 DTE), $1,000 a trade, at
  most 2 open. Paused automatically after 20 closed trades not positive after fees, or 2 lab runs in a row that reject
  it; never re-promoted. `engine.maybe_intraday_lab` runs the lab each New York day after 16:15 (and once if it never
  ran). `GET /api/lab-lanes`.
* Own bug fixed while testing: the ORB signal waited for a second bar, so live it would have entered at 09:40, not the
  published 09:35. Backtest results are unchanged (every backtest day has the bar).
* Tests: 6 new (promotion, demotion by lab and by results, no re-promotion, a full paper trade on the setup's own stop,
  a paused lane still flattening). Not verified: live on the Mac.
* Merged by the agent with the owner in the conversation (rule 6).

## 2026-12-02 (owner conversation): published SPY/QQQ strategies in the intraday lab

* Owner: "so many trading bots focus on QQQ or SPY with a well proven known strategy, we shouldn't be reinventing the
  wheel". Added to `intraday_lab.PUBLISHED`, rules as published:
  - 5-minute opening-range breakout (Zarattini & Aziz 2023, SSRN 4416622): the first bar's direction at 09:35, doji
    skipped, stop at the first bar's low or high, 10R target, else out at the close.
  - Noise-area intraday momentum (Zarattini, Aziz & Barbon 2024, SFI RP 24-97): boundaries from the open (gap-adjusted
    with the prior close) and the 14-session mean move to each time of day, checks at HH:00/HH:30, VWAP trailing stop,
    out at the close. 5-minute bars instead of the paper's 1-minute; sizing (vol target, leverage) not modelled: the
    lab judges the move per trade.
* Both run on SPY and QQQ, long and short judged together, against a same-entries coin-flip-direction baseline.
* Options cost bar revised before the first real run: the cheaper of 0-2 DTE and 7-14 DTE for each trade's hold (the
  first version priced every hold as a 0-2 day option, which no all-day strategy could pass).
* Tests: 4 new (published rules, 14-session boundaries, half-hour checks, baseline type, cost bars). Not verified: a
  real run (needs the Mac); how far 5-minute bars differ from the papers' 1-minute results.

## 2026-12-02 (owner conversation): simplify, step 1, losing lanes paused

* Owner approved the simplification (SPY/QQQ plus published strategies; everything else off or record-only) and asked to
  keep an options lane on single names and the lanes that are "almost there".
* `lane_control.py`: `swing-options-aggr` (-$10,032), `swing-options-base` (0 closed), `swing-pullback` (1 win in 12,
  -$1,105) and `shortterm-ema9-vwap` (33 trades, -$16) open no new trades. Open trades keep their normal exits. Shown as
  `paused` on `/api/optlanes` and `/api/alltrades`. `OPTPLAT_PAUSED_LANES` can pause more, never unpause these.
  Pausing only removes entries (tightening).
* Kept running unchanged: short-term options aggr/base/frozen, 10x challenge, $1,000 account, flow options (single
  names, FL1), the main account (owner 2026-11-30: both books stay), the committee as it is.
* Tests: lane-logic tests run with the owner pauses lifted (`tests/conftest.py`); `tests/test_lane_control.py` keeps
  them and checks a paused lane opens nothing and still closes on its stop. 1210 pass. Not verified: live on the Mac.
* Merged by the agent with the owner in the conversation (rule 6).

## 2026-12-02 (owner conversation): intraday strategy lab; the current rules fail a backtest

* Owner: test "if you buy at this time with this strategy, are we profitable?" on price history before paper trading,
  and look beyond EMA9/VWAP. Agreed: that should have come first.
* Evidence first: the daily lab (`lab.py`) had never been run. Run on the Mac (12 core names, 1 year): all 4 daily long
  setups rejected; none beat random entries. TradingView backtest of the live short-term rule (EMA9 crosses VWAP, 6
  months of 5-minute bars, long only): SPY 133 trades +0.5%, QQQ 124 trades -4.6%, NVDA 115 trades -9.3%.
* `intraday_lab.py`: 8 setups (control EMA9/VWAP, opening-range breakout, VWAP trend pullback, VWAP stretch reversion,
  gap and go, gap fade, prior-day high/low break, late-day momentum), each long and short, ATR stops/targets, flat at
  15:50, stop before target. Pass rules declared in the module docstring before any real run. Bars: stored plus a 60-day
  download (research history only; orders and lane fills still use IBKR quotes), stored so the history grows.
  `intraday_bars` now keeps 400 days (was 30) because the lab needs history; the Kronos test was updated to match.
* 13 new tests, including a planted pattern that must pass and "long on up days" that must not be credited.
  1200 tests pass. Not verified: a real run (needs the Mac); download speed and Yahoo's 5-minute limits on the Mac.
* Merged by the agent with the owner in the conversation (owner: "we can go with what you suggested", rule 6).

## 2026-12-01 (owner conversation): Kronos shadow forecaster and K1

* Owner asked whether the candlestick repo he shared (github.com/shiyu-coder/Kronos) is used: it was not. It is a
  forecasting foundation model (MIT, Kronos-small 24.7M parameters), not a pattern reader. Owner agreed to a record-only trial.
* `kronos_shadow.py`: stores completed 5-minute bars of the six short-term names (`intraday_bars`, 30 days), forecasts the
  close 30 minutes ahead from up to 400 stored bars in a background thread (`kronos_forecasts`), scores against the stored
  target bar. K1 registered in code and `docs/EVOLUTION_PLAN.md` before any forecast. Off unless `OPTPLAT_KRONOS=1`;
  PyTorch and Kronos are not platform dependencies (`deploy/install_kronos.sh`). `GET /api/kronos` (token required).
* No order, risk, lane rule or auth change. 14 new tests. A smoke run with the real Kronos code (random weights; this
  workspace cannot reach Hugging Face) recorded a forecast through the real pipeline.
* Not verified: the real Kronos-small weights, CPU time per forecast on the Mac, the install script on macOS.

## 2026-11-30: FL1, a pre-registered test for the unusual-flow option lane (with the owner)

* Owner asked for flagged flow to be tested as its own trade source. That lane already exists (`flow-options`) but had
  made 0 trades: the scanner's first real unusual sightings are from Nov 27 (40 contracts) and the lane needs the next
  day's open interest, so its first possible entries are the Nov 30 open. It was never registered for a test.
* FL1 (`lane_hypotheses.py`, `docs/EVOLUTION_PLAN.md`): positive expectancy per trade after recorded fees and a further 2
  points of premium; trades from 2026-11-30; fixed sample 40 observations, >= 10 names and >= 10 days; the SW1/ST1 bar at
  95%. FL1 is its own family, so SW1/ST1's Bonferroni correction is unchanged (test pins it). Baseline zero is stricter
  than random long options.
* Two existing assertions updated because the behaviour changed on purpose: `report()` now lists FL1 after SW1/ST1, and
  the flow lane's `hypothesis` on All trades is FL1 instead of none. 6 new tests. 1102 tests pass.
* Not verified: any flow-lane trade (none yet); the Lanes page in a browser.
* Merged by the agent on the owner's instruction in the conversation ("Okay merge", rule 6).

## 2026-11-30: outcome scoring no longer rejects snapshots whose download finished after the cycle began (with the owner)

* Found while reviewing the Agents page: only 2 committee votes had ever been scored and weights had not moved since Nov 12.
  `/api/journal/summary` on the Mac showed about 90% of 4h and 24h forward returns UNOBSERVABLE across every disposition.
* Cause: recorded snapshots carry `recorded_at` = the cycle start and `as_of` = when the download finished. `forward_return`
  (and `study_signal`) re-ran the quality gate against `recorded_at`, so any download finishing more than the 5 s skew later
  was rejected as FUTURE_TIMESTAMP. The same bug was fixed on the live path in `engine._vet` on 2026-11-25.
* Fix: `journal.read_moment` judges a snapshot at its own `as_of` when that is within one cycle (300 s) after `recorded_at`;
  anything further ahead is still rejected, stale checks are unchanged. No safety control is touched (scoring only).
* 4 new tests; the main one fails on the old code. 1096 tests pass. Not verified: the real rescored numbers on the Mac
  (needs the server to pick up the change); some UNOBSERVABLE outcomes are genuine gaps (votes after ~12:00 ET land after the
  close at 4h, the Nov 27 half day).
* Merged by the agent on the owner's instruction in the conversation ("Okay merge", rule 6).

## 2026-11-28: committee room and committee debate (owner request, chat session)

* Owner decisions, 2026-11-28: unusual-options flow starts at weight 0.50 (was 0.25; support stays off until the tracker
  shows flagged flow pays), and the debate switches itself between shadow and active by a pre-registered rule; the owner
  does not want to make that call.
* Agents page: a Committee room retells each vote as a conversation (chair, each advisor once, round two, ruling) and says
  plainly that advisors read the same snapshot and do not hear each other in round one.
* `debate.py`: five challenge rules (skeptic: break-even move above a one-SD move; volatility: IV/RV >= 1.3; flow against;
  an event inside the hold; spread >= 5%). The challenged supporter holds at confidence >= 0.75, otherwise its confidence is
  halved. A debate only lowers support, so it can stop or shrink a trade, never start or grow one (property test over 400
  random panels). Both votes are journalled; agents are still scored on their opening vote.
* Switch (pre-registered before any outcome): shadow -> active after >= 30 changed votes with matured 4h outcomes whose mean is
  below zero with a day-clustered t <= -2 and both halves below zero; active -> shadow when the newest 30 no longer lose on
  average. Runs inside `committee.learn`, state key `debate_mode`.
* 1061 tests pass. Not verified: any real outcome (no changed votes scored yet), the page in a browser.

## 2026-11-27: next-session plan names unverified IBKR chains as the block (with the owner)

* On IBKR data `pick_contract` refuses every unverified chain by design (owner decision pending on per-contract verification),
  so the plan said "no contract met the expiry, spread and open-interest limits" for a different reason. It now says the IBKR
  quote time is not verified. Wording only; 977 tests pass (1 new). Merged by the agent with the owner in the conversation.

## 2026-11-27: lanes and the scanner judge a chain against the clock when it arrives (with the owner)

* At today's open (09:37 ET) both swing option lanes refused every chain as FUTURE_TIMESTAMP and bought nothing; the
  next-session plan had predicted the block. The Mac clock was checked and is within a second of a synced clock. Cause: a lane
  takes `now` once when its check starts, then reads up to 8 chains in a row; the IBKR feed stamps each chain when its quotes
  arrive, so a read finishing more than 5 s after the check began looked "ahead of the clock". `engine._vet` was fixed for the
  same thing on 2026-11-25 (#67), but option lanes, the scanner and the next-session preview were not.
* Fix: those three compare with `max(now, clock())`, as `_vet` does. The 5 s tolerance is unchanged and a quote truly ahead of
  the clock is still refused (tested). A test with a 30 s chain read fails before the fix and passes after.
* Cost of the bug: the two swing lanes judged the 2026-11-25 bar today, so its 16 signals are spent and will not retry.
* 946 tests pass. Merged by the agent with the owner in the conversation (rule 6 owner decision 2026-11-27).

## 2026-11-27: "Next open" page with certainty tiers and planned vs taken (with the owner)

* The owner asked whether the planned trades are 100% and whether the plan has to sit on the Desk. Neither: each plan line now
  has a tier (Will sell: fixed by the bar or calendar; Likely sell: premium stop/target, depends on the opening bid; Likely buy:
  within the lane's first 3 tries with a contract picked; Possible buy: no usable contract yet or below the cut; Won't trade:
  blocked), each buy carries its rank in the lane's own try order, and the plan moved to its own daily tab "Next open". The Desk
  keeps one line linking to it.
* Each refresh also keeps the plan under its session date. `GET /api/next-session/review` compares every started session's plan
  with the lane trades opened or closed that New York day (taken or not, same contract or not, trades taken without a plan) and
  sums hit rates by tier, so the owner can see over time how far to trust the preview.
* Nav test updated for the deliberate new page (13 pages); no test weakened. 944 tests pass (8 new). Preview and review only:
  no order, limit, default, broker path or auth touched.
* Not verified before merge: real sessions (the first review needs today's open).
* Merged by the agent with the owner in the conversation (rule 6 owner decision 2026-11-27).

## 2026-11-27: next-session plan on the Desk (with the owner)

* The owner asked how to know what the platform will trade after a weekend, a holiday or overnight. New `nextsession.py`:
  while the market is closed (20 minutes after a close, once per closed period) the engine replays the swing lanes' own
  rules on the newest completed daily bar and the last saved quotes: which contracts each swing option lane and the share
  swing lane would buy at the next open, which held trades are due to sell and why, and which signals are blocked and why.
  Lanes that decide during the session (short-term, challenge, flow, main account) are listed with when they decide.
* No side effects: it never opens or closes a lane trade, never writes a lane's "bar judged" key, places no order and
  touches no limit, default, broker path or auth. `GET /api/next-session` and `POST /api/next-session/refresh` (token checked).
  Desk card "Next session", text-only DOM.
* Verified: 936 tests pass (12 new). A test shows the preview names the same contract the lane then buys at the open.
* Not verified: real data on the Mac at the time of writing; a weekend gap or news can change what the lane does at the open.
* Merged by the agent with the owner in the conversation (rule 6 owner decision 2026-11-27).
* Follow-up the same day (#95 below): on the Mac before the open every chain read failed the data-quality gate, so the plan showed
  62 blocked signals. Off-hours chain problems now QUEUE a signal for the open (in the lane's own order, counting toward its
  8 chain reads) instead of blocking it, and the read cap is named correctly (it was labelled as the 3-entry cap).

## 2026-11-13: tracker splits flagged contracts by size of open interest (daily challenger)

* Alerter unchanged since `9210fd8`. Read its `storage.py` and `data_sources.py` (notes in `docs/COMPARISON_ALERTER.md`).
* Challenge 7: the tracker's only open-interest split was "under 10" vs "established", so it could not show whether a volume/OI
  flag over a small base behaves differently. Added a display-only `oi_size` feature (Zero, 1 to 9, 10 to 19, 20 to 99,
  100 to 499, 500 or more, Missing), cut where the alerter's score cap (under 20) and entry gate (100) cut. It rides the existing
  group table and the 20-mark minimum before any group becomes a finding. Marks taken earlier show as "Unknown".
* No lane, risk limit, default, order path or auth was touched. 552 tests pass (12 new).
* Not verified: any real result (the tracker has no real marks I can see; the owner's database is on their Mac), the dashboard
  rendering of the new rows in a browser (the table builds groups generically, no JS changed), the alerter's tests.
* Branch is based on `agent/2026-11-13-lane-stress-pnl`, the newest branch holding these docs; `main` does not have them yet.

## 2026-11-13: stressed exit beside the bid exit in lane summaries (daily challenger)

* Alerter unchanged since `9210fd8`. Read its `agents.py` and `core.py` (notes added to `docs/COMPARISON_ALERTER.md`); the
  local model there can only tighten, and thin contracts have score caps. Logged challenge 7 (tiny open interest vs the volume/OI flag).
* Challenge 4: headline lane P&L assumed the bid at exit, which flatters big sizes. `post_mortem` now also stores `stress_net`
  (money). `lane_report` adds `stress_pnl` per closed trade and `stress_trades`, `stress_bid_pnl`, `stress_pnl` to the summary, over
  only the trades that have a stressed figure so both totals cover the same trades. The Options page shows "Realized, harder exit".
  `realized_pnl`, what lanes trade, risk limits and defaults are untouched; share lanes show n/a.
* 540 tests pass (3 added, none changed or removed).
* Not verified: the new tile in a browser; behaviour on the owner's real data (I cannot see their database). The stressed price
  is a pessimistic model from volume, open interest and spread, not a fill. Older trades without a post-mortem are not counted.

## 2026-11-13: readable contracts, one Trades page, options tracker, sector rotation, Research summary, Desk redesign

* Owner asked (voice) for: single stocks and sector rotation, a better UX, contracts shown as "SPY call 751 · Dec 11", every lane's
  trades on the Trades page with an options/shares sort, a tracker for what makes an option unusual, an options agent, and a
  Research page that shows what was learned and whether it is improving. "Spineless decisions" was read as the SPY/QQQ-only decisions.
* Contract names: `contracts.py` and a client-side OCC parser; also fixed days-to-expiry showing "unknown" for padded OCC symbols.
* `GET /api/alltrades` merges the options account, five option lanes, the 10x challenge and both share lanes; the page filters by
  options or shares and by lane and sorts every column. Lane trades open inline, account trades open the order trail.
* `tracker.py`: every flagged contract is re-read on later scans and marked at 1, 3 and 7 trading days (ask in, bid out, plus the
  underlying's move in the helpful direction), grouped by what was known at the flag. Groups under 20 marks are labelled too few.
  `GET /api/tracker`, a Tracker page listing the exact criteria for "unusual". This is challenge 1 in `docs/CHALLENGES.md`, in part.
* Options agent: the committee already had agents; what was missing was one that reads flagged flow on the candidate's own name.
  Added `flow`, which can only OPPOSE (low confidence, starts at a quarter of normal weight). When flow agrees it records
  `would_support` and does nothing, so it cannot add conviction or loosen entries. Letting it support is left to the owner.
* `rotation.py` and Market, Sector rotation: each sector's share of dollar volume across days from stored scans. Needs scans from
  two or more trading days. Controls got a sector picker that fills the watchlist box with a sector's four most traded names;
  nothing is saved until Save settings. The 20-name cap, risk limits and defaults (SPY, QQQ) are unchanged.
* `learning.py` and the Research page: older half against newer half of closed trades (no verdict under 20 each), lessons labelled
  pattern, anecdote or lead, agent weights, a timeline. `GET /api/learning`.
* Owner asked for restart-on-update. `watch.sh` follows the current branch (fast-forward only, refuses with local edits or local commits,
  never touches main unless you are on it), restarts the platform and keeps one dashboard token in `.venv/.optplat_token` (mode 600) so
  the open page stays connected. `run.sh` now lets `OPTPLAT_OPEN_BROWSER` be overridden so restarts do not open new tabs. 4 tests use
  throwaway git repos and a fake run command. Not verified on macOS or with the real `./run.sh`. Trade-off: pushed code runs unreviewed.
* Desk redesigned: large account value, open positions as cards with a stop-to-target ladder, a decisions feed.
* Owner follow-up: the Desk now has an "All accounts and lanes" block (options account, every option lane, the 10x challenge, both share lanes,
  and a total) so lane results are visible on the front page. It reuses `/api/alltrades`; no new backend. The total adds simulated dollars from
  lanes with different sizes and is labelled as not an account balance. Checked in headless Chromium on demo data at desktop and phone width.
* 537 tests pass. Checked in headless Chromium on fictional demo data only (dark, phone width, every page, no script errors).
  I updated one existing test, the nav list, because a Tracker page was added; no test was weakened or removed.
* Not verified: any of this on the owner's Mac or live Yahoo data; the tracker and rotation need several real trading days to
  show anything; single stocks have not been run through the engine (earnings handling is the events agent's existing behaviour).

## 2026-11-14: folded the open branches into agent/integration (owner present)

* Merged `agent/2026-11-14-gex-display` (PR #4; carries the daily-challenger, tracker, rotation and Desk work) and
  `agent/2026-11-13-reliability-and-ports` (adds `watch.sh`) into `agent/integration`. Conflicts were docs only; I kept both sides.
* Not merged: PR #3 (`agent/2026-11-10-quote-recorder`). It is an older copy of the recorder that integration already has
  in a newer form, and it conflicts in `engine.py`, `store.py` and tests. Owner may close it.
* Nothing was merged into `main`, per the earlier owner decision and CLAUDE.md rule 6.
* Verified: 560 tests pass. Not verified: `watch.sh` on the owner's Mac.

## 2026-11-14: recorded the owner's standing direction (owner present, docs only)

* Added "Standing direction: research first, broker last" and a broker-readiness checklist to `docs/BACKLOG.md`.
  Docs only: no code, risk policy or tests changed. Not verified: nothing to verify beyond the text.

## 2026-11-13: frozen baseline lane (challenge 3, scheduled run)

* Added `FROZEN_BASELINE` in `optionlanes.py`: a lane written out in full (not derived from `SHORT_BASE`) so tuning
  the base lane cannot move the yardstick. `FROZEN_FINGERPRINT` and a test pin its settings; any change needs the owner
  and a new lane id. Simulated trades only: no orders, no risk policy change. Lane count is now six (two tests updated
  from 5 to 6; no assertion loosened).
* Skipped because other `agent/2026-11-13-*` branches already hold them (not in integration yet): counterfactual journal,
  stressed lane P&L, signal provenance, GEX labels. Those may conflict with this commit on `optionlanes.py`/docs.
* Verified: 498 tests pass. Not verified: the lane running against live Yahoo data; it duplicates the base lane's signals, so
  until the base is tuned the two will look alike.

## 2026-11-13: the 10x challenge account

* Owner asked for an aggressive paper account (10x in a month, restartable, critical of every trade). Built it as a separate
  research account (`challenge.py`, lane `challenge-10x`) so the real account's `RiskPolicy` is untouched: $10,000 start, 25% of
  equity per trade, EMA9/VWAP calls and puts up to a week out, ends on 10x, down 90%, 30 days or a manual restart, then starts a
  new attempt. Every attempt is kept in `challenge:history`; the report states the success rate across ALL attempts, because
  restarting until one works is selection, not evidence.
* The critic (`_review`) can refuse a trade (thin contract, exit that would cost over 12% extra under stress, over 60% of equity at
  risk, a third trade right after three losses, chasing a name stopped out today), cuts size to 10% of volume and 15% of open
  interest, and stores objections, thesis and what would prove it wrong with every trade. Base lanes got a no-op `_review` hook.
* Dashboard: a 10x challenge panel at the top of the Options page; `GET /api/challenge`, `POST /api/challenge/restart`.
* 497 tests pass; panel checked in headless Chromium on fictional demo data only (dark and phone widths, no script errors).
* Not verified: behaviour on live Yahoo data; whether the critic's thresholds are sensible (they are guesses to be challenged);
  expiry handling for positions held across a challenge end. A 10x target pushes towards long shots, so expect many ruins.

## 2026-11-13: restart recovery, error text, clock warning, side-by-side ports

* Read-only look at the owner's database found: the simulated broker forgot a filled SPY put on restart (equity reset to
  exactly 100,000), scans read 0 chains because the Mac clock ran 7 to 11 s behind quote timestamps (gate limit 5 s), and one
  chain error showed only its type.
* `SimBroker.restore` replays FILLED orders at startup (cash and positions); impossible histories are warned about and skipped.
  `describe_exc` puts the message and file:line in scan and lane errors. The engine status carries `clock` and the dashboard's
  trust panel shows it. `choose_port` lets the platform run beside the alerter and refuses a second copy on the same database.
* No risk limit, tolerance, auth check or default changed. The 5 s clock tolerance is untouched. 484 tests pass.
* Option lanes now save what their last check did, including errors and skip reasons, and the Options page shows it under
  "Last check". The live database had no record of why the swing and flow option lanes made no trades.
* Not verified: any of this on the owner's Mac or live Yahoo data; resting (unfilled) orders are not restored; why the owner could
  not open both apps (ports never clashed by default, so the cause is unconfirmed).

## 2026-11-12: alerter comparison and liquidity stress

* Compared the owner's `options-alerter` repo with this platform (`docs/COMPARISON_ALERTER.md`) and started
  `docs/CHALLENGES.md`, the log for a daily challenger agent.
* Ported liquidity tiers and an exit-stress scenario (`src/optplat/liquidity.py`) into post-mortems, with a new
  `EXIT_STRESS_FLIPS_RESULT` tag. No risk limit, budget or default was changed. 472 tests pass.
* Not verified: the alerter's own tests (not run), the alerter modules listed as unread in the comparison, and
  any live Yahoo data. Lane P&L still uses the bid; only the post-mortem shows the stressed view.

## 2026-11-12: bigger sizes and stacking in the option lanes (owner request)

* Owner asked for larger size caps and for positions to stack on one name. In the option lanes only: aggressive lanes now
  risk $5,000 to $10,000 of premium per trade with 15 to 20 open, may hold up to 3 positions in one name (`stack="any"`),
  and the flow lane doubles size on a very thin contract and adds a second position only to a winner. Base lanes grew
  modestly and stay as the control. Each trade records its size against the contract's volume and open interest, and an
  oversized or stacked trade is tagged in its post-mortem so the digest shows whether stacking and size pay.
* NOT changed: the real paper account's `RiskPolicy` (`max_same_underlying_side` = 2, `max_position_pct`,
  `max_total_premium_pct`). Those are the "already holding a position: concentration limit" rejections, and CLAUDE.md
  reserves them for the owner. The share benchmark lanes are also unchanged.
* Verified: 466 tests. Not verified: any claim that bigger or stacked trades do better; fills at this size are optimistic.

## 2026-11-12: options-first research lanes and scanner v2 (human-directed session)

* Owner asked for options-heavy, more experimental, automated research. Added: `universe.py` (200 names, 19 sectors),
  scanner v2 (open interest under 10 flagged at 100+ contracts, weeklies, `ChainRow.last`, `trade_side`, `unusual_history`
  table, `compare_with_prior`, `follow_ups`, heat map, sentiment), `optionlanes.py` (five lanes), `postmortem.py`, a
  per-sector cap on the share swing lane, `snapshot_window` on providers, `/api/optlanes`, an Options dashboard page and
  Market tabs (heat map, did it stick).
* Safety: the option lanes import nothing from orders, broker, risk or engine (a test checks it); `RiskPolicy`, its 7-day
  minimum and every default are untouched; lanes default off. Aggressive variants only loosen the lanes' own rules.
* Verified: 457 tests; headless Chromium on demo data at 1280 and 390 px, light and dark, no overflow or console errors.
* Not verified: live Yahoo `lastPrice` semantics, `snapshot_window` and chain-read rate limits for ~60 chains per scan,
  the 200-name daily download, whether open interest updates promptly, after-hours quotes (the quality gate drops zero-ask
  rows, so scans and lanes only work while quotes exist). Buy/sell and open/close reads are inference only.
* Owner decisions: raising real risk limits or caps, promoting anything, licensed data, a real broker.

## 2026-11-12: "it only did one trade" (owner's real run, read from their database copy with their permission)

* The owner's real database showed the swing lane working on real Yahoo data: 72 of 74 names judged on the 2026-11-11
  bar and 2 on 2026-11-10, with 2 open trades (UNH, PFE, both from the 11-10 bar). The short-term lane made 4 real-data
  trades on 11-11 (QQQ, NVDA and TSLA closed on target or VWAP, SPY closed flat by the close). So the live lanes are
  trading; the rule is selective, about 1 to 2 signals a day across 74 names.
* The replay's "one trade" output was not seen. A likely cause: `daily_bars(..., months=12)` sent Yahoo the period
  `12mo`, which is not a documented value (`6mo` and `2mo` had worked live). It now maps long spans to `1y` or `2y`.
  The replay also prints how many funds had data and how many bars each had, so a thin result explains itself.
* Separate finding in the same database: the latest scan read 0 option chains because every one was rejected by the
  data-quality gate (NVDA, QQQ, SPY and others). It ran about 06:57 UTC, with the market closed, which would explain
  empty quotes, but that is unconfirmed. Worth re-checking during market hours.
* Tests: 387 pass (2 new). Not verified: the replay on real bars.

## 2026-11-11: swing replay (owner agreed the rule settings and asked for simulated trades now)

* The owner approved the swing settings as written. This sandbox cannot reach Yahoo (the request returns nothing and
  yfinance is not installed), so there is no real market data here and no real-data paper trades could be made from
  this session. Trades on real data are made by the owner's own run (`./run.sh yahoo --loop`, swing lane on).
* To give history immediately instead of waiting days, `swing_replay.py` runs the same `SwingLane.step` day by day over
  past daily bars in a throwaway in-memory store. Each day sees only bars up to that day. Run it with
  `.venv/bin/python -m optplat.swing_replay --data yahoo --months 12`. It covers funds only (no historical earnings
  dates, so single stocks would be contaminated), enters at the close, models no gaps, and prints the same-window
  buy-and-hold average for comparison. It never writes to the real database.
* Tests: 385 pass (4 new: funds only, no look-ahead, determinism, demo run and text output).
* Verified only on fictional demo data (78 invented trades, which mean nothing). Not verified on real bars.
* A good-looking replay still proves nothing: the same bars were used to look at the outcome and the rule is untested out of sample.

## 2026-11-11: swing research lane (owner present, "start with swing trading")

* `swing.py`: a research experiment on DAILY bars of the 74-name scan universe. Buy a pullback inside an uptrend
  (20-day average above the 50-day, close above the 50-day, RSI(14) at or below 45 on one of the last 3 days, then
  RSI rising and a higher close, skipping a day that moved more than 5%). Exit at a stop (2.5 daily standard
  deviations, clamped 3% to 10%), a 1.5R target, a close below the 50-day average, or after 10 trading days. Simulated
  share trades in the same separate ledger as the short-term lane (`lane_trades`); no orders, no broker, no change to
  the options account or the risk policy. Off by default (`swing_enabled`); `./run.sh` switches it on.
* Each trade stores its own stop, target and time limit when it opens, so editing a setting never moves an open trade.
  Single stocks need a known earnings date with none inside the hold plus 14 days (unknown blocks the entry); funds are
  exempt. A failed or empty feed means no entry. It runs at most hourly and judges each daily bar once.
* `daily_bars(symbols, months=2)` gained a months argument (the scanner's default is unchanged). The shared ledger
  report moved to `shortterm.lane_report`.
* Dashboard: Swing page next to Short-term, one shared renderer, a Controls switch, `/api/swing` and
  `POST /api/swing/step` (409 while off).
* Tests: 381 pass (15 new for swing, including each exit reason, the throttle, the earnings rules and the API).
* Not verified: Yahoo 6-month daily bars for 74 names in one call, and Yahoo earnings dates, against the live network.
  Entries are simulated at the latest close, not the next open, and gaps are not modelled. The rule settings were
  chosen before any result; owner, please review them. Nothing here is evidence of an edge.

## 2026-11-11: short-term research lane (owner present, direction given in chat)

* Owner direction: a long-term portfolio plus a short-term day-trading strategy. The long-term book is the existing
  options engine. The short-term lane is a separate research experiment, `shortterm.py`: an EMA9 versus session VWAP
  rule on 5-minute bars of SPY, QQQ, IWM, AAPL, NVDA and TSLA, long only, simulated share trades on the underlying in
  its own ledger (`lane_trades`). It places no orders, uses no broker and does not touch the risk policy or the
  options account. It is off by default (`shortterm_enabled`); `./run.sh` switches it on.
* Why shares and not options: the risk policy keeps entries at 7 or more days to expiry and the free feed is delayed
  about 15 minutes, so a real options day trade is not possible. Changing either is an owner decision.
* The rule parameters (10:00 to 15:00 ET entries, 0.5% stop, 1.0% target, VWAP exit, flat by 15:45, $1,000 simulated
  size, 3 open, 0.05% slippage each way) were fixed before any result and are research settings, not risk limits.
  Owner: please review them. Unknown, stale or too little data means no entry.
* Dashboard: new Short-term page (rule, limits, simulated trades, phone cards) and a Controls switch. API:
  `/api/shortterm`, `POST /api/shortterm/step` (409 while off).
* Tests: 366 pass (12 new: indicators, one entry per signal, window, stale and failing feeds, exits, carried-over
  trades, the open cap, report maths, off-by-default, API).
* Not verified: Yahoo intraday bars live (`yf.download(..., interval="5m")` is untested against the network), and
  nothing here is evidence of an edge. The demo run used invented prices.
* Skill repos the owner named: `claude-trading-skills` and `day-trader-skill` were read but NOT installed. The
  second contains `trader-broker`, an Alpaca order path, which this repo's rules reserve for the owner. The auto-mode
  classifier also blocked copying skills into `~/.claude/skills`. Nothing was installed.

## 2026-11-11: dashboard v2, with a trade blotter and trade files (owner present)

* The dashboard is now six pages behind a left rail (a bottom bar on phones): Desk, Trades, Market, Agents,
  Research, Controls. Routing uses the URL fragment, and the `#token=` fragment is still read first and scrubbed.
* Trades page: every trade from `/api/trades` in a filterable, searchable, sortable blotter (cards on phones).
  Selecting a row opens a trade file: result, what was bought and sold, the entry reasoning, how each agent voted
  (with the skeptic's objections), why it exited in plain words, and the order audit trail. Esc closes it, focus
  is trapped while it is open and returned to the row afterwards.
* Market page shows the scan: most active names, unusual options activity (filterable to what the rules allow
  it to review) and option volume by name, with the limitations in a disclosure. Agents page shows the record
  per agent, the latest votes, lessons and weight changes. Scan interval is now a control.
* `/api/journal` gained an optional `kind` filter (upper-case letters only, 422 otherwise). No auth change.
* DOM is still built with `textContent` only. All data in the screenshots was fictional demo data.
* Tests: 354 pass (4 new for the pages, safety behaviours of the script, the journal filter and the endpoints the
  page reads). No existing assertion was changed.
* Verified in headless Chromium at 1280 and 390 px, light and dark: no JS errors, no horizontal overflow on any
  page, drawer open/close/focus, filters and search. Not verified: Safari, a real screen reader, the live Yahoo
  scan (the demo provider has no unusual contracts, so the unusual table was checked with two invented rows).
* Owner direction noted: a long-term portfolio plus a short-term day-trading lane. See backlog item 3.

## 2026-11-11: most-active names, unusual options activity and a trade ledger (owner present)

* `scanner.py`: ranks a FIXED universe of about 75 liquid names and funds by dollar volume and relative volume
  (today's partial bar is dropped while the session is open), then reads the option chains of the most active
  and the volume-surge names and flags contracts with volume at least 150 and at least 3x open interest, or at
  least 500 with zero or missing open interest (no ratio is shown then, never infinity). Rules were adapted
  from the owner's options-alerter repo. Contracts are REVIEWABLE (liquidity tier A or B, 7-730 days) or
  OBSERVE_ONLY. It is research context: it places no orders and does not feed the strategy.
* `trades.py` and `/api/trades`: every filled entry is a trade, exits matched oldest first, open quantity marked at
  the bid (None and "unobservable" if there is no valid bid), with the entry rationale, the committee's votes,
  the exit trigger and the audit trail. `/api/scan`, `POST /api/scan/run`. `scan_interval_s` (0 = off, else
  600-86400); `./run.sh` sets 1800.
* Found and fixed by a flaky test: entries and exits with the same timestamp were ordered by random id, so an
  exit could be processed before its entry. Ordering now follows the ledger's recorded sequence.
* From the skills repo (tradermonty/claude-trading-skills, MIT): it has no most-active or unusual-activity skill.
  Most of its screeners need an FMP key, which is an owner decision. Nothing was copied.
* Verified: 350 tests, stable over repeated runs. Not verified: `yf.download` for the daily bars against the live
  Yahoo service (parsing is shaped for yfinance's grouped-ticker frame and is untested live), and Yahoo rate limits
  with about 18 chain reads per scan.
* Not built: feeding scan results into the committee or the watchlist, and recording scan chains for replay.

## 2026-11-11: event and earnings agent (owner present)

* New `events.py` and an `events` gate in the committee. FOMC decision days for 2026 and 2027 come from
  https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm (read today; the Fed marks 2027 tentative, and
  the code marks those events tentative). Later years are unknown and answer None. Earnings dates come from Yahoo's
  unofficial calendar through yfinance: no key or account, but unofficial and often estimates.
* Rules: a calendar answers a list or None, and None is never "safe". An unknown earnings date for a single stock
  is a hard veto that learning cannot soften. Funds (a listed set including SPY and QQQ) have no earnings. Earnings
  within 5 days is a learnable veto; later earnings inside the option's life, or an FOMC decision today or
  tomorrow, weigh against. The skeptic reports a missing calendar or table gap.
* Consequence to expect: with the default SPY and QQQ watchlist the agent rarely matters. For single stocks, entries
  need a known earnings date, and if Yahoo returns nothing the committee will decline them.
* Verified: 326 tests, including the fail-closed cases and a fake `yfinance`. Not verified: the real Yahoo
  earnings call from this environment (no network to it), or that its dates are right. The 5-day and 1-day
  windows are my experiment parameters.
* Not covered: CPI, jobs data, dividends, index events, news.

## 2026-11-11: agent committee that learns (owner present, direction given in chat)

* Owner direction: agents that analyse, take and size trades, a skeptic that always argues against, and an
  experimental, adaptive loop with no promotion step ("mistakes are fine as long as it learns").
* Built: six deterministic agents (technical, volatility, options-sentiment, execution, exposure, skeptic),
  a committee that combines them, and a learning step. Weights are a pure function of the last 500 journaled
  votes scored at 4 h (SUPPORT is right if the contract's bid rose, OPPOSE if it did not), shrunk toward
  neutral until an agent has about 30 outcomes. The committee's own trust starts at 50% of the allowed size
  and follows its entry hit rate. Rejected candidates are scored too, so it learns without having to trade.
* `committee_mode`: off, shadow (default; records votes only, so the frozen baseline and replays are
  unchanged) or active (`./run.sh` sets it). Active mode can refuse a candidate or take less than the cap.
* Bounds that stay in force: quantity never exceeds `size_quantity` (tested across extreme weights and
  trust), every order still passes the risk gate, data-integrity vetoes are never softened by learning,
  an agent that crashes vetoes, a crashing committee places nothing. Paper only.
* Decisions for the owner to confirm: (1) the options-sentiment agent uses signals that are still
  UNVALIDATED. It starts at weight 0.25 and has to earn influence, instead of waiting for
  `VALIDATED_SIGNALS`. The baseline strategy still cannot use them. (2) "Grow a position" is bounded by the
  risk policy's caps, which I did not touch. Raising a cap is a risk-policy change in `risk.py`.
* Not built: scaling into or out of already-held positions (backlog), news sentiment (needs a data
  source), event calendar (needs a source). All thresholds in `agents.py` are experiment parameters.
* Verified: 315 tests; the dashboard panel in headless Chromium with no page errors. Not verified: any
  learning on real recorded data. It needs days of running before the weights mean anything.

## 2026-11-11: weekly research report (roadmap step 6, owner away)

* New `weekly.py` and `python -m optplat.weekly [--days N] [--fictional] [--out file]`. Opens the
  database read-only, so it cannot trade, register a hypothesis or change a setting. Rule-based, no
  language model. Sections: data trust, paper account, decisions and top risk rejections, 24 h forward
  outcomes of chosen vs passed-over candidates, experiments, and proposed questions.
* Proposals are questions with evidence, never instructions: reliability first; a rejection rule that
  causes more than half of 20+ rejections is flagged for the owner (the text says an agent must not loosen
  it); a ranking question appears only with 30+ matured outcomes in both groups and a 2-point gap.
* Verified: 290 tests pass, including thresholds, the read-only CLI and error paths.
* Not done on purpose: scheduling it. Where and how often it runs is the owner's call. Thresholds for
  proposals are my choice and are only prompts for a human, not trading parameters.

## 2026-11-11: dashboard question audit (roadmap step 5, owner away)

* Every dashboard panel now states the trading question it answers; a test fails on any `<section>`
  without `data-question` (or `data-plumbing` for the connect box). Panels: controls, "can I trust
  this right now" (loop, last cycle and errors, data source, market, recorder counts, 24 h data
  quality, with a verdict line), account and results, open positions (take-profit and stop levels
  at the bid, days to expiry), decisions, orders, experiments (pre-registered hypotheses and their
  status). The duplicated per-cycle table was removed: the decision journal already answers "why".
* New `equity` table, written once per completed cycle only while trading is allowed (no flat overnight
  points), pruned at 90 days or the snapshot retention if longer, and kept apart by fictional/real so a
  made-up curve never mixes with a real one. `/api/equity`, `/api/research/hypotheses`, `equity_summary`.
* Equity chart: one series, no legend, hairline grid, start-equity reference, end label, crosshair
  tooltip (arrow keys work), "show as table", light and dark colours, drawn at the real pixel width so
  text stays readable on a phone. Built with `createElementNS` and `textContent` only.
* The sample-size notice states that fewer than 30 closed trades is not evidence. The chart title says
  nothing about edge, and fictional data is labelled in the tiles and the trust panel.
* Verified: 283 tests pass; page loaded in headless Chromium at 1100 px and 390 px in light and dark
  with no console or page errors and no horizontal overflow; hover tooltip and table toggle exercised.
  Visual check used a fictional demo curve I seeded for the test.
* Not verified: the page against live Yahoo data or in Safari; exit-level columns assume the
  engine's percent thresholds apply to average cost, as `exits.py` does. No risk defaults or exit
  thresholds were changed.

## 2026-11-11: options signals as measured features (roadmap step 4, owner away)

* New `signals.py`: coverage of the sampled chain, liquidity tiers (A/B/C; B is the baseline's own
  filter), volume-to-open-interest and unusual-activity flags (volume at least equal to open interest,
  with minimums; trade direction is unknown and stated), call/put volume and OI ratios (undefined,
  not infinite, when one side is empty), and Black-Scholes GEX (calls positive, puts negative; stated
  as contested; r = 0; rows without IV, open interest or at least 1 day to expiry are skipped and
  counted). GEX is always marked `partial_chain` because Yahoo gives a sample, not the full chain.
* Gate: every result says UNVALIDATED. `VALIDATED_SIGNALS` is empty and `use_signal(name)` raises
  until the owner adds a name. No strategy reads any signal today, so trading behaviour is unchanged.
* `study_signal` measures Spearman rank correlation between a signal and the underlying's next-24h
  move (default) from recorded real snapshots that pass the data-quality gate. Gaps are skipped, not
  stretched. It is descriptive below 100 observations (which overlap, so the effective sample is
  smaller) and never validates anything. CLI `python -m optplat.signals scan|study` is read-only.
  `GET /api/signals/{symbol}` (token required) returns the latest signals.
* 19 new tests including the textbook gamma value (S=K=100, T=1, vol 20% gives 0.019848).
* Not verified: any signal on real data (no multi-week recording yet), and whether Yahoo's volume and
  IV fields are reliable enough for these to mean anything. The coverage numbers will show that.
* Not built: true unusual-options-activity detection needs licensed trade-level data (owner decision).

## 2026-11-11: champion/challenger framework (roadmap step 3, owner away)

* New `research.py` and `python -m optplat.research register|evaluate|list`. Rules enforced in code:
  the baseline (`liquid-trend 0.1.0`, default parameters) is frozen by fingerprint and evaluation
  refuses if it ever moves; a hypothesis (statement, challenger, pass criteria) is stored append-only
  with a content hash, and tampering is detected; a challenger may change strategy parameters only,
  never exits, risk limits or the evaluation criteria; criteria cannot be laxer than 30 closed trades
  total and 10 out of sample, and need a strictly positive improvement; a confirmatory evaluation uses
  only snapshots recorded after registration; exploratory runs on older data can never pass; the first
  time the sample requirements are met the verdict is recorded and returned unchanged on re-runs (no
  optional stopping); every result shows how many hypotheses have been registered, and says
  "PASSED_CRITERIA" is not proof of an edge and promotion is the owner's decision.
* "Shadow mode" is implemented as replay of the same forward-recorded snapshots through challenger and
  baseline, so the comparison is deterministic and places no orders.
* 19 new tests (verdict logic is tested with controlled inputs; one integration run uses a synthetic
  market that gives the baseline ~44 distinct trades). 255 total.
* Not verified: any real hypothesis (needs weeks of recorded data). Passing needs both arms to trade
  enough, which on a 2-symbol watchlist may take a long time.
* For the owner: consider adding to CLAUDE.md that agents must not edit `BASELINE`,
  `BASELINE_FINGERPRINT`, or the criteria floors in `research.py`. I did not edit CLAUDE.md myself.

## 2026-11-11: decision journal and rejected-opportunity tracking (roadmap step 2, owner away)

* New append-only `decisions` table. The engine writes one record for each placed or risk-rejected
  entry, each non-HOLD exit, and each candidate not taken (`NOT_CHOSEN`, `NOT_CHOSEN_SIZE_CAP`,
  `SKIPPED_HELD`, `SKIPPED_COOLDOWN`, `KEY_CONFLICT`), with the strategy rationale and score, risk
  failures, data provenance (source, whether quote times are verified, broker) and stated
  assumptions. Up to 5 candidates per symbol per cycle; identical non-order records are not
  rewritten within an hour. Journaling can never stop a cycle. Records are never edited.
* New `journal.py`: for each entry candidate, the contract's bid at 4h / 24h / 120h after, from the
  first recorded snapshot at or after the horizon that passes the data-quality gate. A gap beyond 25%
  of the horizon, a missing contract or a failed snapshot is `UNOBSERVABLE`; a not-yet-recorded
  horizon is `PENDING`; a zero bid is -100%. Nothing is interpolated. Groups under 30 matured
  candidates are marked descriptive only.
* API: `GET /api/journal`, `GET /api/journal/summary` (both behind the token). Dashboard: new panel
  "Why did it act, or not?" (the question it answers is its heading).
* 17 new tests, 236 total; a headless-browser load of the demo market shows the panel with no JS errors.
* Not verified: any real forward outcomes (needs days of recorded data); the journal's volume on a
  full real session. Overnight and weekend horizons will mostly read UNOBSERVABLE by design.
* Journal rows are not pruned. Reviewer: decide a retention policy once its size is known.

## 2026-11-11: data-quality gate (roadmap step 1, owner away)

* Owner set the direction: a self-improving paper research platform (see BACKLOG "Direction"). Step 1
  is reliability: no misleading data reaches a signal or a decision.
* New `dataquality.py`, applied by the engine to every snapshot before any strategy, exit rule or
  simulated quote sees it. Dropped rows: crossed, zero or non-finite ask/bid, expired, duplicate.
  Whole-snapshot rejects: bad underlying or history, stale (over 900 s) or future-dated, no usable
  rows. Warnings kept and counted: implausible IV (value removed, not corrected), negative
  volume/open interest, spot far from last close, quotes identical for 3+ cycles while the market is
  open. A rejected snapshot behaves like a failed fetch (fails closed). The checks only remove data, so
  they can make the platform trade less, never more. No risk limit or default changed.
* The raw snapshot is still recorded before the gate runs (evidence kept), and replay applies the same
  gate, so replayed decisions match live ones. Issues go to a new `data_issues` table (pruned with the
  snapshot retention) and the dashboard shows a "Data quality, last 24h" line.
* Checked, not changed: held-position quotes already pass `exits.py` validity and 60 s staleness checks.
* 20 new tests, 219 total. Thresholds (900 s age, IV 0-500%, 20% spot gap, 3 frozen cycles) are my
  choices; the owner may want them stricter. Not verified: how often Yahoo data trips these in
  practice. The dashboard line will show it after a real session.
* Roadmap for later steps is in BACKLOG "Direction" and "Next up".

## 2026-11-11: runner health (owner away)

* `Runner` now tracks `last_success_at` (a cycle that returned without raising) and reports
  `seconds_since_success` and `stalled` (running with no good cycle for more than 3 intervals).
  `/api/health` gets `runner: {running, stalled, seconds_since_success}` only; the error text stays in
  the token-protected `/api/engine/status`. Reviewer: `/api/health` is unauthenticated and now also
  reveals loop activity timing; no auth check was changed.
* Dashboard shows `LOOP STALLED: no good cycle for Ns` in red; the last error is in the pill tooltip.
* 7 new tests, 199 total. Not verified: a real stall (for example a hung Yahoo call). A cycle that is
  slow rather than failing will also be flagged once it exceeds 3 intervals, which is intended.
* Skipped on purpose: **daily loss halt**. Its default threshold is a risk-limit decision that
  CLAUDE.md reserves for the owner, so it stays on the backlog for a human to specify.

## 2026-11-11: strategy evaluation report (owner away; backlog item after replay)

* `src/optplat/evaluation.py` + `python -m optplat.evaluate`: replays recorded real snapshots in an
  earlier in-sample and a later out-of-sample segment (fresh account each), and reports closed trades,
  win rate, realized P&L, per-trade expectancy, return, max drawdown, a do-nothing baseline and the
  underlying's buy-and-hold move for context.
* Status is `MEASURED` only with at least 30 closed trades in total and 10 out of sample; otherwise
  `INSUFFICIENT_DATA` (figures marked descriptive only); fictional data is always `FICTIONAL_DATA`.
  The report never says a strategy has an edge and always prints its caveats.
* Safety: the CLI opens the database read-only (new `Store(read_only=True)`, tested), changes no live
  setting, keeps the strict quote-time policy unless `--allow-unverified` is passed (same explicit
  opt-in as live), and needs `--entries` before any trade is simulated.
* Added per-step account equity to `ReplayResult` (included in the fingerprint).
* 14 new tests, 192 total. Not verified: results on a real multi-week recording (none exists yet).
  The default thresholds (30 and 10) are my choice; the owner may want stricter ones.

## 2026-11-11: replay provider (owner away; backlog item 1 after the recorder)

* New `src/optplat/replay.py`: `ReplayDataProvider` serves recorded snapshots as of the replay clock
  and never later; `ReplayClock`; `run_replay(rows, strategy, config, policy)` runs one real engine
  cycle per recorded moment in a throwaway in-memory store with the simulated broker.
* Safety properties, each with a test: no look-ahead (mutation-checked: returning the newest snapshot
  makes 6 tests fail); the strict quote-time policy still applies unless the caller passes the same
  explicit opt-in used live; market hours still apply to real rows; automatic entries stay off unless
  the caller asks; replay can never record snapshots again or touch the source database; real and
  fictional rows are never mixed; an empty input is an error.
* Reproducibility: two replays of the same rows give the same `fingerprint()` (random order ids are
  excluded). A live-recorded run replays to the same realized P&L in the integration test.
* 12 new tests, 178 total. No change to risk, orders, auth, or defaults.
* Not verified: replay over a long real recording (none exists yet), performance on large histories
  (rows are loaded into memory), and anything about strategy quality.
* Next: strategy evaluation report (needs a minimum trade count and an out-of-sample split).

## 2026-11-11: quote and snapshot recorder (human-directed session, backlog item 1)

* Every `MarketSnapshot` the engine reads in a cycle is appended to a new `snapshots` table with
  recorded time, provider time, source, `fictional` and `timestamp_verified` flags and the full chain
  as JSON. Fictional rows are labelled and excluded from queries unless asked for. Config:
  `record_snapshots` (default on) and `snapshot_retention_days` (default 30, 1-3650); pruning runs at
  most hourly. A recording failure is reported in the cycle errors and never blocks exits or entries.
* New `snapshot_to_dict` / `snapshot_from_dict` (round-trip tested) so replay can read the rows back.
* 12 new tests plus an API test. Nothing in risk, orders, or auth changed.
* Measured: about 20 KB per snapshot on the demo chain. Real chains may differ; see BACKLOG ideas.
* Not verified: recording against the live Yahoo feed, or growth over weeks of real use.

## 2026-11-11: market hours always enforced on real data (human-directed session)

* Found: the dashboard's "Enforce market hours" box could be saved off while using Yahoo data. The
  engine would then trade on stale, unverified after-hours quotes. The owner's saved settings showed
  exactly that (entries on, hours off) with `OPTPLAT_DATA=yahoo`.
* Fix (tightening only): the switch is honoured only when the data provider is `fictional`. For real
  data hours are always enforced; `/api/engine/status` reports `market.hours_enforced` and the
  dashboard shows the box ticked and disabled.
* Test change, for the reviewer: `test_market_hours_enforcement_can_be_switched_off_for_demos` now
  sets `provider.fictional = True`, because that is the only case where the behaviour it describes is
  still allowed. Added two tests that it cannot be switched off for non-fictional data. No assertion
  was removed or loosened. 146 tests pass.
* Not verified: Yahoo against the live feed.

## 2026-11-11: one-command launcher (human-directed session)

* Added `run.sh`: finds Python 3.10+, creates `.venv`, installs once, starts the server, opens the
  dashboard already connected. `./run.sh yahoo` is the explicit opt-in for unverified Yahoo quotes
  (sets `OPTPLAT_ALLOW_UNVERIFIED_QUOTES=1` and the startup warning prints). The default `./run.sh`
  stays on the fictional demo market and keeps the strict quote-time check.
* Dashboard reads `#token=...` from the URL fragment once, keeps it in `sessionStorage`, and scrubs
  it with `history.replaceState`. Token checks in `api.py` are unchanged. Reviewer: this is the one
  change that touches how the token reaches the browser; the token is one-off and local-only.
* `--loop` / `OPTPLAT_AUTOSTART_LOOP=1` only starts the runner. `auto_entries` still comes from saved
  config and still defaults to off.
* Verified: 151 tests; a clean-copy `./run.sh demo --loop` (venv, install, start) and a headless
  Chromium load of the fragment URL (connected, URL scrubbed, loop running, entries off).
* Not verified: macOS (the owner's machine), `./run.sh yahoo` against the live feed, and
  `webbrowser.open` on a real desktop (no browser in the sandbox).

## 2026-11-11: token UX and Yahoo quickstart (human-directed session)

* `python -m optplat` now generates and prints a one-off token when `OPTPLAT_API_TOKEN` is unset,
  instead of exiting. The owner could not find the token generated by a shell one-liner. A supplied
  token must still be 16+ characters, and `create_app` still enforces that. Reviewer: please confirm
  you are comfortable with this startup behaviour change (it touches how auth is bootstrapped, not
  the checks themselves).
* Startup now prints the dashboard URL, broker/data mode, and loud warnings for demo data and for the
  unverified-quotes opt-in. README gained a "Run with free online data (Yahoo)" section.
* Not verified: the Yahoo provider against the live network from this environment (see the PR).

## 2026-11-11: initial MVP (human-directed session)

* Built the MVP on branch `mvp`: sell-to-close, exits, data providers, baseline strategy, engine,
  runner, dashboard. 140 tests pass.
* Found and fixed while testing: a routine reconcile refreshed `updated_at` on resting orders, which
  would have prevented stale-order cancellation.
* Added a same-underlying/direction concentration limit after a demo run piled five QQQ puts into one
  name.
* Not verified: any real broker, any real market data, performance on anything but a synthetic
  random-walk market (where the baseline loses money, as expected).

## 2026-11-14: GEX display upgrade (owner approved after research)

* `signals.gex` kept its original `total_usd_per_1pct` and `flip_strike`, and added: `gross_usd_per_1pct` (no sign assumption),
  both dealer-sign conventions (exact mirrors, so the sign is shown to be an assumption), `zero_gamma_spot` (chain revalued
  at 85-115% of spot, a model estimate), and `skip_reasons`. Quotes with IV above 300% or strikes beyond ~30% from spot are skipped and counted.
* Why: published evidence (Baltussen, Da, Lammers, Martens, JFE) concerns index/futures momentum into the close, not
  single names or multi-day direction. Public GEX infers dealer inventory from open interest plus an assumed sign.
  On the 2026-11-14 SPY/QQQ snapshots the net figure is near zero and flips sign with the convention.
* Observed on that data: the old `flip_strike` (cumulative strikes) gave 570 for SPY while `zero_gamma_spot` gave 756.59 with spot 757.12.
  The old flip is a weak summary; do not read anything into it.
* Verified: 555 tests pass (3 new). Ran against the Mac database snapshots (read-only copy). Not verified: any predictive value.
  Only ~3 trading days of snapshots exist. Nothing uses GEX in a decision; `VALIDATED_SIGNALS` is still empty.

## 2026-11-14: signal provenance doc (challenge 5, scheduled run on agent/integration)

* Added `docs/SIGNALS.md` (every signal, inferred label and post-mortem tag, with origin, status, caveat) and
  `tests/test_signal_provenance.py` (fails if a signal, tag or status drifts from the code; no edge claims).
  Taken from `origin/agent/2026-11-14-challenger-i` (docs and test files only), then updated the `gex_total` row for the
  GEX upgrade already on integration, plus one test for it. Docs and tests only; no source change.
* Deliberately NOT folded in: the rest of that branch (`marks.py`, `orders.py`, `trades.py` changes). It touches order
  code and conflicts with integration docs; the owner should decide whether to fold the many unmerged `agent/2026-11-1[34]-*`
  branches, which overlap each other (several redo the same provenance doc).
* Verified: full test suite, 565 passed. Not verified: that every row's origin text is accurate beyond reading the code.

## 2026-11-15: tracker 30 trading day marks (scheduled run on agent/integration)

* Backlog item 00 (part): `tracker.HORIZONS` gained 30 and `WATCH_DAYS` went from 12 to 50 calendar days (30 trading days plus the 2-day late-mark slack is about 46), otherwise a flag would drop off the watch list long before day 30. The Tracker page lists the 30 day mark beside 1, 3 and 7. Findings still read only the 3 day horizon. Display and research only: no orders, no risk or sizing change, nothing reads these marks for a decision.
* Also `store.record_unusual` now keeps 60 days of sightings instead of 30 (the tracker reads that table; at 30 days the 30 trading day mark could never fill). This only retains more rows; nothing is deleted that was kept before.
* Existing flags older than 12 days that were already dropped are not recovered; 30 day marks start filling for flags seen from now on (and any still within 50 days).
* Not done: the "chains read" count, and the owner decision on letting the `flow` agent support a trade.
* Verified: full test suite, 570 passed (retention test and horizon-due cases for 29, 30, 32 and 33 days added). Not verified: the dashboard in a browser, or any real 30 day marks (they need about six weeks of real scans).
* Merge status: PR #11 (`agent/integration` into `main`) was opened but NOT merged: GitHub reports it conflicts with `main` (main has commits integration lacks). The repo has no check runs on the branch; local tests (570 passed) were the gate. Left open for the owner or the next run to resolve. No documented path from `main` to the owner's Mac was found, so nothing could reach it.

## 2026-11-16: refresh the page to get the new build (owner request, interactive)

* Owner chose options-platform and a tested `stable` branch. Added `src/optplat/deploy.py` (build id; `request_update`, which launches `deploy/update.sh` only when `OPTPLAT_MANAGED=1`, at most every 5 minutes, with no caller input), `build_id` on `/api/health`, token-protected `POST /api/deployment/check-on-refresh`, dashboard check on first connected load that reloads when the build changes, `deploy/install_mac.sh`, `deploy/update.sh`, `deploy/server-wrapper.sh`, `.github/workflows/promote-stable.yml` and `docs/DEPLOYMENT.md`.
* Auth is unchanged except for one new endpoint that requires the existing token. No risk, sizing or order code touched.
* Verified: full test suite, 578 passed (8 new), shell syntax checks, workflow YAML parses. Not verified: anything on macOS (launchd, the installer, the updater), the workflow on GitHub, the dashboard in a browser.
* Blocker: `agent/integration` still conflicts with `main` (13 files, 36 hunks, tried locally and aborted). Until that is resolved and merged, nothing integrated can reach `stable`.

## 2026-11-10: quote and snapshot recorder (scheduled agent run)

* Backlog item 1. New `market_snapshots` / `market_quotes` tables plus `Store.record_snapshot`,
  `record_quotes`, `recorded_snapshots`, `recorder_counts`, `purge_market_data`. The engine records every
  snapshot it fetches and the held-position quotes it pulls. Recording is best effort: a storage error is
  reported in the cycle's `errors` and never blocks exits or entries.
* New engine config: `record_market_data` (default on) and `record_retention_days` (default 90; 0 keeps
  everything; validated 0-3650). Retention is applied at the end of each cycle. No safety control,
  risk limit or auth code was touched.
* Verified: 156 tests pass (11 new in `tests/test_recorder.py`: contents, time order, disable switch,
  fictional flag, failure isolation, transaction rollback, retention).
* Not verified: growth of the database over weeks against Yahoo (a 20-symbol watchlist at a 5 minute
  interval stores a full chain sample per cycle; the 90 day default is a guess the owner should tune),
  and no migration path for existing databases beyond `CREATE TABLE IF NOT EXISTS` (new tables only).


## 2026-11-15: closed-trade summary (scheduled challenger run)

* Compared with options-alerter (reviewed to `0107246`; see `docs/COMPARISON_ALERTER.md`). The alerter
  labels fill modelling and returns null stats for empty samples; the platform reported no results at all.
* Added `optplat/evaluation.py` and token-protected `GET /api/results`. Read-only, no change to risk,
  orders, auth or sizing. 6 new tests; 162 pass.
* Not verified: behaviour on real or Yahoo data; no commissions are modelled (logged as challenge 1).

## 2026-11-15: open-position marks (scheduled challenger run 2)

* Alerter unchanged since `0107246`; read `day_limits.py` (see comparison doc).
* `/api/results` now has `open_positions`: unrealized P&L marked to the bid, only from valid,
  venue-timestamped quotes under 120s old; any unmarkable position makes the total null and is listed
  with a reason. Broker errors fail closed. No risk, order, auth or sizing code touched. 4 new tests; 166 pass.
* Not verified: behaviour against a real broker's `get_positions`/`get_quote`; no commissions modelled.

## 2026-11-15: split-half check (scheduled challenger run 3)

* Alerter advanced to `123eed9` (local durable reports); read `local_reports.py`, `liquidity.py`.
* `/api/results` gains `split_half`: first vs second half of chronologically ordered closed trades;
  numbers withheld below the 30-trade gate; `consistent` false on opposite or zero signs. Display only; no
  risk, order, auth or sizing code touched. 3 new tests; 169 pass.
* Not verified: behaviour on real data; this is a stability check, not out-of-sample validation. PR/merge result: see below.

## 2026-11-15: dashboard Results panel (scheduled challenger run 4)

* Alerter advanced to `a7a2ca0` (dashboard redesign); read its UI diff. Weekend scan attempted: Yahoo is blocked by this session's egress proxy, so
  `docs/MONDAY_PLAN.md` records that no real data was reachable (no demo data used).
* Added a Results panel to the dashboard fed by `/api/results`. Frontend only; no risk, order, auth, sizing or
  broker code touched. 1 new test; 170 pass.
* Not verified: rendering in a real browser (only `node --check` and a static test); behaviour on real data.

## 2026-11-15: why-skipped panel (scheduled challenger run 5)

* Alerter unchanged at `a7a2ca0`; read `gex.py`. Added `explain_no_proposal` to `LiquidTrendStrategy`, a `reason`
  field on `NO_PROPOSAL` cycle entries and a dashboard Decisions panel (textContent only). No risk, order, auth,
  sizing or broker code touched; `propose` untouched. 4 new tests; 174 pass.
* Weekend scan: Yahoo unreachable from this session (curl returned no response); MONDAY_PLAN updated, no demo data used.
* Not verified: rendering in a real browser (only `node --check`); behaviour on real data. The Mac copy is a manual
  git clone, so this is not on the Mac until the owner updates it. PR/merge result: see PR.

## 2026-11-15: top candidates panel (scheduled challenger run 6)

* Alerter unchanged at `a7a2ca0`; read `market_breadth.py`. Added `candidates` to the cycle report and a dashboard
  Top candidates panel (textContent only). No risk, order, auth, sizing or broker code touched; `propose` untouched.
  1 new test; 175 pass.
* Weekend scan: Yahoo still refused by the egress proxy; MONDAY_PLAN updated, no demo data used.
* Not verified: rendering in a real browser (only `node --check`); behaviour on real data. The Mac copy is a manual
  git clone, so this is not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-15: net GEX panel (scheduled challenger run 7)

* Alerter unchanged at `a7a2ca0`; re-read `gex.py`. Added `optplat/gex.py`, `gex`/`gex_assumptions` in the cycle report
  and a dashboard panel (textContent only), labelled as an assumption on a sample chain. No risk, order, auth, sizing or
  broker code touched; `propose` untouched. 5 new tests; 180 pass.
* Weekend scan: Yahoo unreachable from this session; MONDAY_PLAN updated, no demo data used.
* Not verified: rendering in a real browser (only `node --check`); behaviour on real chains; correctness of the formula
  against the alerter's output on identical input. The Mac copy is a manual git clone, so this is not on the Mac until the
  owner pulls. PR/merge result: see PR.

## 2026-11-15: "At a glance" dashboard strip (scheduled challenger run 8)

* Alerter unchanged at `a7a2ca0`; read `sizing.py`. Added `buildGlance`/`renderGlance` and a dashboard section (textContent
  only); the refresh now also reads `/api/risk/policy`. No risk, order, auth, sizing or broker code touched. 1 new test
  (executes `buildGlance` under node); 181 pass.
* Weekend scan: Yahoo unreachable from this session; MONDAY_PLAN unchanged in substance, no demo data used.
* Not verified: rendering in a real browser (only `node --check` and the node-run test); behaviour on real data. The Mac copy
  is a manual git clone, so this is not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-15: volume/OI on candidates (scheduled challenger run 9)

* Alerter moved to `80672a6`; read `unusual_activity.py` (see COMPARISON_ALERTER). Added `volume`/`open_interest` to cycle-report
  candidates, two dashboard columns (textContent only, "not reported" for null) and a distinct skip reason for unreported
  volume/OI in `explain_no_proposal`. No risk, order, auth, sizing or broker code touched; `propose` untouched. 1 new test, 1
  updated for the new fields; 182 pass.
* Weekend scan: Yahoo unreachable (HTTP 000, proxy refused); MONDAY_PLAN updated, no demo data used.
* Not verified: rendering in a real browser (only `node --check`); behaviour on real chains. The Mac copy is a manual git clone,
  so this is not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: glance market/stall lines (scheduled challenger run 10)

* Alerter unchanged at `80672a6`; read `strategy_performance.py`. `buildGlance` now reports market open/closed, warns when the
  market-hours check is off, and warns when a running loop has not started a cycle in 3x its interval. textContent only. No
  risk, order, auth, sizing or broker code touched. Existing glance node test extended; 182 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and the node-run test); the stall rule against a real runner.
  The Mac copy is a manual git clone, so this is not on the Mac until the owner pulls. PR/merge result: see PR.


## 2026-11-16: fill-model label (scheduled challenger run 11)

* Alerter unchanged at `80672a6`; read `entry_quality.py`. Added `describe_fill_model`, `fill_model` in `/api/results` and a
  dashboard row (textContent only). No risk, order, auth, sizing or broker code touched. 184 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and string-pinning tests); behaviour with the IBKR adapter
  (reports "unknown" by design). The Mac copy is a manual git clone, so this is not on the Mac until the owner pulls.
  PR/merge result: see PR.

## 2026-11-16: server-side runner health (scheduled challenger run 12)

* Alerter unchanged at `80672a6`; read `day_limits.py`. `Runner.status()` now reports `last_success_at`, `last_failure_at`,
  `consecutive_failures`, `seconds_since_success`, `stalled`; the glance strip shows failure streaks and server stalls. No
  risk, order, auth, sizing or broker code touched. 2 new tests plus the glance node test extended; 186 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and the node-run test); behaviour of a real stuck cycle (a hung
  `run_cycle` is detected by age only after the next status call). The Mac copy is a manual git clone, so this is not on the
  Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: closed-trade P&L path (scheduled challenger run 13)

* Alerter unchanged at `80672a6`; read `daily_review.py`. `/api/results` now has `cumulative_pnl_recent_usd`, `cumulative_pnl_points_total` and
  `longest_losing_streak`; the Results panel shows them as text. No risk, order, auth, sizing or broker code touched. 2 new tests; 188 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check`); behaviour on real trades. The Mac copy is a manual git clone, so this is not
  on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: rolling outcome tally (scheduled challenger run 14)

* Alerter unchanged at `80672a6`; read `exit_decisions.py`. Engine now stores a bounded tally of entry result codes per cycle
  (`outcome_history` state, 50 cycles); `/api/engine/status` has `recent_outcomes`; Decisions panel shows one text line. No risk, order,
  auth, sizing or broker code touched. 2 new tests; 190 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and string-pinning tests). The Mac copy is a manual git clone, so this is
  not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: exit plan on open positions (scheduled challenger run 15)

* Alerter unchanged at `80672a6`; read `session_replay.py`. Added `exits.exit_plan`, `TradingEngine.exit_plans()` and `exit_plans` in
  `/api/engine/status`; Open positions panel shows take-profit bid, stop bid, expiry-exit window and whether automatic exits are ON.
  textContent only. No risk, order, auth, sizing or broker code touched. 3 new tests; 193 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and string-pinning tests); behaviour on real positions. The Mac copy is
  a manual git clone, so this is not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: promotion-readiness checklist (scheduled challenger run 16)

* Alerter unchanged at `80672a6`; read `strategy_postmortems.py`. Added `promotion_readiness` and `promotion` in `/api/results`; Results
  panel row "Ready to promote beyond paper?" (textContent only). No risk, order, auth, sizing or broker code touched. 2 new tests; 195 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and string-pinning tests). The Mac copy is a manual git clone, so this is
  not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: fee headroom (scheduled challenger run 17)

* Alerter unchanged at `80672a6`; read `risk.py`. Added `breakeven_fee_per_contract` and two fields in `/api/results`; Results panel row
  "Fee headroom" (textContent only). No risk, order, auth, sizing or broker code touched. 1 new test; 196 pass.
* No weekend scan (Monday); MONDAY_PLAN unchanged.
* Not verified: rendering in a real browser (only `node --check` and string-pinning tests). The Mac copy is a manual git clone, so this is
  not on the Mac until the owner pulls. PR/merge result: see PR.

## 2026-11-16: size-vs-liquidity note (scheduled challenger run 18)

* Alerter unchanged at `80672a6`; read `liquidity.py` (see comparison doc). Monday: no weekend scan.
* UX challenge: entry size was not shown against reported volume/OI. Added `optplat/liquidity.py` and a display-only
  `size_vs_liquidity` on each entry plus a "Size check" in the Decisions panel. Nothing blocks or resizes; no risk, order, auth,
  sizing or broker code touched.
* Verified: 197 tests pass (1 new); app.js parses. Not verified: dashboard rendering in a browser; behaviour on real data.
* The owner's Mac copy is a manual git clone; merged code is not there until the owner pulls.

## 2026-11-16: unusual options flow radar (owner request, run 18b)

* Added `optplat/flow.py`, `flow`/`flow_themes`/`flow_caveats` in the cycle report, a dashboard panel, 4 tests (201 pass), and docs
  `FLOW_CRITERIA.md` and `ALERTER_FLOW_HANDOFF.md`. Display only: no risk, order, auth, sizing or broker code touched.
* Not done: alerter changes (read-only here; accounts are on the Mac), flow as a trade trigger (owner decision), a Mac auto-start
  for the platform (needs the owner; the platform still needs a running process and token). Not verified: live Yahoo data, browser rendering.

## 2026-11-16: flow-following strategies (owner request, run 18c)

* Added `FlowFollowStrategy` with two modes and `OPTPLAT_STRATEGY` selection in `__main__.py` (default `liquid-trend`). 5 tests, 205 pass.
* Risk policy, sizing, auth, broker untouched; proposals still pass through the same risk gate and size cap. Paper only.
* Not verified: live Yahoo chains, how often flows pass the filters, any outcome. Not done: relaxing min DTE (owner), a dashboard strategy switch, alerter lanes (Mac-only; see ALERTER_FLOW_HANDOFF).

## 2026-11-16: worst-case line in the glance strip (scheduled challenger run 19)

* Alerter unchanged at `80672a6`; read `goal_sprint.py` (see comparison doc). Monday: no weekend scan.
* UX challenge: the owner could not see at a glance how much open premium can be lost outright. Added a display-only "Worst case today"
  line to `buildGlance` (textContent only). No risk, order, auth, sizing or broker code touched.
* Verified: 205 tests pass (existing node-harness test extended); app.js parses. Not verified: rendering in a browser.
* The owner's Mac copy is a manual git clone; merged code is not there until the owner pulls. PR/merge result: see PR.

## 2026-11-16: multiple-testing note (scheduled challenger run 20)

* Alerter moved to `30c64d7` (whale thesis dossiers, GEX confluence policy); read, see comparison doc. Monday: no weekend scan.
* UX/challenge 3: three strategies are selectable but Results showed one total. Added display-only `multiple_testing` to `/api/results` and a Results row (textContent only). No risk, order, auth, sizing or broker code touched.
* Verified: 206 tests pass. Not verified: rendering in a browser; per-strategy results (orders do not record the strategy).
* The owner's Mac copy is a manual git clone; merged code is not there until the owner pulls. PR/merge result: see PR.

## 2026-11-16 (run 21, challenger)

* Changed: dashboard glance now shows "Strategy in use" from `/api/engine/status.strategy` (name, version, no-edge note, results-not-split warning); unknown shows a warning. Frontend only.
* Verified: `python -m pytest -q` 206 pass (glance node test extended, runs under node 22). Alerter unchanged at `30c64d7`.
* Not verified: not viewed in a real browser; no real market data (cloud run, Monday, no weekend scan). Not on the owner's Mac until they pull their clone.

## 2026-11-16 (run 22, challenger)

* Alerter unchanged at `30c64d7`; read `market_clock.py`. Monday: no weekend scan.
* Changed: `upcoming_closures()` in `market_clock.py`, `market.upcoming` in engine status, one glance line. Display only; holiday table, risk, auth, broker untouched.
* Verified: 208 pass (2 new tests, node glance test extended). Not verified: browser rendering; real data (cloud run). Not on the owner's Mac until they pull their clone.

* 2026-11-16 (run 23): Added display-only last-trade age to Top candidates (`ChainRow.last_trade_at`, `last_trade_age_hours`, dashboard column). Verified: 210 pytest pass, `node --check app.js`. Not verified: rendering in a real browser, behaviour on real Yahoo data (unreachable from cloud). No risk/order/auth/broker change. Mac copy is a manual clone; arrival not confirmed.

## 2026-11-16 (run 24): glance sorted by urgency

* Alerter unchanged at `30c64d7`; read `technical_confluence.py` (see COMPARISON_ALERTER). Monday, no weekend scan.
* Changed: `renderGlance` orders lines bad, warn, ok (stable) and shows counts. Frontend only; DOM still textContent only.
* Verified: `python -m pytest -q` 210 pass, including the node harness (ordering and stability asserted). Not verified: appearance in a real browser; Mac copy is a manual git clone, so merged code is not on the Mac until the owner pulls.

## 2026-11-16 (run 25): no-daily-loss-halt glance warning

* Alerter unchanged at `30c64d7`; read `feedback.py`. Monday, no weekend scan.
* Changed: one glance note when auto entries are ON saying there is no daily loss halt. Frontend only; DOM textContent only.
* Verified: 210 pytest pass (node glance test extended). Not verified: real browser. Mac copy is a manual git clone; merged code is not on the Mac until the owner pulls.

## 2026-11-16: merged `main` into `agent/integration` (interactive, owner said always attempt it myself)

* `main` had 55 commits from per-topic agent branches; many re-implemented features integration already had. Resolution rules: integration wins where both sides built the same thing; main-only features are kept; nothing was deleted from either side.
* Name clashes resolved: main's `evaluation.py` (closed-trade summary, `/api/results`) is now `closed_trades.py` (integration's `evaluation.py` is the replay-based strategy evaluation); main's quote recorder methods are `record_market_snapshot`, `record_market_quotes`, `recorded_market_snapshots`, `market_recorder_counts`, with their tests in `tests/test_market_recorder.py`; main's `docs/CHALLENGES.md` and `docs/COMPARISON_ALERTER.md` are kept as `docs/CHALLENGES_MAIN.md` and `docs/COMPARISON_ALERTER_MAIN.md`.
* Two recorders now run side by side (integration's `snapshots` table and main's `market_snapshots`/`market_quotes`), so recorded data is stored twice. Owner or a later run should pick one; both are bounded by their own retention settings.
* Dashboard: integration's v2 layout is the base. Main's glance strip, results panel, why-skipped, top candidates, flow radar and GEX panels sit on the Desk page; main's exit levels are added to each position card; main's `renderDecisions` became `renderCycleDecisions`. Runner health merged (stall check kept from integration; failure counters and `status(now)` from main). `__main__` keeps both the strategy choice (`OPTPLAT_STRATEGY`) and the event calendar.
* Test change to say plainly: the node harness in `test_glance_summary_is_text_only_and_flags_unsafe_states` gained browser stubs (matchMedia, location, history) because the v2 script touches them at load; no assertion was changed.
* Verified: full suite, 644 passed; headless Chromium against the demo server loaded every page with no script errors and showed the build id, glance and results. Not verified: real data, the Mac, the GitHub workflow.

## 2026-11-16: evolution plan adopted, nightly export built (interactive)

* Owner approved the nightly export and rewriting the daily agent around `docs/EVOLUTION_PLAN.md`; no paid data (free data improves pricing realism, not the choice of option, so the model must show better decisions first).
* Found that this repository is PUBLIC, so the export cannot live here. `export.py` writes allow-listed tables (orders, audit, decisions, equity, lane_trades, tracker and scan tables, hypotheses, and state keys with the prefixes `challenge:`, `lane_mark:`, `optlane_last_*`) as gzipped JSON lines plus a manifest; raw snapshots are left out; any key that looks like a credential or account is redacted; the database is opened read-only. `deploy/export_push.sh` runs nightly at 21:15 local through a third LaunchAgent and refuses to push unless `gh repo view` says the destination is private.
* Not done: the private repository does not exist yet and `OPTPLAT_EXPORT_REPO` is unset, so nothing is exported until the owner creates it. The shadow book (Phase 1 item 1) is the next build.
* Verified: new tests (redaction, allow-list, read-only, reproducible output, fail-closed script text). Not verified: the push on macOS, `gh` availability on the Mac.

## 2026-11-16 (scheduled improvement run): shadow book, first slice

* Backlog item 000 (evolution plan Phase 1.1). Helps every Phase 2 hypothesis (S1, E1-E5, X1-X3) by creating the recorded bid paths they need.
* Changed: `shadow.py`, two store tables, a scan hook (wrapped so it can never break a scan), `GET /api/shadow` (gate progress; never says the gate passed because the export streak is invisible to it), export allow-list. Entry is the ask, exit the bid on a path point; a contract missing from a later chain leaves a gap, not a guess.
* Decision made: selection is generic (6 most active liquid contracts per underlying, spread at most 25%, 7 to 120 days to expiry). Per-strategy candidates, IV percentile and days to earnings are NOT recorded yet and are flagged in each row's `missing_features`.
* Verified: `python -m pytest -q` 657 pass (new `tests/test_shadow.py`). Not verified: real Yahoo chains, scan time cost with the extra writes, the Mac. No risk, order, auth, sizing or broker code touched; no schema deletion of existing data.

## 2026-11-17 (challenger run): independent observations

* Alerter moved `30c64d7` to `9eb85e0` (whale dossiers, experiment desk); read `experiment_desk.py`, see COMPARISON_ALERTER. Tuesday: no weekend scan.
* Changed: `shadow.one_per_underlying_day` and `independent_observations` in the shadow report (evolution plan Phase 1 item 4). Helps S1 and E1-E5, which need one observation per name per day. Gate thresholds untouched (owner's).
* UX challenge UX-1 logged: the shadow book/research progress has no dashboard view.
* Verified: `python -m pytest -q` 659 pass. Not verified: real data, browser, the Mac. Mac copy is a manual git clone; merged code is not there until the owner pulls.

## 2026-11-17 (challenger run, larger change at the owner's request)

* Owner asked for larger improvements instead of one small change: market sentiment (call/put ratio, volumes, bull/bear reading) on index funds and mega-caps, spot gamma, net-GEX heat map, GEX chart with flip, call wall and put wall, earnings with expected moves, and a UI where they can see how strategies and agents work.
* Changed: `context.py` (sentiment by volume, premium and open interest; per-strike modeled gamma; walls; flip; ATM-straddle expected move), scanner always reads the 12 core tickers and stores `market_context`, `GET /api/context`, a Context page (textContent and SVG only), `docs/OWNER_ROADMAP.md` with the next items.
* Decisions made: reading bins (call-heavy at 1.3 or more, put-heavy at 0.7 or less) fixed in advance and labelled descriptive; index put-heavy is not called bearish (hedging); walls are the largest modeled strike above or below spot.
* Verified: 664 pytest pass (5 new in `tests/test_context.py`, page list in `test_dashboard.py` extended); headless Chromium on the fictional demo data showed all sections with no script errors.
* Not verified: real Yahoo chains (unreachable from the cloud), scan time with 12 extra chains, the Mac. Nothing changes what any lane trades. Earnings dates are unknown without a source.

## 2026-11-18 (owner asked: why is 127.0.0.1:8800 unreachable, and build repeatable strategy tests)

* Port 8800: a clean start of current `main` serves the dashboard on 8800 (checked in the cloud: health 200). The Mac copy is a manual clone started by hand, so the page only exists while a terminal runs `python -m optplat`; Firefox also searches the web unless `http://` is typed. Not verified on the Mac. Added `start-platform.command` (creates the venv, opens the browser) and a README note.
* Changed: `lab.py` (four pre-declared daily-close strategies, win rate with Wilson interval, later-30% check, three-best-removed, 4 windows, regime split by SPY vs its 50 day average, 300 random-entry repeats with p-value, Bonferroni bar), `python -m optplat.lab`, `/api/lab`, `/api/lab/run`, a Research page panel.
* Verified: 672 pytest pass (8 new, including no-look-ahead, determinism, and a planted edge that passes while pure random walks do not). Fictional demo walks show every rule NOT_PROVEN, as they should.
* Not verified: real Yahoo bars (unreachable from the cloud), the Mac. Underlying not options; stops on closes only; a pass would mean "not refuted yet", never an edge. Nothing here changes any lane.
## 2026-11-17 (scheduled improvement run): exit replay harness

* Evolution plan Phase 1 item 3. Helps X1 (take-profit/stop grid), X2 (time stop), X3 (trailing stop) and gives E1-E5 an outcome to compare. Phase 1 gate not met (no real shadow-book data seen), so no hypothesis was registered or resolved.
* Decision made: took (c) before (a)/(b) of backlog item 000: per-strategy following needs strategy plumbing in the scan hook, and days to earnings has no free source yet; the harness is self-contained and testable now.
* Changed: `exit_replay.py` (rules, replay over independent observations, summary, paired `compare` with the plan's mechanical bar: later 30% of dates, seeded 95% bootstrap, minus top three), `GET /api/shadow/exits`. Entry ask, exit bid, plus a stressed exit (bid minus half spread); stop checked before take-profit; unresolved paths counted, never guessed. Merged `origin/main` into integration first (clean).
* Verified: `python -m pytest -q` 676 pass (12 new in `tests/test_exit_replay.py`). Not verified: real data. The private data repository (`options-platform-data`) is not attached to this session, so no real results were read. Every rule in the grid counts towards a stricter bar once hypotheses are registered; the report is exploratory. No risk, order, auth, sizing, broker or schema change.

## 2026-11-18 (challenger run): research progress panel

* Alerter unchanged at `9eb85e0`; read `sizing.py` (see COMPARISON_ALERTER). Wednesday: no weekend scan.
* Changed: Desk page "Research progress" panel built by `buildResearchProgress` from `/api/shadow`: gate progress per line, the independent sample next to the followed count, a note that the export streak is invisible here, and an unknown or fictional state shown as a note. textContent only. Display-only; nothing a lane trades changed.
* Logged: UX-3 (per-strategy-account performance needs alerter data on the Mac, not faked), UX-4 (one why-taken-or-skipped feed).
* Verified: `python -m pytest -q` 677 pass (1 new node-harness test). Not verified: real shadow data, the panel in a real browser, the Mac. The Mac copy is a manual git clone: the owner must pull; arrival is not confirmed.

## 2026-11-18 (scheduled improvement run): IV percentile in the shadow book

* Evolution plan Phase 1 item 1(b). Helps E2 (low IV vs high IV for that name), which cannot be tested without it. Gate not met and no real data seen, so no hypothesis registered or resolved.
* Merged `origin/main` into integration first (clean). Decision made: a name's IV level is the median IV of contracts within 5% of spot and 7 to 120 days out, stored as `name_iv` on each follow; `iv_percentile` is the share of that name's earlier daily levels below today's, written only with at least 20 prior days (before that it stays listed in `missing_features`, never zero). Past days only, so no look-ahead.
* Verified: `python -m pytest -q` 689 pass (3 new in `tests/test_shadow.py`). Not verified: real chains, the 20-day warm-up on real data (history window is about 35 trading days, enough for the minimum). The private data repo `options-platform-data` was not attachable from this session, so no real results were read. Days to earnings is still missing. No risk, order, auth, sizing, broker or schema change.

## 2026-11-19 (interactive, owner asked to log two Discord callouts and learn from them)

* Callouts: BABA 90C and NBIS 150C, both Dec 24 2026, posted 19 Nov (size Large and Medium, entry $3.50 and $3.90) by a Discord poster. Added `callouts.py` (record, summary, CLI), `GET/POST /api/callouts`, a scanner hook that reads chains for names with an open callout (they are outside the universe), and a shadow-book split so callouts never count towards the gate or the independent sample. Registered E6 (post-earnings entries, split by pre-event run-up) and C1 (size label) in the plan with criteria before any result.
* Decision: the posted price is stored as the entry ask and flagged as unverified; the size label is an ordinal, never a sizing input. The posting time zone is unknown and recorded as missing.
* Source quality, said plainly: the BABA figures come from a Reuters report; the Nvidia chip rule, the Microsoft oversight and the Nvidia board stories reached me through aggregator summaries and were not checked against primary sources; two sources gave different BABA prices. None of it feeds the model.
* Verified: `python -m pytest -q` 702 pass (13 new in `tests/test_callouts.py`). Not verified: real chains for BABA or NBIS, the scanner hook against a live provider, the Mac. The two callouts are NOT in any database yet: this cloud session cannot reach the owner's `state.db`; they must be logged on the Mac (command in the PR).

## 2026-11-19 (interactive): dashboard kept showing Connect

* Cause: the token was kept in `sessionStorage` (one tab only), the managed install never opened a tokened link, and a one-off token changed every run. A plain URL in any other tab or browser showed Connect.
* Changed: token kept in `localStorage` for 127.0.0.1 (moved over from the old session copy, dropped when the server rejects it, and a tokened link pasted into an open tab now works); installer opens the tokened dashboard and writes `Open Options Dashboard.webloc`; `start-platform.command` keeps one token between runs; double-click `Install-On-Mac.command`.
* Decision NOT taken: a server endpoint that hands the token to any local page would make a plain URL connect on its own, but it loosens auth, which CLAUDE.md rule 7 forbids without the owner changing that rule. Left for the owner.
* Verified: headless Chromium against a real server: plain first visit shows Connect; one tokened visit connects; a new tab and a refresh on the plain URL stay connected; a stale token is dropped. `python -m pytest -q` passes. Not verified: macOS (installer, webloc, launchd), the Claude desktop browser's storage, an update arriving on the Mac.

## 2026-11-19 (interactive, owner decision): automatic connection

* Owner said losing authentication is fine for now (local, paper only, cloud later) and wants no manual steps. Done in the narrowest way: `GET /api/session` returns the token only to the same machine (client 127.0.0.1 or ::1, local Host, a custom page header, no cross-site Sec-Fetch-Site, matching Origin). The dashboard calls it when it has no token or the saved one is rejected, so a plain URL connects and a server restart recovers by itself. All other routes still check the token. Recorded as a dated owner exception under CLAUDE.md rule 7, with the condition that it is removed before any non-local use. `OPTPLAT_REQUIRE_PASTED_TOKEN=1` switches it off.
* Verified: pytest; headless Chromium (see PR). Not verified: macOS, the Claude desktop browser.
## 2026-11-19 (challenger run): taken-or-skipped feed

* Alerter moved `9eb85e0` to `5dca972` (11 commits: matched paper research, event readiness, Mac updater keeps the ledger on rollback, technical entry challenge). Read `matched_research.py` and `event_risk.py`; see COMPARISON_ALERTER. Thursday: no weekend scan.
* Challenged: the platform has no registration timestamp separating exploratory from forward samples (alerter does), and lanes do not share a matched denominator. Logged in the comparison; nothing changed there.
* Changed (UX-4): Desk "Latest decisions" is now "Taken or skipped, and why". `decisionVerdict` gives each journal line one verdict (taken, exit, blocked, skipped, committee opinion, other); an unrecognised disposition shows as "Other: <name>", never as taken. Tally line on top, "Rule:" text per line, fictional lines flagged. textContent only; display only; no lane, risk, sizing or auth code touched.
* Verified: `python -m pytest -q` 690 pass (1 new node-harness test). Not verified: real journal data, a real browser, the Mac. The Mac copy is a manual git clone at ~/options-platform: the owner must pull; arrival is not confirmed.

## 2026-11-19 (scheduled improvement run): shadow book follows each strategy's top picks

* Evolution plan Phase 1 item 1(a). Helps S1 (does the ranking score beat a random pick from the same filtered list): the shadow book now holds each strategy's ranked proposals, so the comparison list exists. Phase 1 gate not met and no real data seen, so no hypothesis was registered or resolved.
* Merged `origin/main` into integration first (fast-forward). Decisions made: top 3 proposals per strategy per chain; every strategy runs (active one, liquid-trend, flow-otm, flow-near); a followed contract gets `chosen_by` entries (strategy, version, rank, score), first rank per strategy and day kept; a strategy that raises or proposes a contract missing from the chain is skipped. The generic most-active selection is unchanged. Strategy-only follows count towards the gate like any follow.
* Changed: `shadow.strategy_picks`, `observe(..., strategies)`, `Store.tag_shadow_follow`, `Scanner(strategies=)`, engine wiring. No risk, order, auth, sizing, broker or schema change (tags live in the JSON payload). Nothing a lane trades changed.
* Verified: `python -m pytest -q` 711 pass (2 new in `tests/test_shadow.py`). Not verified: real chains, scan time with extra propose() calls, the Mac. The private data repo `options-platform-data` is not attached to this session, so no real results were read. Still open: following the five options lanes, days to earnings.

## 2026-11-20 (interactive): keep earlier paper history on install

* Owner asked whether trades were deleted. Nothing merged deletes them: a hand-started platform keeps `optplat.db` in the folder it ran from, while the managed install uses `~/Library/Application Support/OptionsPlatform/optplat.db`, so a new install showed empty history and the old file was untouched.
* Changed: `deploy/migrate_db.py` (run by `install_mac.sh` after stopping the server) searches Downloads, Documents, Desktop and the home folder two levels deep for `optplat.db`, picks the one with the most orders and COPIES it (SQLite backup) into the data folder. It never overwrites a database that has orders, parks an empty one as `optplat.db.empty-<time>`, ignores the alerter's `state.db`, and lists other candidates without touching them.
* Not done: the alerter's JSON reports and `state.db` use a different layout and are not imported into the platform. A restore from the private data repository is not built.
* Verified: pytest (4 new in `tests/test_migrate_db.py`: most-orders wins, existing history kept, empty parked, unreadable ignored). Not verified: macOS, folder-permission prompts for Downloads/Documents/Desktop, the owner's real files.


## 2026-11-20: filter for the "Taken or skipped, and why" feed (daily challenger, UX-5)

* Alerter moved `5dca972` to `8aa674d` (7 commits). Read `position_plans.py` and the $5K swing account (notes in `docs/COMPARISON_ALERTER.md`).
* Change: Desk feed gets filter chips with counts. "Orders placed (paper)" holds only filled entries, placed exits and orders in progress; committee opinions, blocks, skips and unrecognised lines each have their own group, so an opinion is never read as an order. Pure JS function, textContent only, test through the node harness. No backend, risk, sizing or auth change.
* Verified: `python -m pytest -q` 716 passed (715 baseline + 1 new). Not verified: alerter tests, a real browser, real data (cloud, Friday, no weekend scan).
* Logged challenge 9 (exit rules saved at entry). The platform Mac copy is a manual git clone: merging does not deliver it; the owner pulls it.

## 2026-11-21 (scheduled improvement run): days to earnings in the shadow book

* Evolution plan Phase 1 item 1(b). Helps E4 (skip entries within 7 days of earnings), E2/E6 (need earnings context per follow). Phase 1 gate not met and the private data repo `options-platform-data` is not attached to this session, so no real results were read and no hypothesis was registered or resolved.
* Merged `origin/main` into integration first (clean). Decisions made: look MAX_DTE (120) days ahead; `earnings_status` is `known`, `etf` or `none_in_window`; a source that cannot answer leaves `days_to_earnings` in `missing_features` (never zero); dates labelled `unofficial estimate`. Calendar is cached 12h per symbol, one lookup per chain per scan, failures swallowed.
* Changed: `shadow.earnings_context`, `features(earn=)`, `observe(calendar=)`, `Scanner(calendar=)`, engine passes its calendar. No risk, order, auth, sizing, broker or schema change.
* Verified: `python -m pytest -q` 718 pass (2 new). Not verified: real Yahoo responses, scan time with the extra lookups, the Mac. Still open: days since earnings and the 5-day pre-event return (E6), following the five options lanes separately.

## 2026-11-21 (interactive, owner request): Desk and navigation redesign

* Owner asked for a cleaner first screen with real information at a glance, no $100,000 headline while nothing trades, a better heat map position, a useful Agents overview, and the Tracker de-emphasised.
* Decisions made: (1) Desk: the 13-line "At a glance" and "Research progress" lists are folded into one attention bar (worst level, count, most urgent line; opens by itself only when something needs action); (2) headline is realized P&L after fees ("No closed trades yet" when none), with KPI cards for open positions, closed trades, winners, drawdown, and the paper balance shown small and dimmed; (3) open positions and the taken-or-skipped feed sit side by side; Results check is collapsed; (4) Market heat map sectors lay out in a grid so less scrolling; (5) Agents gets "Where each agent stands now" cards (latest call, support/oppose/abstain tally, first reason); (6) Tracker link moved to the bottom of the nav and labelled rarely used (nav-order test updated for that deliberate change; every link still needs a page and a question). All element ids kept.
* NOT done, needs the owner: automatic entries stay OFF by default (CLAUDE.md rule 2 forbids making it default-on); the owner turns it on in Controls (Settings, "Automatic entries", Save settings; it requires automatic exits). Swing rule has no reason-to-buy beyond technicals: needs a free, verifiable source for fundamentals/catalysts; recorded in BACKLOG, not built. Short-term and Context pages untouched.
* Verified: `python -m pytest -q` 718 pass; headless Chromium screenshots of Desk and Agents on the fictional demo server. Not verified: a populated Desk (open positions, many closed trades), Market heat map after the grid change, mobile width, the Mac.

## 2026-11-21 (daily challenger): open trades keep their saved exit rules; weekend scan

* Alerter moved `8aa674d` to `3dd2733` (2 commits). Read `session_marks.py` (notes in `docs/COMPARISON_ALERTER.md`).
* Challenge 9 answered by reading `optionlanes.py`: stop %, target % and `max_hold_bars` come from the trade's saved `open_payload`. Added 3 tests that change the lane default after entry and require the old rules still apply; a mutation that read the live default failed all three. No source change. Still live-read: the `expiry_near` 2-day rule, `FLAT_BY` and the swing trend rule (logged, not changed: they affect what lanes trade, so the owner decides).
* UX challenge (UX-6): no upcoming-events view in the app; the plan file holds hand-copied macro events with their source.
* Weekend scan: Yahoo unreachable, so no strategy output and no candidates. `docs/MONDAY_PLAN.md` holds macro events and underlying prices from TradingView, labelled; the price moves look extreme and are marked unverified.
* Verified: `python -m pytest -q` (718 baseline plus 3 new). Not verified: alerter tests, option data, a real browser, the Mac. The Mac copy of the platform is a manual git clone at ~/options-platform; merging does not deliver it, and arrival is not confirmed.

## 2026-11-22 (scheduled improvement run): days since earnings and 5-day return in the shadow book

* Evolution plan Phase 1 item 1(b). Helps E6 (calls after vs before earnings, split by pre-report run-up) and E4. Gate not met; the private data repo `options-platform-data` is not attached, so no real results were read and no hypothesis was registered or resolved.
* `origin/main` had nothing integration lacked. Decisions made: Yahoo only lists upcoming dates, so a past report date is learned from an earlier follow's `next_earnings` once it has passed (`shadow.last_earnings`, labelled `earlier shadow-book estimate`, absent when unknown); `return_5d_pct` is the trailing return over the snapshot's last 6 daily bars. `MISSING_FEATURES` left unchanged (existing test kept); absence of the new fields means unknown.
* Limit: this is the trailing 5-day return at follow time, not the return before the report; E6 needs the later bid-path underlying prices for that. Names followed only after a report was already past get no date until a follow predates it.
* Verified: `python -m pytest -q` 724 pass (3 new). Not verified: real Yahoo data, the Mac. Merged to main: see PR below.

## 2026-11-22 (daily challenger): partial open P&L is flagged; weekend scan

* Alerter still `3dd2733`. Read `entry_quality.py` and `day_limits.py` (notes in `docs/COMPARISON_ALERTER.md`): the alerter has a correlated-basket cap the platform lacks (challenge 11, needs the owner).
* Challenge 10: `shortterm.lane_report` and `trades.build_trades` summed open P&L over marked trades only. Added `unrealized_complete` (both) and `unmarked_open` (lanes); the lane page and compare table now say "partial" without gain/loss colour. Numeric values unchanged. UI is display only; no risk, order, sizing, auth or broker change.
* Weekend scan: Yahoo refused again (HTTP 000), so no strategy output and no candidates. `docs/MONDAY_PLAN.md` refreshed with TradingView prices, RSI and SMAs and the calendar; single source, labelled research.
* Verified: `python -m pytest -q` 725 pass (1 new test, 1 assertion added to an existing test; nothing weakened); `node --check` on app.js. Not verified: alerter tests, option data, a real browser, Desk equity path, the Mac. The Mac copy is a manual clone at ~/options-platform; merging does not deliver it and arrival is not confirmed.

## 2026-11-23 (scheduled improvement run): the five options lanes are followed in the shadow book

* Evolution plan Phase 1 item 1(a), lanes half. Helps S1 (ranking score vs a random pick from the same list): each lane's chosen contract now sits in the shadow book with its day's alternatives. Gate not met; the private data repo `options-platform-data` is not attached (add_repo unavailable), so no real results were read and no hypothesis was registered or resolved.
* Merged `origin/main` into integration first (clean). Decisions made: the follow is written when a lane picks a contract (before sizing and vetoes), so a pick the lane then skipped is still followed; tag is `lane:<name>` in `chosen_by`, rank 1, score none; the context (IV percentile, earnings) is shared with `observe` through the new `shadow.context`; any error is swallowed so a lane entry never fails because of research code.
* Changed: `shadow.context`, `shadow.follow_lane_pick`, one call in `OptionLane._enter`. No risk, order, sizing, auth, broker or schema change; no lane decision changed.
* Verified: `python -m pytest -q` 726 pass (1 new). Not verified: real chains, whether lane symbols are read by the engine scan (a pick outside it has an entry but no path), the Mac.

## 2026-11-23 (daily challenger): open P&L in the all-accounts tables says when it is partial

* Alerter still `3dd2733`; read `market_breadth.py` (notes in `docs/COMPARISON_ALERTER.md`). Monday, so no weekend scan.
* Challenge 10 / UX-7: `alltrades.build_all` summed open P&L treating an unmarked open trade as 0, so the Desk all-accounts table and the Trades sources table looked complete. Added `open_complete` and `open_unmarked` to every source and summary, and the tables show "partial, N unmarked" (no gain/loss colour). `open_pnl` itself is unchanged. No risk, order, sizing, auth, broker or schema change.
* Verified: `python -m pytest -q` 727 pass (1 new test in `tests/test_alltrades.py`), `node --check` on app.js. Not verified: alerter tests, a real browser (the label is not covered by a JS test), real data, Desk KPI cards, Orders page, Desk paper equity.
* The Mac copy of the platform is a manual git clone at ~/options-platform: merging does not deliver it, and arrival is not confirmed.

## 2026-11-23 (interactive, owner question): why puts into a broad bounce

* Finding (read from the code, not from the owner's live positions, which this session cannot see): `LiquidTrendStrategy` decides call or put per name only from that name's own daily closes (put when close < 20-day average < 50-day average). After a deep sell-off nearly every name satisfies that, so puts pile up on SPY and others at the same time. Nothing reads market breadth, SPY, or an oversold/bounce state. The technical agent only multiplies confidence by 0.6 when RSI is below 25, never opposes, and the committee is in shadow mode, so it changes nothing. Risk caps limit two contracts per name and side, not total net direction across names.
* Caution: one bounce day does not show calls would have done better; the same rule made money on the way down. So no live change was made.
* Decision (owner choice): registered as hypothesis R1 in `docs/EVOLUTION_PLAN.md` with pass criteria (same as every row) written before any result. Not runnable until the shadow book records SPY RSI, drawdown from the 20-day high and day return per follow; added to BACKLOG.
* Not done: the `ponytail` repository (github.com/dietrichgebert/ponytail) is outside this session's allowed repositories and no add-repo tool is available, so it was not fetched.

## 2026-11-24 (interactive, owner decision): market regime steers calls versus puts

* Owner decision: overall market state must decide whether to buy calls or puts, and RSI alone is not enough. Built `regime.py`: a count of signals (SPY RSI14, drawdown from the 20-day high, distance from the 20-day average, day and 3-day return, plus the share of names up and the VIX when known). A new put is blocked when the market is oversold twice over, oversold and bouncing, or bouncing hard twice; calls the mirror image. It only tightens entries, never sizes or exits, and unknown data never blocks.
* Wired into the main engine (journal `SKIPPED_REGIME` with the reading, cycle result `BLOCKED_REGIME`) and into `OptionLane._enter` through the shared `Feed`, which covers the five option lanes and the challenge. `OPTPLAT_REGIME_GUARD=0` switches it off. Not wired into the swing and short-term share lanes.
* Thresholds are my engineering choices made before any result, not tuned and not an edge; R1 in the plan tests them. An implausible VIX (a provider inventing a bar) is ignored.
* Verified: `python -m pytest -q` 737 pass (10 new in `tests/test_regime.py`; the demo market first showed a bogus VIX of 414 that the guard counted, now bounded). Not verified: real SPY/VIX data from Yahoo (`^VIX` bars), breadth is not fed in yet, the effect on live paper entries, the Mac.

## 2026-11-24 (scheduled improvement run): market-regime reading recorded on every shadow follow

* Evolution plan Phase 1 item 1(b), the part R1 was waiting for. Helps R1 (regime guard on new puts/calls): each follow now carries `regime_label`, `regime_blocks_puts`, `regime_blocks_calls` and `regime_facts` (SPY RSI14, drawdown, day and 3-day return, VIX/breadth when known), so blocked and unblocked entries can be compared on the same bid paths. Gate not met; the private data repo `options-platform-data` is not attached, so no real results were read and no hypothesis was registered or resolved.
* `origin/main` had nothing integration lacked. Decisions made: the reading is recorded whether or not the guard is switched on (`shadow.regime_fields`); one cached SPY read per chain; an unknown reading or any error leaves the fields absent (never guessed, never stops a follow). Wired through `Scanner(regime=...)` from the engine and `follow_lane_pick` from the lane `Feed`. Recording only: no entry, sizing, exit, risk or schema change (features are a JSON blob; export unchanged).
* Limit: follows made before this change have no regime fields (unknown). The regime is the reading at follow time from the shared 15-minute cache.
* Verified: `python -m pytest -q` 739 pass (2 new in `tests/test_shadow.py`). Not verified: real SPY/VIX data, the Mac.

## 2026-11-25 (interactive, owner request): Desk and Trades redesign

* Owner feedback: the Desk buried "All accounts and lanes" under a long taken/skipped feed, Trades chose the lane from a dropdown, and the look was plain. Changes (display only, no risk, order, sizing, auth, broker or API change): Desk order is now status, headline beside the chart, accounts and lanes as clickable cards, then positions beside an Activity feed. Activity defaults to orders and blocks, folds runs of routine skips into one opened-on-demand line and shows 8 items with "Show more". Trades has lane tabs (count and realized result each) instead of the dropdown; the by-lane table is folded away. Rounded gradient cards, eyebrow labels and bigger tabular numbers, taking cues from the options alerter.
* Test change: `test_decision_feed_verdicts_are_plain...` asserted the old heading text "Taken or skipped, and why"; the heading is now "Activity", so the assertion checks the new subtitle. Nothing else weakened; unknown filter ids still fall back to All.
* Verified: `node --check`, screenshots of Desk and Trades at 1440px and 390px (dark) on the fictional demo market, `python -m pytest -q` 738 pass. Not verified: light theme visually, real data, the other pages (Options, Swing and so on keep the old look and pick up only the shared card/heading styles), the Mac.
* CI fix: `tests/test_regime.py::test_engine_blocks_and_journals_a_put_into_a_bounce` used the wall clock, and on 2026-11-24/25 the fictional demo market proposed only calls, so no put was ever blocked (red on integration too). Root cause is the unpinned clock; the test now pins it (same assertions, verified to block on four different dates).

## 2026-11-25 (interactive, owner request): the Now page is built into the Desk

* From the design proposal (canvas "Autopilot Desk redesign proposal"), build step 1. Display and derived readings only; no API, risk, order, sizing, auth, broker or schema change. The Desk now opens with a verdict band (All clear, Watch or Act now, with a headline), three vitals (safety, result against the frozen baseline lane, evidence), a "Needs you" list and a count badge on the Desk nav. The old status list (`#attn`) moved to the bottom as the full notes; `#trust-verdict` stays in the DOM, hidden, because `renderTrust` still writes it.
* Decisions made: the state comes from the existing glance lines; standing cautions (automatic entries on, no daily loss halt, "only N closed trades", which the meter already shows) never raise Watch; fictional data always does. Evidence levels: under 10 closed trades is too early, 10 to 29 building, 30 or more enough to look at (30 is the existing minimum, never proof of an edge). Open exposure leaning one way (4 or more open option trades, 3 or more names, over two thirds puts or calls) raises Watch: an engineering threshold chosen before any result, display only, it blocks nothing. "Since you last looked" counts the latest 100 journal lines newer than the last visit kept in this browser's localStorage (try/catch; first visit says so).
* Verified: `python -m pytest -q` 744 pass (5 new in `tests/test_now_page.py`, run under node); the page in a real browser on the fictional demo market, which found and fixed a bug the unit tests missed (the trades object was passed where a list was expected). Not verified: light theme of the new band, phone width, real data, the Mac, the clean state (the demo never shows All clear).

## 2026-11-25 (interactive, owner request): Lanes page

* Design proposal build step 2. New Lanes page (nav, after Trades): every account and lane on the same terms from `/api/alltrades`, sorted by evidence first then result; a market-exposure bar of all open option trades; a selected-lane panel. Display only; no API, risk, order, sizing, auth, broker or schema change. The old Options, Swing and Short-term pages are untouched and still reachable; merging them into Lanes is a later step.
* Decisions made: a lane is called ahead of or behind the frozen baseline only with at least 10 closed trades of its own and a baseline that has closed trades; otherwise "Too early" or the open/none-closed wording. A lane with 3 or more open trades all on one side is flagged Watch. Roles are inferred from the lane id (main = Account, `frozen-baseline` = Benchmark, shares lanes = Shares, rest = Experiment). The nav-order assertion in `tests/test_dashboard.py` gained "lanes" because a page was deliberately added.
* Verified: `python -m pytest -q` 745 pass (1 new test, 7 verdict cases under node); the page in a real browser on the fictional demo market with no script errors. Not verified: light theme, phone width, real data, the Mac.


## 2026-11-25 (trade file for lane trades)

* Design proposal build step 3. Choosing an options lane or challenge trade (Trades page, Lanes page) now opens the same side drawer as the options account instead of a small inline note: result, the trade, why it entered, a stop/paid/target ladder, and how it ended with the post-mortem. Display only; no API, risk, order, sizing, auth, broker or schema change. Share lanes still open the inline file.
* Verified: `python -m pytest -q` 746 pass; the drawer in a real browser on the fictional demo market, dark desktop and light phone, no script errors. Not verified: closed-trade post-mortem rendering in a browser, real data, the Mac.

## 2026-11-25 (Lab page)

* Design proposal build step 4. The Research page is now the Lab (nav label and title; route unchanged): a Phase 1 gate band at the top shows each gate line as a bar (trading days, underlyings, contracts followed, paths complete), a plain verdict, and where registered hypotheses stand. Display only; no API, risk, order, sizing, auth, broker or schema change.
* Bug found and fixed: `app.js` had two functions named `renderResearch`; the later one silently replaced the earlier, so the "Registered experiments" table never rendered and the hypothesis list was fed to the progress renderer. Renamed to `renderHypotheses` and `renderResearchProgress`; a new test fails on any duplicate top-level function name.
* Decisions made: the band never says the gate is passed; at best "Ready for your check", because the export streak is invisible to this page and registering a hypothesis stays a human decision. Fictional data always reads "Too early".
* Verified: `python -m pytest -q` 748 pass; the page in a real browser, dark desktop and light phone, no script errors. Not verified: a populated hypothesis list, real data.

## 2026-11-25 (System page)

* Design proposal build step 5. The Controls page is now System (nav label and title; route unchanged) and opens with a band: an autonomy ladder (Off, Observe, Paper auto, and a locked Real money step), a readiness checklist and read-only guardrails. Display only; every switch and button below it is unchanged. No API, risk, order, sizing, auth, broker or schema change.
* Decisions made: the ladder step is derived from existing settings (kill switch on = Off; entries and exits both on = Paper auto; otherwise Observe). Step 4 is always shown locked; nothing on the page can move to it. "Operations" always reads "You confirm" because the page cannot see whether the kill switch was ever tested; a stalled runner reads "Runner stalled". Entry quality counts closed trades across every lane and uses the same too-early/building/enough thresholds as the Now page.
* Verified: `python -m pytest -q` 749 pass; the page in a real browser, dark desktop and light phone, no script errors. Not verified: kill-switch-on and entries-off states in a browser (covered under node only), real data.

## 2026-11-25 (scheduled improvement run): entry replay for E1-E4, S1 and R1

* Evolution plan Phase 1 (ground truth) feeding Phase 2. The exit replay existed but nothing compared ENTRY rules, so E1 (spread), E2 (IV percentile), E3 (days to expiry), E4 (earnings within 7 days), S1 (rank 1 vs lower ranks) and R1 (regime guard) had no outcome table. New `entry_replay.py` and `GET /api/shadow/entries`: every follow gets the frozen 40/30 exit replayed on its bid path (ask in, bid out, plus stressed), groups are fixed definitions, reduced to one observation per underlying per day, and compared on the later 30% of dates with a 95% bootstrap interval of the difference and the difference without the treatment group's top three. Unknown features and unresolved paths are counted and left out. Measurement only: no entry, sizing, exit, risk, auth or schema change.
* Decisions made (before any result): E2 low = IV percentile 30 or below; E1 compares 5% or less with 5-10%; E3 compares 45-90 with the rest of 30-120; R1 treatment is "guard would allow"; S1 uses rank 1 vs 2+ of strategy lists (lane picks excluded). Groups are unpaired, so contract mix can differ; each definition counts as one hypothesis tried. No hypothesis was registered or resolved.
* Verified: merged `origin/main` (14 commits, no conflicts); `python -m pytest -q` 755 pass (6 new in `tests/test_entry_replay.py`, synthetic paths). Not verified: any real data (private repo `options-platform-data` is not attached to this session, so the Phase 1 gate and real results are unknown), the Mac.

## 2026-11-25 (plan: D1 and X4)

* Owner asked for two things in `docs/EVOLUTION_PLAN.md`: D1 (one decider reading all analyst notes and the exit plan, against today's committee vote) and X4 (a buffer on the "Lost VWAP" exit of the short-term option lanes). Both are written as hypotheses with their comparison, not registered in `research.py`, and not built; the plan says no hypothesis is registered until the gate holds and the owner confirms it.
* Finding (read from code, not measured): "Lost VWAP" (`vwap_lost`) is the exit of the short-term option lanes in `optionlanes.py::_short_exit`: close a call when a 5-minute bar closes below the session VWAP, a put when it closes above. The entry is the EMA9 crossing VWAP, so price starts next to VWAP and one wobble ends the trade. VWAP is not an input of the committee agents or the main strategy, only of these lanes. How often it happens on real data was not measured; the real database is not reachable from this session.
* No code change.

## 2026-11-25 (scheduled challenger run): paper balance admits positions carried at cost

* Alerter moved from `3dd2733` to `14f7d15`. Read `market_rebound.py` and `single_decider.py` (addendum in `docs/COMPARISON_ALERTER.md`). Main finding: the alerter holds new puts when its rebound reading is missing or stale; this platform's regime guard allows them (challenge 12, owner decision, not changed).
* Challenge 10 traced for paper equity. `SimBroker.get_account` marks a position with no valid bid at its entry cost, so a loss on it is invisible and the balance looks exact. New `Account.carried_at_cost` (default 0, so the IBKR adapter and all constructors are unchanged), returned by `/api/portfolio`, and the Desk "Paper balance" reads "(estimate)" with the reason. Display only: no risk, order, sizing, auth, broker-interface or schema change; the equity curve is unchanged.
* Verified: `python -m pytest -q` 758 pass (3 new: two in `tests/test_sim_broker.py`, one in `tests/test_dashboard.py`); `node --check` on `app.js`. Not verified: the label in a browser (the test pins the string only), the Orders page, real data, the Mac. Wednesday, so no weekend scan.
* Deploy: the platform is not auto-deployed; the owner's Mac copy is a git clone they update themselves.

## 2026-11-25 (snapshot "ahead of the clock" rejections)

* Owner report: SPY and QQQ snapshots rejected as "N seconds ahead of the clock", still after restarting and turning on automatic date and time.
* Cause (read from code): `TradingEngine._vet` compared each snapshot's `as_of` with `_cycle_now`, the time the cycle STARTED. The Yahoo provider stamps `as_of` when its download finishes, so on a cycle that fetches many names or expiries the later symbols were stamped several seconds after the cycle began and read as future-dated by more than the 5 s limit. The computer's clock was probably fine.
* Fix: `_vet` now compares with `max(cycle start, clock now)`. `MAX_FUTURE_SKEW_S` stays 5, so a snapshot that really is ahead of the real clock is still rejected; the stale check uses the same fresher reading, so it is slightly stricter, not looser. The `clock_ahead_s` diagnostic uses it too, so the dashboard's "your clock is behind" warning stops firing for this. No risk policy, limit, order or auth change; `require_verified_quote_time` untouched.
* Verified: one new test (30 s fetch passes; a snapshot 15 s ahead of the real clock is still rejected), which fails without the fix; `python -m pytest -q` 759 pass. Not verified: on the owner's Mac with live Yahoo data.

## 2026-11-26 (scheduled improvement run): E6 entry-replay group

* Evolution plan Phase 1 feeding Phase 2. Helps hypothesis E6 (calls after earnings vs before): `entry_replay.e6` gives it an outcome table in `/api/shadow/entries` (treatment = calls with 1-3 days since a report, control = calls 0-7 days before one; unknown features left out). Measurement only; no entry, sizing, exit, risk, auth or schema change. Counts as one more hypothesis tried. The 10% run-up/fall split is not run: the pre-report return is not recorded (decision: do not substitute the trailing return, which includes the report move).
* Merged `origin/main` (7 commits, no conflicts). Private data repo `options-platform-data` is not attached to this session (access denied), so the gate and real results are unknown. No hypothesis registered or resolved.
* Verified: `python -m pytest -q` 760 pass (1 new). Not verified: any real data, the Mac.

## 2026-11-26 (scheduled challenger run): Desk regime line

* Alerter moved from `14f7d15` to `97d6dcb` (22 commits). Read `quote_evidence.py` and `strategy_comparison.py` (addendum in `docs/COMPARISON_ALERTER.md`). The alerter signs short-lived quote evidence for every local paper fill; the platform only trusts a provider boolean. Nothing copied (needs a verified source and an owner decision).
* UX challenge UX-9: the Desk never said whether new puts or calls were being held back. New `regime.describe` and `GET /api/regime` (authenticated), and a one-line Desk reading under the verdict band built with `textContent`. Three states: known (label, rule text), unknown and off (both shown as warnings, never an all-clear, since an unknown reading blocks nothing). Always says the thresholds are engineering choices, not an edge, and labels fictional demo data. Display only: no change to what the guard blocks, no risk, order, sizing, auth, broker or schema change; `Regime.to_dict` and journal payloads unchanged. UX-11 logged.
* Decision made: the endpoint calls the cached `RegimeSource.read()` (5-minute TTL), so a dashboard refresh does not add a data request per refresh.
* Verified: `python -m pytest -q` 764 pass (4 new in `tests/test_regime.py`, one of them under node); `node --check app.js`. Not verified: the line in a browser (light theme, phone width), real data, the Mac. Thursday, so no weekend scan.
* Deploy: the platform is not auto-deployed; the owner's Mac copy is a git clone they update themselves, so arrival there is unconfirmed.

## 2026-11-26 (owner: shared read-only IBKR data)

* Built an opt-in localhost data consumer, with receipt provenance, no delayed fallback, health status and independent vetoes on unverified IBKR fills in the main risk engine and experimental option lanes. Reuses Alerter's shared service; does not implement or modify the TWS broker adapter.
* Audited main/stable and open PRs #39/#49; no conflicting implementation was reused or merged. Installed Mac build is 2ade38de9c49, PAPER mode, port 8800, runner healthy. Owner's direct read-only integration authorization supersedes the older broker-data block, while no-merge and no-live-order policies remain in force.
* Read-only Mac counts: 1,245 market snapshots, 1,361,621 market quote rows, 35 shadow follows, zero shadow points. Phase 1 gate and any exit/entry improvement remain unestablished. No hypothesis registered, evaluated or promoted.
* Validation: full pytest suite and Node syntax check; synthetic fixtures exercise delayed/frozen/stale/missing exclusions, provenance round-trip, missing-service behavior, no executable marks, independent risk vetoes and the experimental selector. Local TWS probes returned equity/history/chain and option BBO/OI/IV/Greeks via the shared implementation. This Claude provider has not been deployed; submit only a feature-branch PR for human review.

## 2026-11-26 (Claude, owner request "use IBKR data going forward"): daily-bar budget for the IBKR consumer

* Stacked on #68. `IBKRDataProvider.daily_bars` caches each name's bars (6 h, never past the New York day), starts at most 15 new fetches per 10 minutes so the Alerter keeps most of the shared service's 55, skips a failing name instead of failing the batch, and leaves `^VIX` out unasked (the service serves stocks only). Callers already treat a missing name as no data, no entry.
* Verified: `python -m pytest -q` passes (3 new tests in `tests/test_ibkr_data.py`). Not verified: against the live service.

## 2026-11-26 (Claude, owner request): IBKR paper orders

* Owner: "change the rules so I can make trade orders through IBKR just on the paper account"; chose automatic with limits, mirroring the main account. CLAUDE.md hard rule 1 and the human-decision list amended with those words and the paper-only conditions.
* `broker/ibkr.py`: ib_async on its own loop thread; refuses non-local hosts, non-paper ports (now 7497/4002 only; 7947 removed), non-DU accounts, and any session managing a non-DU account; DAY limit orders only, at most 10 contracts / $5,000 premium; orderRef idempotency searched in working and completed orders; lookups that cannot run raise rather than answer "no such order". `broker/mirror.py`: `MirroredSimBroker`, simulator stays the record, one background worker copies accepted orders and cancels, all outcomes audited.
* Verified: `python -m pytest -q` 810 pass (28 in `tests/test_ibkr_conformance.py`, 18 in `tests/test_ibkr_mirror.py`; the shared conformance suite runs against both). Not verified: a real TWS paper session, IBKR's price-tick rules for non-penny options (an off-tick limit is rejected by IBKR and audited), the startup wiring in `__main__` (not covered by a test).

## 2026-11-26 (Claude, owner request): register SW1 and ST1

* The owner asked for the swing and short-term share lanes to be registered as experiments with pass criteria and delegated the criteria ("determine these on your own"). This is that owner decision; it is not a change to any risk default, sizing cap or exit threshold.
* New `src/optplat/lane_hypotheses.py` (read-only evaluator, CLI `python -m optplat.lane_hypotheses --db <path>`) and rows SW1/ST1 in `docs/EVOLUTION_PLAN.md`. Only trades opened from 2026-11-27 count; fixed first-N sample (60 / 100 independent observations), one final verdict; extra stressed cost; SW1 against SPY over the same dates; the plan's bar, Bonferroni-corrected for the pair.
* Verified: `python -m pytest -q` passes (13 new tests in `tests/test_lane_hypotheses.py`, synthetic fixtures only). Not verified: a run against the Mac's database (not reachable from here), or SPY bars from Yahoo/IBKR. No lane rule, ledger, risk, order, auth or schema change.

## 2026-11-27 (Claude, owner request): agents in a conversation with the owner merge their own PRs

* Owner: "Always merge for me." CLAUDE.md rule 6 amended: merge via the GitHub API after CI and a local test run on the merged result; scheduled unattended runs still only open PRs. Merged #68, #73 (retargeted to main), #74 and #72 on the owner's instruction, resolving only append-only log conflicts.

## 2026-11-27 (Claude, owner request "use IBKR data going forward"): verified IBKR quotes for main-account orders

* Gap found while merging #68 and #74: with `OPTPLAT_DATA=ibkr` the risk policy refuses every unverified IBKR quote and IBKR never timestamps option bid/ask, so the main account could never fill and the IBKR paper mirror would never be used.
* `IBKRDataProvider.execution_quote` calls the shared service's `/v1/execution-quote` (live bid/ask matched with IBKR's timestamped BID_ASK within 5 s). Any doubt (status, type, contract identity, age, prices) returns None. The engine calls it only right before an entry or exit order, at most 3 times per cycle, and seeds the simulator with the verified quote. `decision_quotes_for` gives held contracts live **unverified** quotes so exits can trigger; the risk policy still refuses an order on them. The verified-time rule is not loosened; lanes are unchanged (`quotes_for` still returns nothing).
* Verified: `python -m pytest -q` passes (21 new tests in `tests/test_ibkr_verified_fills.py`). Not verified: the live service during a session (US markets closed today).


## 2026-11-27 (Claude): updater installs ib_async when IBKR paper is switched on

* `deploy/update.sh` reinstalled with `pip install -e .`, so the Mac's managed install would never have the optional `ib_async`, and the mirror would only log errors. It now reads (never sources) `config.env`: with `OPTPLAT_IBKR_MIRROR=1` or `OPTPLAT_BROKER=ibkr_paper` it installs `.[ibkr]`, including on runs with no new release, and restarts once. Verified: `tests/test_deploy.py` exercises the detection on six config lines; `bash -n`. Not verified: on the Mac.

## 2026-11-27 (scheduled improvement run): regime reading was never recorded on scanner follows

* Helps hypothesis R1 (regime guard). Plan Phase 1 item 1 (shadow book). `Scanner` held `self.regime` but did not pass it to `shadow.observe`, so follows made by the scan (the bulk of the shadow book) carried no `regime_*` fields; only lane picks did. R1 could therefore never compare blocked and unblocked entries. Fixed with one argument. Follows made before this change have no regime reading and stay unknown (not back-filled).
* Merged `origin/main` (21 commits, no conflicts) into `agent/integration` first.
* Data repo `options-platform-data` is not attached (access denied, no `add_repo` here), so the Phase 1 gate and any real result are unknown. No hypothesis registered or resolved. No risk, sizing, order, auth or schema change.
* Verified: `python -m pytest -q` 864 pass; the new scanner test fails without the fix. Not verified: on real data or the Mac. Merged to main: see PR note below if added.

## 2026-11-27 (Claude): a bad IBKR mirror setting no longer stops the platform

* The owner's Mac stopped starting after IBKR settings were added; the likely cause is `IBKRPaperBroker()` refusing the account/port at startup, which crashed `__main__`. Now a `ValueError` from those paper-only checks turns the mirror off (plain simulator), prints why, and `/api/health` shows `broker.ibkr_mirror.state = disabled` with the reason. No check was loosened: IBKR still gets nothing unless the settings are valid. Verified: pytest. Not verified: the Mac's actual log (not readable from here). Merged on the owner's standing instruction.

## 2026-11-27 (Claude, owner request): IBKR paper account read from TWS

* Owner asked not to have to type the paper account id. `IBKR_PAPER_ACCOUNT` is now optional: unset, the adapter uses the session's account only when TWS manages exactly one account and it is `DU`; several accounts, any non-`DU` account or none means no orders and a disconnect. A set value must still be `DU` + digits. CLAUDE.md rule 1 updated with the owner's decision. The test case "empty account is refused" was replaced by this decision with stricter cases (placeholder, spaces) and new refusal tests. Verified: pytest. Merged on the owner's standing instruction.

## 2026-11-27 (owner request): greeks of open option trades on the Desk

* Owner asked whether the platform considers greeks. Finding (read from code): only gamma (GEX, Context page) and IV percentile (entry replay E2) were used; no delta, theta or vega anywhere, and no rule uses any greek. Owner said yes to a display-only view.
* New `exposure.py`, `GET /api/exposure` (authenticated) and a Desk line: net delta (share-equivalents), time decay (USD/day) and vega (USD per vol point) summed over open option lane trades, the challenge account included. Black-Scholes, rate 0, no dividends. Spot and IV are the values recorded at trade entry (the lanes store no current ones), so the line says "approximate"; only days to expiry is current. Trades with a missing or implausible IV, or past expiry, are left out and counted, and the line says "Partial" rather than showing a partial sum as the whole.
* Decisions made: display only, so no sizing, risk, order, exit or schema change; IBKR model greeks not used (adapter is the owner's; they would replace the entry-time estimate once a live greeks feed exists).
* Verified: `python -m pytest -q` 876 pass (5 new in `tests/test_exposure.py`, including the Desk text under node); `node --check app.js`. Not verified: the line in a browser, real data, the Mac.
* Merged by the agent into `main` (PR #82) under the owner's 2026-11-27 "always merge for me" rule: CI green on the latest commit, branch already on current `main` with 876 tests passing, own diff read (display only; no order, risk, auth or schema change).

## 2026-11-27 (owner conversation): decision-first Desk
* Owner asked for the dashboard to support decisions page by page (reading guide written as a Claude Doc; mockup approved: "Lets try it"). This is part 1 of 3: the Desk.
* Changed: Desk hero leads with the evidence count and the three-level bar; P&L shown under it with "not a signal yet" until 10 closed. Band vitals are Safety and "Can I decide yet?". "Needs you" lines get a button only for safe fixes (start the loop, enforce market hours). The status-notes fold uses the same count as the band. Activity: "ranked #N of M eligible candidates (score, ranking only)", and a taken trade the committee would have rejected is highlighted with the committee's reasons. Engine journals `rank`, `of` and the committee view on the entry line (display only; no decision changes). GEX, unusual turnover and top candidates moved to the Market page. Nav grouped Daily / Research / Market; the nav-order test was updated to the new order and now also checks the group labels.
* Finding: the baseline score has no pass mark; the loop takes the best-ranked candidate that fits the size cap, so taken trades are often not #1 (demo: #18 of 23). The feed now says so.
* Verified: `python -m pytest -q` 881 pass (5 new); screenshots of the Desk on the fictional demo market. Not verified: real data, the Mac, phone layout of the new buttons.
## 2026-11-27 (Claude, owner decision): IBKR first, Yahoo only when IBKR has no data

* Owner first asked for Cboe as a free second source to double-check quotes within a tolerance. Cboe's delayed-quotes JSON returned a Cloudflare "you have been blocked" page (HTTP 403) from the owner's own computer while cboe.com itself loaded, so it is closed to programs; getting past it would mean evading bot protection, so it was dropped. The owner then decided: IBKR preferred; Yahoo only when there is really no IBKR market data; the goal is IBKR trading once models are confirmed.
* `IBKRWithYahooFallback` (`fallback_data.py`), used when `OPTPLAT_DATA=ibkr` unless `OPTPLAT_DATA_FALLBACK=none`: chains, daily bars (per missing symbol, e.g. `^VIX`) and intraday bars from Yahoo only when IBKR fails or returns nothing; fallback chains are labelled `yahoo-fallback` and unverified; counts and the last fallback appear in `/api/health` under `market_data.yahoo_fallback`. `quotes_for`, `decision_quotes_for` and `execution_quote` are IBKR's alone and `execution_veto` stays on. Tightened `optionlanes.pick_contract` to refuse `yahoo-fallback` chains (lane marks are paused under the veto, so an entry there would have no exit).
* Verified: `python -m pytest -q` (10 new tests in `tests/test_fallback_data.py`, including an engine cycle where IBKR is down: no fill without IBKR's verified quote). Not verified: on the Mac with the real service and yfinance (the Mac install had `[yahoo]`; the updater installs `.[ibkr]` without removing it).
## 2026-11-27 (Claude, owner request): five outside repositories reviewed; mirror fill report

* Owner asked to check Vibe-Trading, OpenBB (openbq-org link), investorskills, TauricResearch and BijectiveLabs for use in the agents. Findings in `docs/EXTERNAL_REPOS_2026-11-27.md`: none installed; the openbq-org OpenBB is not the official repository; TradingAgents v1.0 is now a research terminal needing an API key. Ideas queued in BACKLOG Ideas; those touching order types, sizing or data sources are marked for the owner.
* Built the one idea that needed no decision (Vibe-Trading's reconcile tool, status-doc next step 2): `mirror_report.py` pairs each simulated order with IBKR paper's last outcome; `MirroredSimBroker.poll_working` reads back still-working IBKR orders when the worker is idle for 60 s (read-only `get_order_status`; stops after a terminal status or 30 failed reads). No order, risk or auth change.
* Verified: `python -m pytest -q` (5 new tests in `tests/test_mirror_report.py`; existing mirror tests unchanged). Not verified: against a real TWS paper session (none today before the half-day session); IBKR's completed-orders lookup per key may be slow with many working orders.
* Merges (2026-11-27, owner rule 6): #83 (IBKR first, Yahoo fallback) merged by the agent after CI passed. #81 (mirror fill report): the first merge attempt was refused by the session's permission check; main was then merged into the branch (two log/backlog append conflicts, both sides kept), tests re-run on the result, and the agent merged it.

## 2026-11-27 (Claude): earnings dates restored on IBKR data

* Found while comparing the owner's five repositories with the platform: `__main__` gave the event calendar an earnings source only when `OPTPLAT_DATA=yahoo`. On the owner's `OPTPLAT_DATA=ibkr`, every single-stock earnings check was unknown, and unknown blocks swing-lane and earnings-gated option-lane entries, so since the switch those lanes could open ETFs only; shadow-book earnings features (E4, E6) were unknown too. IBKR's shared service has no earnings dates, so under the owner's rule (Yahoo only where IBKR has no data) they now come from Yahoo; `OPTPLAT_DATA_FALLBACK=none` turns that off. A Yahoo failure is still unknown and still blocks.
* Verified: `python -m pytest -q`. Not verified: on the Mac. Merged by the agent under rule 6 if CI passed (see PR).

## 2026-11-27 (Claude, owner request "really analyze the repos"): day-level robustness beside registered rules

* Gap found against BijectiveLabs' falsification chain: every registered interval here (`lane_hypotheses`, `entry_replay`, `exit_replay`) resamples single observations as if independent. One-per-underlying-day removes same-name strikes but not different names on the same day, which move together with the market, so the intervals are too narrow and a lucky week can pass. TRA resamples by timestamp and also kills edges that live in one subperiod.
* `robustness.check` adds `ci_day_clustered` (whole days resampled, seeded) and `subperiod_means` (three consecutive blocks of days) to each result, and a `warning` when the registered rule passes but either disagrees. Verdicts are unchanged: changing a pass rule after registration would undo pre-registration. If the owner wants the day-level interval to be the bar for future hypotheses, that is a registration decision for new ones.
* Verified: `python -m pytest -q` (5 new tests in `tests/test_robustness.py`, plus assertions in the entry and exit replay tests; one test shows a sample that passes the observation-level interval and fails the day-level one). Not verified: on real data (none resolved yet). Not shown on the dashboard yet.

## 2026-11-27 (owner conversation): Lanes decision readiness
* Part 2 of 3 of the approved decision-first dashboard. The Lanes board shows, per lane, the six checks the owner's reading guide requires before any rule, risk or promotion decision, each read from stored data: data source (fictional and delayed Yahoo fail, IBKR passes), 30+ closed trades on 30+ distinct entry days, average result per closed trade against the frozen baseline (options lanes; share lanes defer to SW1/ST1, which the weekly evaluator judges), a pre-registered hypothesis (from `lane_hypotheses.REGISTERED`, now on `/api/alltrades` sources), older and newer halves (by close time, 20+ each) with the same sign, and IBKR fills (waiting until part 3). "Ready" needs every applicable check to pass, and adds a Needs-you line on the Desk.
* Verified: `python -m pytest -q` passes (1 new API test, 2 new node tests); screenshot of the Lanes page on demo data. Not verified: real data, the Mac.

## 2026-11-27 (owner conversation): System controls and IBKR fills
* Part 3 of 3 of the approved decision-first dashboard. Kill switch button reads "Stop all new entries" or "Allow new entries again" from the current state; Start/Stop loop are enabled only when they apply. Settings are grouped by consequence, an unsaved-changes marker shows until Save, and the refresh no longer overwrites unsaved checkbox edits (it used to, every refresh). New read-only `GET /api/mirror` serves the mirror report (newest 200 orders); Orders gains "IBKR fill" and "IBKR vs sim" columns and a summary line. Lanes readiness check 6 uses it: waiting under 30 paired fills (the report's own minimum), then pass only if IBKR fills are no worse than the simulator at the median (engineering bar, stated in code). The "Broker connection: Read-only" guardrail was out of date since IBKR paper orders were allowed; it now reads the health check.
* Verified: `python -m pytest -q` 909 pass (API test for `/api/mirror` incl. token and read-only; node tests for the columns, the fill check and the guardrail); System page screenshot on demo data. Not verified: a real IBKR paper mirror run, the Mac.

## 2026-11-27 (owner conversation): server watchdog
* Owner could not open the dashboard. Their Terminal output: `Could not find service "com.optionsplatform.server"` and the server log ending in a clean shutdown, so the LaunchAgent was unloaded and nothing reloaded it (KeepAlive only restarts a loaded job). Most likely cause: `install_mac.sh` unloads the server before migrating the database and stops on any later error (`set -e`).
* Added `deploy/watchdog.sh` (LaunchAgent every 5 minutes: reload if unloaded, restart if `/api/health` is silent for about 30 s; respects a `server-paused` file and a running update), a trap in `install_mac.sh` that reloads the server if the install stops after unloading it, an updater fallback to `bootstrap` when `kickstart` fails, and `start-platform.command` now uses the background service when it is installed instead of a second window-bound copy.
* Verified: 6 new tests run the watchdog under bash with fake `launchctl` and `curl`. Not verified on macOS: the owner must run `install_mac.sh` once to add the watchdog agent.

## 2026-11-27 (owner conversation): top bar navigation
* Owner found the nav "off" and asked for the agent's pick of two mockups. Built option B: one sticky top bar (brand with the no-live-orders line, four daily tabs with live status, Research and Market menus, the status pills). Menus close on a choice, an outside click or Escape, and only one is open at a time; a menu holding the current page is marked. Phone: the four tabs become a bottom bar.
* Correction to an earlier claim in the mockup: "No live orders exist in this app" is still true (IBKR paper orders are not live orders), and `test_dashboard` requires it, so it stays.
* Verified: `python -m pytest -q` 916 pass (nav test updated to the new structure, still checks all twelve pages; new node test for tab status); screenshots on demo data at 1440 px and 390 px. Not verified: the Mac.

## 2026-11-27 (owner conversation): side rail v3, per-lane charts, UX pass
* Owner: lots of empty space after the top bar, clicking a lane card landed at the bottom of Trades, the top bar "feels weird", and asked for a chart per lane instead of only the options account's. Back to a side rail (232 px) that carries status: Desk needs-you count, Trades open count, Lanes ready count, System "loop stopped / stalled / kill switch on"; Research and Market fold away and remember whether the owner left them open (a group holding the current page opens itself; on phones they are pop-up sheets from a 6-slot bottom bar). Content max width 1680 px. A page change scrolls to the top. Lane tabs on Trades wrap instead of hiding off the edge.
* Per-lane charts: `lanePath` (cumulative realized result of closed trades in closing order) drives a sparkline on every Desk lane card and a "Results over time, per lane" grid on the Lanes page (one chart per lane, own scale, labelled now/high/low and dates, hover a point for the trade, dashed under 10 closed). The Desk chart is now captioned as the options account balance (it is the only account on the paper broker; it was never the frozen-baseline lane).
* UX pass at 1728 px, 1280 px and 390 px on demo data, every page: fixed "-0%" drawdown, "1 exits placed", lane-card names wrapping to three lines, phone Needs-you text squeezed into one word per line, lane detail list column.
* Verified: `python -m pytest -q` passes (nav test updated; new node test for `lanePath`); screenshots. Not verified: the Mac.

## 2026-11-27 (owner conversation): $1,000 paper account
* Owner plans to start live trading with about $1,000. The agent argued against going live yet (3 of 30 closed trades on the main account, results at a $100,000 scale that does not translate, $2,000 margin minimum under the new FINRA intraday margin rules) and proposed sizing the paper account at $1,000 first; the owner said yes. No live order path was added (hard rule 1 unchanged).
* Added `account.py` and startup wiring: a new `OPTPLAT_PAPER_START_CASH` starts a new paper account epoch (state `account_epoch`, audit `account_epoch_started` with the number of old open positions left behind). `Store.list_orders` / `list_equity` count only rows since the epoch unless `all_history=True` (the mirror report reads all history). The simulator restores from orders since the epoch. Owner-set `OPTPLAT_MAX_POSITION_PCT` (0.1-50) and `OPTPLAT_MAX_TOTAL_PREMIUM_PCT` (1-100) build the RiskPolicy (version `risk-v1-owner`); unset means today's defaults. Desk chart caption says the account's size and start.
* Raising the two percentages loosens a risk limit; that is the owner's decision (given in conversation) and is only active through the owner's config.env, never by default.
* Finding (demo): at $1,000 / 35% the baseline strategy cannot afford any contract it picks (SPY $1,700-2,800 each). Expect the same on real data; a $1,000 account needs cheaper contracts, which is a strategy question for the Lab.
* Verified: `python -m pytest -q` passes (6 new tests in `tests/test_account.py`); end-to-end on demo: $100k run, restart at $1,000 starts a clean account (3 old open positions reported, cash $1,000), entries report NOTHING_AFFORDABLE_WITHIN_SIZE_CAP. Not verified: the Mac.

## 2026-11-27 (Claude, scheduled challenger): regime hold count on the Desk

* Alerter reviewed up to `4e207c1` (17 commits: TWS paper execution, signed valuation marks, morning brief, charts, CAD normalisation). Read `position_values.py`, `valuation_evidence.py`, `morning_brief.py`; notes in `docs/COMPARISON_ALERTER.md`.
* Challenge UX-11 (in part): a lane with no new puts looked idle. `regime.held_back` counts `SKIPPED_REGIME` journal lines (puts and calls) over 24 h for the page's data kind; `/api/regime` returns it and the Desk regime line says "at least N", because the journal writes a candidate once an hour and caps lines per name. Display only: no entry, size, risk or auth change. UX-12 logged (nothing equivalent on the Trades page).
* Verified: `python -m pytest -q` (2 new tests: counting by age, data kind and disposition; endpoint plus node check of the sentence). Not verified: in a browser; real data (cloud, Friday, so no weekend scan); alerter tests not run. The Mac copy at ~/options-platform is a git clone the owner updates; this merge does not reach it.

## 2026-11-27 (Claude, owner request): pipeline test order; wider spread/expiry for the main account (test)

* Owner: "I just want to make sure data flows properly and you can enter and exit fluidly"; approved loosening the main account's expiry window and spread limit to test today. `__main__` now builds the main strategy with 21-200 days and 25% spread, and the risk policy's spread limit at 25% (class defaults unchanged: 30-120 days, 10%/15%). Revert by removing `MAIN_*` in `__main__`.
* `TradingEngine.pipeline_test_order` + `POST /api/paper/pipeline-test`: owner-triggered, ONE contract, verified IBKR quote required, normal risk policy and kill switch, usual limit offsets; feeds the IBKR mirror like any main-account order. Verified: pytest (948). Merged on the owner's standing instruction.

## 2026-11-27 (Claude): IBKR mirror connect timeout, retries, probe

* First live mirrored order (owner's pipeline test, 1 SPY call) failed with `TimeoutError`: ib_async's startup sync (positions, orders, completed orders, account updates, then executions; each up to the connect timeout) outlasted the adapter's 20 s call limit, so the adapter gave up as the connection finished. Connect now gets 15 s per startup request and 75 s overall (> 3x). The mirror retries an unknown outcome twice (10 s, 30 s) by the same orderRef (idempotent), records each attempt with the stage it reached, and never retries a rejection. `POST /api/mirror/probe` connects now and reports `failed_at` and a detail with account ids masked; it places nothing. Verified: pytest 952. Not verified: live TWS (next step). Merged on the owner's standing instruction.

## 2026-11-27 (Claude): own IBKR client id; never touch the Alerter's orders

* The probe still stopped at connect: the Options Alerter's TWS paper worker uses client id 95, the platform's default, so TWS refused the second connection. Default is now 71; the Alerter's ids (91, 94, 95, 96, 98) are refused. The paper account is shared, so platform orders carry `orderRef` `optplat:<key>`, only those count as ours, and a sell may not exceed what platform orders bought net of its sells (and what the account holds). Verified: pytest 962. Merged on the owner's standing instruction.


## 2026-11-27 (owner conversation): one-command export setup

* The owner asked why scheduled runs never see real data (they run in the cloud; the database is on the Mac) and for a permanent fix. The nightly export already existed but `OPTPLAT_EXPORT_REPO` was never set (every EVOLUTION_LOG row says "data repo not attached"). Agent GitHub access cannot create repositories, so `deploy/setup_export.sh` does it on the Mac in one command: creates the private repo, writes the setting idempotently, refuses a non-private repo, runs one export.
* Verified: 3 new tests in `tests/test_deploy.py` with a fake `gh`. Not verified: on macOS with a real `gh`. Still open: the alerter has no export of its own (UX-3), and the scheduled task needs access to the new repo. The owner must run the script once.

## 2026-11-27 (Claude): paper account ids can have letters after DU

* Live probe on the owner's Mac connected (client 71) and then refused the session: the paper account id has letters after `DU`. `is_paper_account` now accepts `DU` + 5-12 capital letters or digits (the Options Alerter found the same). Still refused: anything not starting with `DU` (live `U...`, `DF...`), lower case, too short, spaces. Verified: pytest. Merged on the owner's standing instruction.

## 2026-11-27 (Claude, owner request): error explainer and scheduled error check

* Owner: an agent that reads the platform's errors and solves them. Live check of the Mac (build dc30bd9): NVDA `EMPTY_CHAIN (started with 0)` came from IBKR chain requests failing (bare `HTTPError` for all six names, so every chain came from Yahoo) and Yahoo also returning 0 NVDA rows. The "fills paused" pill is permanent on IBKR data: option lanes refuse every unverified chain and every mark, so they collect no evidence (backlog: blocked on the owner).
* Built `errorhelp.py` (rules -> cause, fix, who acts, cycles in a row; unknown and code errors go to an agent), stored as `error_help` in each cycle report, shown on the Desk Act card, and `GET /api/errors` for cycle, lane and mirror errors. `ibkr_data.request` raises `ServiceError("HTTP <code> <reason>")` with the service's own fixed reason; the fallback keeps `last_chain_why` per symbol.
* The scheduled error check (a Claude scheduled task) reads `/api/errors` on the Mac and opens PRs only for code bugs; it never changes settings, risk limits or the Alerter.
* Verified: `python -m pytest -q` (11 new tests in `tests/test_errorhelp.py`, node check of the Act card lines). Not verified: the real IBKR service's refusal bodies on the Mac until the server picks up this build.
* Merged by the agent under rule 6 (owner conversation).

## 2026-11-27 (Claude, owner request: "see how you can improve our platform" with the TWI 2.0 write-up): X5 scale-out exit rule

* Most of that write-up (streaming, chat, onboarding, paid-community features) does not touch what the platform chooses to buy or sell, so under the evolution plan it was not taken. One idea does: its trade lifecycle (Entered, Trimmed 1/2, Stop to entry, Exit). That is an exit rule nobody had tested here. Registered as hypothesis X5 with pass criteria written first (`docs/EVOLUTION_PLAN.md`); `exit_replay.py` now replays "trim half at +20/+40, stop to entry on the rest, take-profit 80". Not built: live partial exits (the exit manager sells whole positions; that and any threshold change are the owner's decision).
* Other ideas noted, not built: Eko-style tool-calling assistant, per-user layouts, alert push filters.
* Verified: `python -m pytest -q` 992 pass (4 new X5 tests; `test_grid_matches_the_plan` count raised by 2 for the two new rules, a deliberate addition). Not verified: real data (none recorded for replay here). No result exists, no edge claimed.

## 2026-11-27 (Claude, owner: "partial exit sounds good to keep capital"): live partial exit, OFF by default

* New config `trim_at_pct` (0 = off, the default) and `trim_final_tp_pct` (80): when on, a position of 2+ contracts sells half (rounded down) once the bid is `trim_at_pct` above cost; the rest then exits at entry (`stop_to_entry`, bid at or below cost) or at `trim_final_tp_pct`. The 30% stop before a trim is unchanged; one contract cannot be halved and keeps the normal rules. A trim is a normal SELL_TO_CLOSE order (candidate `trim`) through the same risk gate, verified-quote step, kill switch and IBKR mirror. State survives restarts (derived from filled orders since the last buy).
* The owner approved the idea, not numbers or turning it on; nothing changes until `trim_at_pct` is set. X5 (replay of the same rule) has no real result yet, so no edge is claimed.
* Finding: the per-position premium cap (1% of equity) usually buys ONE contract, which a trim cannot halve, so the feature only acts on positions of 2+ contracts. Raising the cap is the owner's call (a risk-limit change, not made here). Engine tests can now pass a test-only `RiskPolicy` to `build(risk=...)` so the engine buys several contracts; production defaults are unchanged.
* Verified: `python -m pytest -q` 996 pass (4 new). Not verified: real fills, the IBKR mirror with a partial sell. Merged by the agent per the 2026-11-27 owner decision.

## 2026-11-27 (Claude, owner: "the exit agent should take a proper decision on whether to keep holding or exit; a hard limit doesn't make sense"): exit agent for the main account, OFF by default

* Prior art checked first: `main` had no exit agent, only the fixed take-profit/stop (`exits.py`) and the replay tests X1-X5. An advisory early-exit reviewer for the research LANES exists (commit 84006b3, branch `agent/2026-11-13-reliability-and-ports`, not in main); it changes nothing and does not cover the main account. D1 ("one decider") in the plan is unbuilt. The new `exit_agent.py` is separate and does not reuse that reviewer; merging the two is a follow-up.
* Config `exit_agent` (default false). When on, `exit_agent.decide` judges each held option from the underlying's trend (5/20-day averages, 3-day move, stretched RSI) and the exit spread: keep holding past the old +40% target while the trend supports it, trim half of a 2+ contract winner when support weakens or the gain is 40%+, and leave early when the trend turns against the trade. It can only exit EARLIER than the old rules in a loss: the stop loss, expiry window, max-days and the stop-to-entry on the rest of a trim cannot be overridden, and with too little evidence (under 21 closes, no snapshot) it falls back to the old fixed rules. Every call carries its reasons into the journal.
* Not changed: no default, risk limit, sizing cap, auth or broker change. Per-position size is the owner's `OPTPLAT_MAX_POSITION_PCT` in config.env (0.1 to 50, already supported, must not exceed `OPTPLAT_MAX_TOTAL_PREMIUM_PCT`); I did not change a default.
* Verified: `python -m pytest -q` passes (6 new in `tests/test_exit_agent.py`, 1 in `tests/test_engine.py`). Not verified: real fills, or that it beats fixed exits (X6 registered; it cannot be replayed until trend features are stored per path point). No edge claimed. The thresholds (0.30 broken, 0.45 weak, 0.65 hold past target, 15% minimum trim, 40% big gain) are engineering choices, not fitted.

## 2026-11-27 (Claude): count fills of orders from an earlier IBKR session

* Live exit test: the IBKR buy filled (1 SPY Jan-27 760 C at 6.03), then the mirrored sell was refused by our own guard. ib_async reports an earlier session's orders as completed with `orderStatus.filled = 0`; the count is in `order.filledQuantity`. `_filled()` now reads both (ignoring the unset sentinel) for statuses and the platform's net holding, and the refusal message states both numbers. Verified: pytest 1004. Merged on the owner's standing instruction.
## 2026-11-27 (Claude, owner request): measure the platform's share of the IBKR bar budget

* The Mac showed chains falling back to Yahoo with `HTTP 503 Historical pacing budget exhausted`: the Alerter's service allows 30 bar requests per 10 minutes for all consumers (execution quotes may use up to 54). Before cutting anything, measure: `IBKRDataProvider` now records every request it sends (kind: chain, bars_daily, bars_5min, verify, quotes; the calling platform module; refusal reason) and `/api/health` `market_data.platform_usage` shows the last 10 minutes. errorhelp names the budget error (`IBKR_BUDGET`).
* Verified: `python -m pytest -q` (new usage test; errorhelp test). Display only. Merged by the agent under rule 6 (owner conversation).

## 2026-11-27 (Claude): mirror catch-up

* First full round trip through IBKR paper worked (buy 6.09, sell 6.02). One contract was left at IBKR from the earlier buy whose mirrored sell was refused before #108. `POST /api/mirror/catch-up` sells at IBKR what this platform's own orders bought there beyond what the simulator holds; each sell needs a verified quote and is limited to bid - 1%; it never buys, never touches the Alerter's positions, and is refused with the kill switch on. `IBKRPaperBroker.owned_positions()` gives the platform's share. Verified: pytest 1009. Merged on the owner's standing instruction.
## 2026-11-27 (Claude, owner request): cut the platform's share of the IBKR bar budget

* Measured on the Mac with #109 (first 2.5 minutes after a restart): 27 budgeted requests, 19 of them 5-minute bars (option lanes 13, short-term lane 6), all 27 refused with `HTTP 503 Historical pacing budget exhausted`. The short lanes run every 2 minutes over up to 16 names, and the service caches 5-minute bars for only 60 s, so nearly every request was a miss: about 75 per 10 minutes against a service budget of 30 for the Alerter and the platform together.
* `IBKRDataProvider.intraday_bars` now fetches each name at most once per completed bar (15 s after each 5-minute boundary) and keeps new fetches within `INTRADAY_SHARE` = 12 per 10 minutes. The short-term lane's six names may use all of it, other names the first half; a held request raises `BudgetHeld` without reaching the service, and the fallback serves those names from Yahoo with the reason recorded. Owner rule (IBKR first) kept for the core names; extras fall back only when the share is full.
* Verified: `python -m pytest -q` (4 new tests: once per bar, share and priority, core names equal the lane's, fallback reason; errorhelp rule). Not verified: the new totals on the Mac (re-measure after deploy). Merged by the agent under rule 6.

## 2026-11-28 (Claude, owner: "lets try that, see if its better ... change position sizes on my behalf ... a post mortem for each trade"): D1 decider in shadow, conviction sizing, per-trade reviews

* **D1 built and registered** (`decider.py`, row D1 in the plan, pass criteria written first). One decider reads all analysts' notes (support minus opposition over the analysts that spoke, 0.45 gate), sizes 25-100% of the engine's cap by conviction, writes the thesis and the invalidation level. It runs in SHADOW only: the engine journals a `DECIDER` row beside every `COMMITTEE` row; no order or size changes. Safety gates and honoured vetoes still reject. `GET /api/decider/compare` is a descriptive tally; the real test needs 20 days and 60 matured candidates, so no result exists and none is claimed.
* **Sizing, as asked:** the decider sizes across the full range up to the cap on its own. I did NOT raise the risk policy's per-position cap or any other limit: the cap is the owner's `OPTPLAT_MAX_POSITION_PCT` in config.env (CLAUDE.md hard rule 2 and the human-decision list) and I cannot reach the Mac's config from here. If the owner names a number I will record it as an owner decision in CLAUDE.md. The decider's sizing is not live (shadow), so nothing is sized by it yet.
* **Post-mortem for every trade** (`trade_review.py`, wired into `/api/trades` and the trade detail as `review`): open trades get an interim note; closed trades say whether the exit left money on the table (`EXITED_EARLY`, `EXIT_LOOKED_RIGHT`, `EXIT_MIXED`, or `UNKNOWN` when no bid was recorded after the exit), whether a gain was given back, and hypotheses to test (X3, X5, X6). It reads the shadow book's recorded bid path; without one it says unknown. Lane trades keep their existing `postmortem.py` write-ups.
* Verified: `python -m pytest -q` passes (6 decider tests, 5 review tests). Not verified: real trades or real paths, the dashboard rendering of `review` (API only), the shadow comparison.
## 2026-11-28 (owner conversation): Today's plan, Rules in force, plain-words errors
* From the owner's TWI 2.0 video review (mockups on the design canvas, owner: "do what you think is best"). Desk gains a Today's plan card (one-line plan from the engine config and last cycle, session, regime and next-open lines moved inside it, the committee mode, and a chip per watchlist name saying what it got last cycle: bought, blocked and why, too expensive for the size cap, no data, no setup, not reached) and a Rules in force card (account size and start, size per order and in total, exits including the opt-in trim and exit agent, quote rules, kill switch), read from `/api/risk/policy`, engine config and `/api/portfolio`. The account row is amber while the account is still $100,000, since the owner chose $1,000.
* Needs-you and status notes lead with errorhelp's plain cause and fix; the raw error is folded under "Technical detail". The test selecting explained errors now uses `kind == "error"` and also checks the raw text moved to `detail`.
* Root cause of the owner's "'NoneType' object has no attribute 'to_dict'": Yahoo sometimes returns no chain table; `_chain_rows` now returns no rows (reported as an empty chain) instead of crashing.
* Phone bar: fits any number of items in one row; "Next open" is hidden there (linked from the plan card); System's alert shows as a dot.
* Verified: `python -m pytest -q` passes (3 node tests for chips, headline and rules; 1 regression test for the Yahoo chain); screenshots on demo at 1728 px and 390 px. Not verified: the Mac.

## 2026-11-28 (owner conversation): trade timeline, Activity by day
* From the TWI 2.0 video review, items 3 and 4. The options-account trade file opens with "Every update, newest first": picked (rank of eligible candidates), bought (simulated fill), what the IBKR paper mirror did (filled at what price and how far from the simulator, refused, no answer, cancelled), each sale with its reason and profit, and what it holds now. The raw order events moved under "Technical detail". `/api/trades/{id}` now returns `mirror` (IBKR mirror audit events found by the order's idempotency key, via `Store.audit_for_key`) and trades carry `entry_rank`. The Desk Activity feed is split under Today / Yesterday / date headings.
* Verified: `python -m pytest -q` passes (API test that the trade file carries only its own mirror events; node tests for the timeline and day labels); drawer screenshot on demo data. Not verified: the Mac or a real IBKR mirror run.
* Not built: phone notifications (item 6) need the owner to pick a push service, because it sends data off the Mac.
## 2026-11-27: option lanes fill only at IBKR's verified quote for the one contract (PR: agent/2026-11-27-lane-verified-quotes)
- Owner OK (2026-11-27, "Lets not worry about the Options alerter for now"): spend shared IBKR historical budget on per-contract checks.
- On IBKR (`execution_veto`), lanes now choose a contract from the unverified chain, then call `execution_quote` for that one contract and
  buy only at the verified ask, after re-checking bid > 0, `min_ask` and `max_spread_pct`; size is recomputed at the verified ask.
  No verification (refused, failed, unverified, or more than `VERIFY_PER_STEP = 4` checks this pass) means no trade.
- Exits: live unverified IBKR quotes (`decision_quotes_for`) are used to NOTICE an exit (as the main account does); the close happens only at a
  verified bid. If it cannot be verified the position stays open and is retried next pass. Saved marks carry `"verified": false`.
- Challenge: an attempt no longer ends while any of its closes failed (fixed a gap the change exposed); test fails before the fix.
- `pick_contract` still refuses unverified IBKR / fallback chains by default (existing test kept); `verify_later=True` is only used by `_enter`.
- Next-open preview shows such picks with `needs_ibkr_check` instead of blocking them.
- Verified: `python -m pytest -q` (1011 passed), 9 new tests in `tests/test_lane_verified_quotes.py`.
- Not verified: behaviour against the live shared IBKR service, how fast the shared historical budget is used in a busy open.

## 2026-11-28 (check-in): page follows new builds
* Verified on the owner's Mac (built-in browser): after a reload, Today's plan, Rules in force (real values: $100,000 account, 1% per order, spread under 25%), watchlist chips, Activity day headings and the trade timeline all show; a real IBKR paper fill appears in a trade file (IBKR 4.90 vs simulated 4.92).
* Found: the page only reloaded for a new build when the owner refreshed during an update. When the hourly updater installed a build while the page was open, the page kept running old code while its label showed the new build id. Now the page reloads itself when the server's build differs from the one it loaded with; with unsaved settings or an open trade file it says a new version is installed and waits.
* Polish: watchlist chips say "not checked" when entries are paused (the reason is in the headline and footnote); a single candidate reads "the only eligible candidate".
* Verified: `python -m pytest -q` passes (node tests for the reload decision and the wording).

## 2026-11-28 (Claude, owner: "you fix it"): plain config.env lines never reached the server

* The owner's screenshot showed `OPTPLAT_MAX_POSITION_PCT=35`, `OPTPLAT_MAX_TOTAL_PREMIUM_PCT=70` and `OPTPLAT_PAPER_START_CASH=1000` as plain lines, and `/api/portfolio` rejected the token read from the same file. Cause (read from `deploy/server-wrapper.sh`, `__main__.py`, `account.py`): the wrapper sourced config.env without `set -a`, and Python never reads the file, so only `export` lines (IBKR switches) took effect. The server was almost certainly running the code defaults (1% per order, $100,000) with a one-off token. Not confirmed on the Mac.
* Fix: `set -a` around the load. New test runs the real wrapper with a stub python and checks plain and exported lines both arrive; it fails on the old wrapper.
* Effect the owner was told and asked for ("you fix it"): the owner's own sizes (35% per order, 70% total) and the $1,000 account apply after the update; `account.py` starts a new paper account, earlier orders stay in the database, open positions of the old account are not carried over. No code default or risk limit changed; these are the owner's config values.
* Verified: `python -m pytest -q` passes. Not verified: on the Mac (the updater was never run from here); merged by the agent per the 2026-11-27 owner decision.

## 2026-11-28 (owner conversation): lane capital and balance charts
* Owner: "not being able to see the starting capital is kind of weird for some of the lanes", and wanted a chart of how each lane is doing. Only the options account (its paper balance) and the 10x challenge ($10,000 per attempt) have a starting balance. Every other lane spends a fixed amount per trade up to a cap on open trades, so `alltrades.lane_capital` reports the most it can have at risk at once (per-trade size × most open, e.g. swing options aggressive $10,000 × 20 = $200,000) and says which basis it is. `/api/alltrades` sources carry `capital` and `return_pct` (realized ÷ capital).
* Desk lane cards show "Capital $X · +Y% on it" with its basis; the Lanes table's Result column adds "% of $capital"; the per-lane charts now start at the capital (dashed "start" line) and share ONE % scale, so heights compare across lanes of very different sizes.
* Verified: `python -m pytest -q` passes (API test for capital and return on every lane; node test for the capital line); screenshots on demo. Not verified: the Mac.

## 2026-11-28 (Claude, owner request): IBKR data priority for execution decisions

* Owner: optimize how the platform receives data so it makes the best execution decisions; platform only. The Alerter now runs on Yahoo (Codex, owner decision), so the service's 30 bar requests per 10 minutes are mostly the platform's.
* `IBKRDataProvider._call` keeps one platform budget (27 per 10 minutes; 3 left for the paper-order worker's quote checks) for chains, daily and 5-minute bars, with tiers by calling module: trade (engine, broker, anything unlisted) may use all 27; lanes (optionlanes, shortterm, swing, nextsession, regime, lane_hypotheses) 21; research (scanner, lab, swing_replay) 12. A held request raises `BudgetHeld` before reaching the service and the fallback answers it. Exact-contract quotes and execution quotes are not budgeted here. `/api/health` `platform_usage.tiers` shows use by tier. errorhelp: `IBKR_TIER_HELD`.
* Verified: `python -m pytest -q` (tier test; errorhelp rule). Not verified: live totals on Monday's session. Merged by the agent under rule 6.

## 2026-11-28 (scheduled improvement run): shadow points record underlying closes, for X6
* Plan item: Phase 1 shadow book (extend `shadow.py`). Helps hypothesis X6 (exit agent vs fixed 40/30), which the plan said could not be replayed because the bid path lacked the underlying's closes. Each new point now carries `closes` (last 21 daily closes of the snapshot; absent when the snapshot has none, never guessed). Older points have none. The X6 replay itself is NOT built; that is the next step once new paths accrue.
* Data repo `options-platform-data` was not attachable from this session, so no real results were read; nothing about edges is claimed.
* Verified: `python -m pytest -q` passes (2 new tests). Not verified: real data, export size growth (about 21 floats per point). Merged into main through a PR from `agent/integration`; see PR for number.

## 2026-11-28 (daily challenger run): "not taken, and why" on the Trades page
* Alerter unchanged since `4e207c1`, so nothing new to compare. Challenge picked: UX-12 (a lane with no new trades looks idle, not held back).
* Changed: `nottaken.py` counts ENTRY journal lines that were looked at and not taken in 24 h, by reason (SKIPPED_REGIME, SKIPPED_HELD, SKIPPED_COOLDOWN, NOT_CHOSEN, NOT_CHOSEN_SIZE_CAP, NOT_CHOSEN_COMMITTEE; a test pins each name to a string the engine writes). `GET /api/not-taken` (token-checked) and a strip on the Trades page, textContent only. Counts are labelled "at least" because the journal dedupes per hour; demo and real lines are never mixed. Display only: no lane, risk limit, default or order path changed.
* Weekend scan: `docs/MONDAY_PLAN.md` rewritten from TradingView prices, RSI/SMAs and the week-of-11-30 calendar. Yahoo was refused again (proxy 403), so no option chains and no candidates.
* Verified: `python -m pytest -q` (1054 passed; 4 new tests in `tests/test_nottaken.py`). Not verified: the strip in a browser; alerter tests; real data; the Mac (the platform is not auto-deployed, the owner updates `~/options-platform` themselves). Merge result: see PR.

## 2026-11-28 (owner conversation): the $1,000 account lane
* Owner, on the capital plan: "Yeah lets do that" to lane 1, the short-term edge tested at the size the platform would start live with. No other lane spends less than $1,000 a trade, so none answered that.
* New `small_account.py`: `SmallAccountLane`, an `OptionLane` with its own balance (reuses `challenge.account_state`). Same signal, expiry, strike aim, spread and exits as Short-term options, aggressive; no stacking, at most 2 open. Limits on top: 10% of current equity per trade, 25% of equity open, contracts at $1.00 or less (`pick_contract(max_ask=)` plus a fail-closed check in `_review` and on IBKR's verified quote), settled cash only (proceeds of trades closed today, New York date, are not spent until tomorrow), no new entry after a 10% losing day. Never restarted. Its pass condition is written in the module docstring before any result.
* `OptionLane.max_ask` defaults to None, so the other lanes and the frozen baseline (fingerprint unchanged; `Params` untouched) behave as before.
* Wiring: `OptionLanes.small` steps after the challenge; `/api/alltrades` rows and `lane_capital` ($1,000, basis balance); `/api/exposure`; `GET /api/small-account` (token-checked).
* Verified: `python -m pytest -q` (10 new tests in `tests/test_small_account.py`); on demo chains it skipped the dearer at-the-money calls and bought 3 contracts at $0.30. Not verified: real chains, IBKR verification of cheap contracts, the Mac. Not done: a registered hypothesis (owner decision, see Backlog); a dedicated panel (it appears in the existing lists once it trades). Merged by the agent under rule 6 as #122.

## 2026-11-29 (scheduled improvement run): X6 exit-agent replay
* Plan item: Phase 1 replay harness, extended. Helps hypothesis X6 (exit agent vs fixed 40/30). `exit_replay.replay_agent` replays `exit_agent.decide` over each recorded bid path using the closes stored on each point (X6_QUANTITY 2 so a trim is possible; halves blended 50/50; entry at ask, exit at bid, stressed variant). Paths with any usable point lacking closes are unresolved (`no_closes`); the agent's fall-back to fixed rules is never used. `exit_replay.report` now returns `x6` with the paired comparison against the baseline. Pass criteria written into docs/EVOLUTION_PLAN.md before any result.
* Merged `origin/main` (7 commits) into `agent/integration` first; no conflicts.
* Data repo `options-platform-data` was not attached (no add_repo tool in this session), so no real results were read and nothing about edges is claimed. Phase 1 gate status: unknown.
* Verified: `python -m pytest -q` (1069 passed; 5 new X6 tests). Not verified: real data, the Mac. Merge result: see PR.

## 2026-11-29 (daily challenger run): effective positions on the Desk exposure line
* Alerter unchanged since `4e207c1`. Read `entry_quality.py`: it caps SPY/QQQ/IWM at 3 same-side positions and growth/tech at 4, "heuristic concentration protections, not measured correlations". The platform limits per underlying only (challenge 11).
* Changed (display only, no limit): `exposure.effective_positions` counts open option trades as independent bets (same basket and direction = one bet; other names one per underlying and side). `/api/exposure` returns it; the Desk exposure line adds a sentence only when a basket is shared. textContent only. The basket lists are copied from the alerter, so they may drift.
* UX challenge logged: "N open" hid that several trades were one market bet. Weekend scan: `docs/MONDAY_PLAN.md` header refreshed (TradingView prices identical to Saturday's; Yahoo still refused, so no option chains and no candidates).
* Verified: `python -m pytest -q` (1071 passed; 2 new tests plus a node-harness assertion). Not verified: alerter tests, a browser view, real data, the Mac. The platform is not auto-deployed: the owner updates `~/options-platform` themselves; arrival on the Mac is unconfirmed. Merge result: see PR.

## 2026-11-30 (scheduled improvement run): E5 open-interest confirmation replay
* Plan item: Phase 1 replay harness, extended to the last Phase 2 row that had no mechanical test. Helps hypothesis E5 (flagged contracts confirmed by next-day open interest vs unconfirmed). `entry_replay.e5_rows` and an `E5` group in `entry_replay.report`. Flag = entry volume above open interest; confirmation = open interest on the first later-day point above the entry's. The trade starts at that point's ask so the confirmation is never known before entry; exits follow the frozen 40/30 over later points. Follows with no such point are `unknown`, never guessed. Criteria written into docs/EVOLUTION_PLAN.md before any result; E5 counts as one more hypothesis tried.
* Merged `origin/main` (3 commits) into `agent/integration` first; no conflicts.
* Data repo `options-platform-data` was not attachable (access denied for this session), so no real results were read; Phase 1 gate status unknown; nothing about edges is claimed.
* Verified: `python -m pytest -q` (1073 passed; 2 new E5 tests). Not verified: real data, the Mac. Measurement only; no live rule changed. Merge result: see PR.

## 2026-11-30 (daily challenger run): skipped ideas listed by name on the Trades page
* Alerter unchanged since `4e207c1`. Read `agent_paper_policy.py` (see `docs/COMPARISON_ALERTER.md`): it only ever de-risks after an adverse later-holdout and never sizes up to chase a goal.
* Changed (display only): `/api/not-taken` returns `items` (newest 8: time, symbol, contract, rule) and the Trades "not taken" strip lists them as text (UX-13, half). UX challenge UX-14 logged: a veto's list does not say whether it was right.
* Verified: `python -m pytest -q` (all pass; 2 new tests incl. a node-harness check). Not verified: alerter tests, a browser view, real data, the Mac. No risk limit, lane or default changed. Not auto-deployed: the owner updates `~/options-platform` themselves; arrival is unconfirmed. Merge result: see PR.

## 2026-11-30 (owner conversation): debate merged; no-trade alarm
* #128 (committee room + self-switching debate, the 2026-11-28 patch) was merged by the agent working with the owner (rule 6; owner: "let's merge"). CI green, 1082 tests on the merged result.
* No-trade alarm (owner: a whole day without a trade is "really critical"). `quietday.quiet_report` counts completed NYSE sessions in a row with no new entry for the main account (filled BUY_TO_OPEN) and every switched-on lane. One NO_TRADES_ANYWHERE item when nothing traded at all, otherwise one NO_TRADES item per quiet lane. Shown on `/api/errors` (so the scheduled error check sees it) and as ACTION lines on the Desk. Display only.
* `.gitignore`: `*.zip`, `*.patch`, `pattern_research/`, `_to_delete/`, `.DS_Store`, preview HTML, so the local `optplat.db.zip` (checked: never committed) cannot reach this public repo.
* Found: `market_clock.HOLIDAYS` has 2026 only. From 2027-01-01 the clock fails closed and nothing trades. Adding 2027 needs an official NYSE source and the owner (CLAUDE.md).
* Verified: `python -m pytest -q` 1092 passed; `node --check` on app.js. Not verified: the Mac, a browser view.

## 2026-11-30 (owner conversation): fees on every trade
* #129 (no-trade alarm) merged by the agent working with the owner.
* `fees.py`: IBKR Pro Tiered option commission ($0.25 / $0.50 / $0.65 by premium, at least $1.00 an order) plus OCC $0.025, CAT $0.0003 and the highest listed ORF ($0.022) per contract, plus SEC and FINRA TAF on sells (TAF charged despite its Oct-Dec 2026 holiday). Shares: $0.005 a share, $1 minimum, 1% cap, SEC on sells (share figures from IBKR's Fixed schedule, not re-read today).
* Before this: option lanes charged a flat $0.65 each way (no minimum, no third-party fees); the main account and the share lanes charged nothing. Old trades keep the fees stored with them.
* Effect worth knowing: one $0.50 contract (the $1,000 account's size) pays about $2.10 round trip, over 4% of the premium.
* Tests: 13 existing tests now expect fee-inclusive numbers (computed from fees.py, so stricter, not looser); 4 new. 1096 passed. Not verified: the Mac; exchange liquidity fees (not modeled).

## 2026-11-30 (owner conversation): 2027 trading calendar
* #130 (fees) merged by the agent working with the owner.
* `market_clock`: NYSE 2027 holidays and the one 2027 early close (Nov 26), from https://www.nyse.com/trade/hours-calendars, read 2026-11-30, with the owner's OK ("Yes, add 2027"). Without it the clock failed closed from 2027-01-01 and nothing would trade.
* Fail-closed tests moved from 2027 to 2028 (same check, the next unloaded year); new test pins the 2027 dates. 1097 passed.

## 2026-11-30 (scheduled error check, unattended): no-trade alarm counted sessions before a trader existed
* Read from the live platform (`/api/errors`, `/api/quiet`, `/api/optlanes`, `/api/paper/orders`, `/api/portfolio`, read-only): 9 NO_TRADES items. The main account and the $1,000 account read "10+ sessions quiet", but the main account's current epoch began 2026-11-27 19:42 UTC (after that day's 13:00 New York close) and the $1,000 account was added on Saturday Nov 28, so neither has had a session.
* Fix: `quietday` counts, per trader, only sessions that opened after it started (main: `store.account_since`; $1,000 account: `small_account.FIRST_SESSION`, 2026-11-30). An unreadable start counts every session, as before. The platform-wide streak is now sessions with no entry by anything switched on (same result as before when no start is known). Display only; no lane, filter, limit or order path changed.
* Real no-trade causes seen, not code fixes here: main account on Nov 27 was RISK_REJECTED "Quote time is not verified" (Yahoo fallback; the data source, owner's area); the swing option lanes report "IBKR BBO exchange time unverified" (who=decision); `shortterm-options-base` has 0 trades ever while the identical frozen baseline made 13 (cause unconfirmed, logged in the Backlog).
* Verified: `python -m pytest -q` 1111 passed; 4 of the 5 new tests fail on the old code. Not verified: on the Mac; the base-lane cause. PR left for review (unattended run).
* Merged by Claude in a conversation with the owner (owner: "yeah", 2026-11-30), under hard rule 6's merge rule: CI green, `python -m pytest -q` 1111 passed on the branch merged with current main, diff read (display only; no hard-rule change).

## 2026-11-30 (Claude, owner request): the platform's own IBKR market data; Data feed panel

* Found: all market data had fallen back to Yahoo because the Options Alerter's shared IBKR service (port 8791) refused connections. Owner: "lets not depend on chatgpt ever ... you're a separate platform".
* `ibkr_feed.OwnIBKRFeed`: the platform's own read-only ib_async session (client 72, paper-only checks, localhost, paper port), answering the five requests `IBKRDataProvider` makes in the same shapes, so callers, budgets and the Yahoo fallback are unchanged. Snapshots sample expiries nearest 14/35/70/180 days and the 3 strikes nearest spot that each expiry lists; `execution-quote` verifies only when the live bid/ask equals IBKR's newest timestamped BID_ASK tick within 5 s. Historical requests paced at 55 per 10 minutes. `__main__` uses it for `OPTPLAT_DATA=ibkr`; CLAUDE.md records the independence rule.
* Data feed panel (Desk): `GET /api/data-feed` returns the IBKR connection state and, per data kind and symbol, IBKR or Yahoo, items, when, and why it was not IBKR.
* Verified: pytest 1134 (20 feed tests on a fake IB, 3 feed-record tests), `node --check`. Not verified: live TWS (checked after deploy). Merged on the owner's standing instruction.


## 2026-11-30 (Claude): own feed checks a few strikes near spot instead of whole expiries

* Live after deploy: the own feed connected (client 72) and served SPY daily bars (251), but the SPY chain timed out: listing every contract of an SPY expiry is hundreds of contracts. Now each sampled expiry tries the 12 union strikes nearest spot with cached one-contract checks (listed or not) and keeps the first 3 listed in both rights. A failed snapshot names its step (bars, spot, chain, strikes, quotes). Verified: pytest 1136. Merged on the owner's standing instruction.

## 2026-11-30 (Claude, owner conversation): open interest for IBKR chains; own-feed request tiers

* Found live at 10:00 ET: the main account proposed nothing on SPY, QQQ, NVDA and GD because every contract was "volume or open interest not reported by the data provider (treated as failing)". The own IBKR feed sends `open_interest: None` on every row, so no IBKR chain could ever pass an open-interest check (main strategy and option lanes alike).
* `IBKRWithYahooFallback`: an IBKR chain whose rows lack open interest gets the prior session's figure from Yahoo for those exact contracts (`YahooDataProvider.open_interest`), cached per symbol, expiry and New York day. Prices, volume, times and the IBKR source label are unchanged; a contract Yahoo lacks stays unknown and still fails; any Yahoo error leaves the rows as they were. `health()` reports how many rows were filled per symbol. No limit or threshold changed.
* `IBKRDataProvider` takes per-transport request tiers; `OwnIBKRFeed` declares trade 50 / lanes 40 / research 24 per 10 minutes (was 27/21/12, sized for the Alerter's shared 30). The feed still paces IBKR historical requests at 55 per 10 minutes itself. Needed for the owner's larger main-account watchlist without starving the lanes.
* Owner decision 2026-11-30 (in conversation): mirror more lanes to IBKR paper and trade more on the main account. Not done here, see the agent board: mirroring short-term and challenge lanes conflicts with the risk policy every IBKR order must pass (min 7 DTE, 1% position, 15% spread), which an agent may not loosen.
* Verified: `python -m pytest -q` 1144 passed (8 new). Not verified: live Yahoo open interest on the Mac (checked after deploy).


## 2026-12-01 (Claude, owner conversation): movement floor for the options account; decider label

* Owner, after the options account bought a TLT Feb-2027 81 call: the account should trade names that actually move. TLT was picked because every volatile name on the watchlist was "too expensive for the size cap" ($348 on $1,000) and nothing checked how much a name moves.
* `strategy.MovementFloor` wraps the main liquid-trend rule (`__main__.MAIN_MIN_YEARLY_MOVE_PCT = 30`): a name whose last 20 daily returns annualize below 30% (about 1.9% a typical day) gets no proposal, and the Desk chip says "Moves too little ...". Unknown means no trade. A wrapper so `LiquidTrendStrategy`, the frozen baseline fingerprint and the shadow book's extra rule are unchanged. Journal lines say `liquid-trend:0.1.0+move30`. Not a risk limit and not an edge; a preference about what to trade. Checked on TradingView closes 2026-11-30: TLT 11.8% (out), SPY 32%, GLD 33%, QQQ 48%, BABA 55%, NVDA 128% (in).
* Desk Activity: kind DECIDER (D1, shadow) read "Committee would reject" and counted as blocked. On TLT the committee voted enter (0.89) while D1 said reject (0.25), so a trade looked like it went through against the committee. Now "Test decider would reject (shadow test, no effect on orders)", grouped as an opinion.
* Expect fewer entries: most names that pass the floor cost more than the size cap. Debit spreads are the planned fix (backlog).
* Same PR, second commit (owner: "it should have automatically picked this up"): `strategy.TrendStrengthGate` refuses a trend trade where the last 20 days were a range. Strength = net move / path walked x sqrt(20) (BijectiveLabs TRA's regime measure; a random walk sits near 1). A call needs at least +1.0, a put -1.0 (`MAIN_MIN_TREND_STRENGTH`). TLT scored -0.38 (a range, and down) when the 20/50-day order called it an uptrend. On 2026-11-30 only NVDA (-1.42, puts) cleared it among the names checked: the account will mostly wait in this choppy market, which is the intent.
* Verified: `python -m pytest -q` 1149 passed (6 new). Not verified: the Desk after deploy. PR #138 left open for the owner to merge: the session's merge call was refused by its permission check.
## 2026-11-30 (owner conversation: "Errors are still there"): no-trade alarm ignored today's trades
* Live at 17:28 UTC (build 2c0712e): 7 NO_TRADES items, though six of those lanes had opened trades that morning (`/api/quiet` showed last_entry_day 2026-11-30 next to "10+"). `quiet_streak` only matched entries to completed sessions, and today's session is still open.
* Fix: an entry on or after a session ends the streak there, so a trade today clears the alarm at once. Lanes with no trade (flow-options; swing-options-aggr, last entry Nov 19) still alert.
* Seen: `shortterm-options-base` made its first trade today (SPY); Backlog question updated.
* Verified: `python -m pytest -q` 1145 passed; the new test fails on the old code. Not verified: on the Mac until the owner updates. Merge: see PR.

## 2026-12-01 (owner conversation): end-to-end test for the $1,000 account
* Why: every lane step swallows exceptions, so a wiring break shows up only as a quiet day. The go-live goal rests on this lane.
* Change: `tests/test_e2e_small_account.py`: engine switch and market hours, unforced lane call, entry of a contract of $1.00 or less, target exit after the lane's throttle, account report via `/api/small-account` after both fees, and the no-trade alarm reading the entry. Demo data, fictional.
* Checked it bites: with the $1,000 lane's step removed from `OptionLanes.step`, the test fails.
* Decision (owner delegated): resting stop/target orders at IBKR paper dropped from the critical path; see Ideas.
* Verified: `python -m pytest -q` 1150 passed. Not verified: real IBKR data (the test uses the demo provider).
## 2026-12-01 (owner conversation): keep the Mac awake around market hours
* Why: the $1,000 lane (the go-live goal) and every other lane are simulated in the server's loop; they place no IBKR orders. If the Mac sleeps in the session, nothing enters or exits. Resting stop/target orders at IBKR paper would only protect the IBKR mirror of the main account, so that half of the item is held for the owner.
* Change: `keepawake.py` (caffeinate hold, renewed each minute, 90 min before open to close, only while the loop runs); started in `__main__` on the managed Mac install; `keep_awake` in the loop status.
* Verified: `python -m pytest -q` 1149 passed (4 new). Not verified: on macOS (no Mac here); a closed lid still sleeps.
## 2026-11-30 (scheduled error check, unattended): keep the lane check that tried something

* Errors read at ~17:40 UTC (build 2c0712e, before #139): 7 NO_TRADES items. Five clear once the Mac runs #139 (they traded today).
  Still quiet: `flow-options` (0 trades ever; first possible entries are today, see FL1 and the flow coverage backlog item: a
  filter/data matter, reported, not changed) and `swing-options-aggr` (last entry Nov 19).
* Why the aggressive swing lane is quiet could not be read: its last check was empty. Swing lanes decide once per daily bar, so the
  hourly checks after the decision overwrite it. Its call rule is looser than the base lane's in every term, and the base lane bought
  AXP this morning, so the aggressive lane most likely saw a signal and was stopped at contract choice or IBKR verification (both seen
  live today on other lanes); unconfirmed.
* Change: `_remember` also stores `optlane_last_tried:<lane>` when a check opened, closed, skipped or failed something;
  `/api/optlanes` returns it as `last_tried`, the Options page shows it under Last check, and the private export carries the key.
  No rule, limit, threshold or order path changed.
* Verified: `python -m pytest -q` 1146 passed; the new test fails on the old code; `node --check` on app.js.
  Not verified: the page in a browser, or on the Mac. (Merged later the same day, see below.)
* Owner in conversation ~18:20 UTC ("Still so many errors", build 8508b99): two alarms left, swing-options-aggr and flow-options.
  Found: the aggressive swing rule is looser than the base rule in every term and base bought AXP on the Nov 27 bar this morning,
  so aggr must have had the same signal; and the scan held 20 flow sightings that qualify (open interest rose, side clear). Both
  lanes marked the bar or sighting as done BEFORE trying to enter, so one failed entry (the own feed's chain timeouts, or IBKR
  not verifying a thin contract's quote within 5 s, both seen live today) dropped it for good; the flow lane also dropped
  sightings left over by its 3-entries-per-check cap.
* Change: a swing bar is finished only when it has no signal or a trade opened (`swing_done_key`); a flow sighting only when a
  trade opened (`flow_done_key`); a failed or capped one waits for the next check. The flow lane now also reads at most 8 chains
  per check, like the swing lanes. New key names, so today's dropped bars and sightings get tried again once the Mac updates.
  The last check also keeps its note ("no scan yet"). Verification, filters, sizes and limits are unchanged.
* Verified: `python -m pytest -q` 1149 passed; the 3 new tests fail on the old code. Not verified: live on the Mac.
* Merged by the agent on the owner's go-ahead in conversation ("Yes", "Always yes"), after CI passed and pytest passed on the branch with current `main`.

## 2026-12-01 (Claude, owner conversation): run unattended on the Mac (Gateway auto-login, stay awake, data alarm)

* Owner: "go for the recommendations ... 1 to 4" (2-week trial on the Mac before any server; see the project's HOSTING-PLAN doc).
* `deploy/setup_unattended_mac.sh` (the owner runs it once): finds the installed IB Gateway, installs IBC 3.24.2 (IBC is retired since 1 Sep 2026; final release), asks for the PAPER login (password read silently, written only to `~/ibc/config.ini`, mode 600), and loads two LaunchAgents: `ibgateway` (IBC, paper mode, API on 7497 so the platform's config is unchanged, daily auto-restart 11:30 AM Bangkok, Sunday full re-login 14:00, restarted by launchd if it stops) and `feedalarm` (every 5 minutes). It schedules `pmset repeat wakeorpoweron MTWRF 20:00` (asks for the Mac password). Staying awake is PR #141/#142's `keepawake.py` (a parallel session), not duplicated here.
* `optplat.feed_alarm`: during market hours, alerts after two bad checks in a row when the platform does not answer, IBKR data is not connected, or no live IBKR quote for 10 minutes; reminds hourly; says when it clears. Mac notification, plus the free ntfy app when `OPTPLAT_ALERT_NTFY_TOPIC` is set (the setup writes a random topic). Read-only.
* Not verified: on the Mac (IBC paths, the Gateway's first-run dialogs, macOS background-item prompts). The Alerter (Codex's app) also uses port 7497; Gateway on the same port keeps it reachable.
* Verified: `python -m pytest -q` 1154 passed (5 new); `bash -n` on the script.
## 2026-12-01 (Claude, owner conversation): the IBKR budget counts what IBKR really receives

* Owner: "we're requesting a lot of data from IBKR ... reaching our limits consistently ... check this on the desk page". Read live at 20:24 UTC: the platform had counted 28 budgeted requests (engine 20 chains, scanner held 48 times, lanes' 5-min bars held 3 times) while the feed had sent IBKR 10 historical requests. 225 of 272 newest data rows came from Yahoo.
* Cause: the tiers (trade 50 / lanes 40 / research 24) counted every chain as one request, a rule from the Alerter's shared service. With the platform's own feed a chain only costs IBKR something when its daily bars are not cached, and they were cached only 15 minutes.
* Change: `OwnIBKRFeed` reports `would_spend` and `historical_used`; `IBKRDataProvider` checks the tiers against that real count and never holds a cached answer (recorded as `*_cached`). Daily bars are fresh until a session close settles (16:15 New York, early closes and holidays from `market_clock`), refreshed every 2 hours while the market is open and once after the open, with today's close in a chain replaced by the live price. They are written to `ibkr_cache/` beside the database. The own feed's 5-minute-bar share is 20 (was 12) and its daily-bar budget 20 (was 15); IBKR's own limit is still enforced by the feed at 55 per 10 minutes. No risk limit, order path or verification rule changed.
* Live, separately (owner asked "are we blocking trades?"): the main account was never held. Lane entries were stopped by IBKR verification on thin contracts (UNG, ASML, CRWD, GLD) and by the spread/open-interest filters, not by the budget. Both added to the backlog.
* Verified: `python -m pytest -q` 1157 passed (8 new; 8 fail on the old code); `node --check` on app.js. Not verified: on the Mac against IBKR.

## 2026-12-01 (owner conversation): cleanup
* Owner approved a cleanup: merged #143, #142 (includes #141), #138 and #145 by the agent after CI passed and `python -m pytest -q` passed on each merged with main (all four together: 1172 passed); closed #39, #49, #69 (stale) and #144 (resting IBKR exits; owner chose to close: the lanes send no IBKR orders). Old merged and abandoned branches deleted; switched-off scheduled tasks removed.
* Reviewed for hard rules 1-5 and 7: no order-path, risk, sizing or auth change. #138 only tightens the main account's entries (fails closed on too few closes; the base rule already needs 50). #145 stores the IBKR **paper** password in `~/ibc/config.ini` (mode 600, never in the repo) and downloads IBC 3.24.2 from GitHub without a checksum; IBC is retired, so it may stop working with newer Gateway versions.

## 2026-12-01 (owner conversation): land the Builder's short-lane retry (B-20261130-2)
* The Builder's run of 2026-12-01 04:42 UTC could not push; it left its commit as a patch in the owner's project docs. Applied unchanged (code and tests) and merged on the owner's go-ahead ("Yes", 2026-12-01 22:39 Bangkok). Its own log entry: short-term lanes marked a signal bar done before trying the entry, so the first lane in a pass lost the bar on a cold IBKR verification (`shortterm-options-base` 0 trades vs `frozen-baseline-options` 13 with the same settings); a failed short entry is now retried up to 3 checks while the bar is current.
* `docs/AGENTS.md` (from the same patch) also lists the Lane Review and a rule for chats: check open PRs and the board before building.
* Verified: `python -m pytest -q` 1174 passed (2 new; both fail on the old code, checked). Merged by the agent in conversation with the owner (CLAUDE.md rule 6). Not verified: live on the Mac; that cold-request refusals are the real live cause.

## 2026-12-02 (owner conversation): an unpriceable held option no longer freezes the main account
* Live 2026-12-01 from at least 22:48 Bangkok: the main account held 1 TLT 2027-02-19 81C (cost $1.77) with no live IBKR quote, so `_run_entries` stopped every entry ("A held position cannot be priced: entries paused"). Separately, 23:15-23:40 the IBKR API port refused connections (5 cycles), then recovered.
* Owner decision ("Yeah", 2026-12-02 00:05 Bangkok): keep trading, count the unpriced position at $0. With `SimBroker`, sizing and the open-premium cap use equity minus what the simulator counts the position at (a valid bid, else its cost); other brokers still pause. Exits unchanged.
* `errorhelp`: QUOTES_UNAVAILABLE advice now says to check TWS or IB Gateway, not the Alerter's service (out of date since 2026-11-30).
* Tests: the old pause test is replaced by three (entries go on; the hold-back blocks an entry that only fits at cost; a non-simulator broker still pauses). The first two fail on the old code, and the hold-back test fails with the hold-back removed (checked). `python -m pytest -q` 1190 passed. Not verified: live on the Mac.
* Merged by the agent in conversation with the owner (CLAUDE.md rule 6).

## 2026-12-01 (owner conversation): IBKR feed circuit breaker (B-20261201-2)
* Live problem: twice today the engine went 15+ minutes without finishing a cycle after the IBKR session changed (TWS late start, then two Gateway sessions logging each other out). Every IBKR call has a timeout (20 s, 40 s for tickers/history/ticks) but nothing bounded their sum: each watchlist symbol paid its own timeout before the Yahoo fallback (20 names x 40 s is about 13 minutes), and `_session` only reconnected when `isConnected()` was false, so a connected session that stopped answering was never replaced.
* Change (`ibkr_feed.OwnIBKRFeed` only): after `BREAKER_TIMEOUTS` (2) timeouts in a row the feed drops the session, reports state `DEGRADED`, and refuses requests with a `FeedError` for `BREAKER_OPEN_S` (60 s), so callers go straight to their fallback; the next request after the pause reconnects. Local ib_async state reads (`isConnected`, `managedAccounts`, `reqMarketDataType`, `disconnect`) no longer count as IBKR answering. `/api/health` market_data gains `breaker_trips` and `breaker_open_s`.
* Fail-closed: data from the pause is never verified, so entries that need IBKR verification are refused, not assumed. No risk limit, order path, port, client id or account check changed; the order client (`broker/ibkr.py`, client 71) is untouched.
* Verified: `python -m pytest -q` 1192 passed (4 new; all 4 fail on the old code, checked). Not verified: on the Mac against a real hung Gateway; whether the held TLT 270219C81 quote has a separate cause.

## 2026-12-02 (Claude, owner conversation): the data alarm names a login fight

* Owner, 2026-12-01 23:13-23:32: "Re-login is required ... it keeps on restarting over and over". IBC's log showed "Existing session detected" then "Re-login is required": IBKR allows one session per username, so TWS (or IBKR Desktop or the phone) and the Gateway (IBC, `ExistingSessionDetectedAction=primary`) kept kicking each other off. The password and the Gateway were fine.
* Change: `optplat.feed_alarm` reads the last 200 KB of the Gateway's log; two or more of those dialogs in 30 minutes, while the market is open, alert with the cause and what to close. Read-only.
* Account fix for the owner (cannot be done in code): only the Gateway signs in with the paper username; for the owner's own viewing, a second live username, with the paper account sharing market data from a username that is never signed in elsewhere.
* Verified: `python -m pytest -q` 1216 passed (2 new). Not verified on the Mac.

## 2026-12-02 (Claude, owner conversation): held exits use a fresh quote, judged when it arrives

* Found live 2026-12-02 00:43 Bangkok: the main account's only position (TLT 270219C81) was UNOBSERVABLE every cycle, "Quote is stale (age -283s)". The cycle reads the 20 watchlist chains first (about 5 minutes that night), then fetches the held quote, but judged it against the cycle's start time: a fresh quote looked "from the future", so its exits were never checked and entries were sized as if it were worth $0.
* Fix (`engine._run_exits`): ask the provider again for every held contract just before exits, and judge at `max(cycle start, now)`. The 60-second staleness limit is unchanged; a quote that is really old is still UNOBSERVABLE (test).
* Verified: `python -m pytest -q` passes (2 new; the slow-cycle test fails on the old code). Not verified live yet.
## 2026-12-02 (Claude, owner conversation): the scanner keeps daily bars all session; budget skips are labelled

* Found live 03:23 Bangkok: ~25 large names (DIS, GM, VZ, T ...) fell to Yahoo in one second as "IBKR had no bars". They were left out by the daily-bar budget (20 new names per 10 minutes), not missing at IBKR. And the scanner's ~200 names were refetched every 2 hours in session (#143's rule for a still-forming bar) although the scanner, swing and next-session plan drop today's bar anyway.
* Change: `daily_bars(..., completed_only=True)` for those three callers (`scanner.completed_daily_bars`); the own feed keeps bars fetched since the last close for the whole session for such reads, and still refetches once after the close. Readers that use today's bar (regime, snapshots) are unchanged. Budget skips are labelled "IBKR daily-bar budget used this round".
* Verified: `python -m pytest -q` 1225 passed (3 new; they fail on the old code). Not verified live.
* Merged by the agent (owner conversation, rule 6).

## 2026-12-02 (Claude, owner conversation): the data pill tells the truth about the own feed

* The Desk's top strip always said "IBKR CONNECTED - fills paused: BBO time unverified", with "subscriptions undefined/undefined". That text came from the Alerter's shared service; with the platform's own feed nothing is paused (every order is verified against IBKR's timestamped ticks).
* Change (app.js): for the own feed the pill shows "IBKR CONNECTED" (green) or "... - no IBKR data" (amber); the tooltip shows the last live IBKR quote and history requests out of 60. The old text stays only for the old service.
* Verified: `python -m pytest -q` 1227 passed (1 new); `node --check`. Merged by the agent (rule 6).
## 2026-12-02 (owner conversation): alert when a day-only trade is held past its flat time (B-20261201-3)

* Cause: `_close` needs an IBKR-verified bid on IBKR data. On 2026-12-01 none came between 15:45 and the close, so short-term
  SPY 261210C735 and META were carried overnight; the only trace was "could not verify a bid; it stays open" in a lane check.
* Change: `flatcheck.py` finds open trades in the short-term and lab lanes 5 minutes past their flat time (at the close on
  early-close days); `/api/errors` adds each as a P1 `NOT_FLAT_AT_CLOSE` owner alert; `feed_alarm` sends it to the Mac and the
  phone once per trade at any hour, then an all-clear. No exit rule, flat time, fill rule or order path changed.
* Not done (owner decision, in BACKLOG "Blocked on a human"): closing at an unverified mark, an earlier flat time, and the
  early-close-day flat time (next 2026-12-24).
* Verified: `python -m pytest -q` 1230 passed; the new tests fail on the old code, including a replay of the 2026-12-01 failure
  (verify refused at 15:46, trade stays open, P1 item at 15:50). Not verified: on the Mac, or that a phone notification arrives
  (needs OPTPLAT_ALERT_NTFY_TOPIC set).

## 2026-12-02 (owner conversation): option lanes on their own thread; no Mac restart near the close (B-20261201-3)

* Seen live, read-only, 2026-12-01 15:50 New York: `shortterm-options-aggr` still held AAPL 261204C352.5 and COIN 261204P112 after
  the 15:45 flat time; its last check was 15:27:45. Runner `last_success_at` null, about 300 s since start: the server restarted at
  about 15:45:45 for build 5f46c40, and the first cycle was still reading chains at about 40 s per symbol. The lanes run only after
  a cycle, so nothing tried the flat-time close. PR #159's alert would name these trades but cannot close them.
* Change: `Runner` steps `maybe_option_lanes` on its own thread every `LANES_EVERY_S` (60 s); each lane keeps its own throttle
  (short-term 120 s) and lock. `deploy.restart_held` plus a guard in `deploy/update.sh` defer an update from 30 minutes before the
  close to 10 minutes after (early closes count). No exit rule, flat time, fill rule or order path changed.
* Side effect: short-term lanes now check every 2 minutes as designed instead of once per cycle, so they ask IBKR for more
  verifications; the per-tier budget (main account first) is unchanged.
* Verified: `python -m pytest -q` 1241 passed; the 3 new tests fail on the old code. Not verified on the Mac: that tomorrow's
  15:45-16:00 checks run and close the short-term trades.

## 2026-12-02 (Claude, owner conversation): the Mac restarts between engine cycles

* Seen live 03:35-03:55 Bangkok: three restarts in 20 minutes (one per merged build; refreshing the Desk asks the updater to check, at most every 5 minutes). Each cut the running cycle short, so the main account finished no cycle for over 30 minutes; a cold first cycle takes more than 5 minutes.
* Change: `engine.status()["cycle_in_progress_since"]`; `deploy/update.sh` runs `python -m optplat.deploy wait-cycle` just before restarting, which waits while a cycle runs (at most 10 minutes; a server that does not answer is not waited for). #161's no-restart-near-the-close window is unchanged.
* Agent note: my own Desk reloads during the session triggered update checks; I read the API instead of reloading the page.
* Verified: `python -m pytest -q` 1244 passed (3 new); `bash -n deploy/update.sh`. Not verified on the Mac. Merged by the agent (rule 6).

## 2026-12-02 (Claude, owner conversation): quotes are streamed briefly instead of snapshot-waited

* Seen live: IBKR chain snapshots took ~10-25 s each (spot, then options; IBKR closes a snapshot request after ~11 s even when bid/ask arrive at once), so a 20-name main-account cycle took ~5 minutes warm and 11 minutes cold (03:55-04:06), on a 5-minute timer.
* Change (`ibkr_feed._tickers`): subscribe to up to 40 contracts, wait until each has a bid and an ask (options: also IBKR's model greeks, at most 1.5 s more), at most 3 s, then unsubscribe every line. Contracts still without a bid/ask fall back to the old snapshot request, so no quote is worse than before; a session without streaming uses the old path.
* Verified: `python -m pytest -q` passes (2 new). **Not verified live** (market closed when built): watch the first cycle on the Mac — cycle length and the share of rows LIVE_UNVERIFIED should be checked at the next open.
* Merged by the agent (owner conversation, rule 6).

## 2026-12-02 (Builder, scheduled): logs readable by Cowork agents (board R-20261201-1)

* Dashboard not reachable from this cloud run (no link to the Mac), so /api/errors was not read; picked from the board. No open
  Builder P1 that is not on hold for the owner (T-20261130-1/2 wait on B-20261130-3) or already covered by an open PR (#155).
* Change: `optplat/logmirror.py`, run by `deploy/watchdog.sh` every 5 minutes, copies only an explicit allowlist of logs
  (server, ibgateway, feedalarm, watchdog, autoupdate, update) to `~/Applications/OptionsPlatform/logs-mirror/`: newest
  2,000 lines (last 1 MB read), the API token, ntfy topic, IBKR account ids and any secret-looking config.env value blanked,
  folder 700 / files 600, written atomically, gitignored. Never config.env, `*.db` or backups; symlinked logs and a symlinked
  destination are refused. Silent on success; a failure is one line in watchdog.log and never stops the watchdog checks.
* Verified: `python -m pytest -q` 1252 passed (6 new; the watchdog test fails on the old script). Not verified on macOS:
  that the folder appears and a Cowork session can read it; IBC's log format was not seen, so redaction there is by pattern.

## 2026-12-02 21:55 Bangkok (Claude, scheduled open check): #163 blocked main-account entries; streamed quotes now wait for volume

* Open check of #163: cycle 21 s (was 5-11 min), TLT priced, stale snapshots 0, empty chains 1 (was 5). But every main-account contract failed "volume or open interest not reported" (9 of 9 per name; before #163 mostly "too low"): the stream stopped once bid/ask arrived, before IBKR's volume tick, and a missing volume fails closed. My miss: #163's test fakes sent volume with the quote.
* Fix: an option counts as quoted only with a bid, an ask and a volume; without volume after 3 s it falls back to the snapshot request (which waits for it). New test with a stream that never sends volume; it fails on #163.
* Verified: `python -m pytest -q` 1255 passed. Live check right after the Mac updates. Merged by the agent (rule 6).

## 2026-12-02 22:05 Bangkok (Claude): "not reported" says whether volume or open interest is missing

* While checking #163/#166 live, every main-account rejection read "volume or open interest not reported", which could be IBKR's streamed volume (#163) or Yahoo's prior-session open interest (Yahoo filled 0 of 6 for AVGO, GOOGL and NVDA on some reads). The message could not tell them apart.
* Change (display only; proposals unchanged, still fail-closed): "volume not reported by IBKR" vs "open interest not found (Yahoo's prior-session figure)". The existing test now asserts each separately.
* Verified: `python -m pytest -q` passes. Merged by the agent (rule 6).

## 2026-12-02 22:15 Bangkok (Claude): Yahoo open interest — empty answers retried, good answers kept on disk for the day

* Live 2026-12-02: Yahoo's prior-session open interest filled 0 of 6 rows for AVGO, GOOGL and NVDA on some reads, and an empty answer was cached for the whole New York day, so those contracts failed "not reported" all day. The first cycle after each restart also took 8-11 minutes because every name asked Yahoo again (~35 s each).
* Change (`fallback_data`): an empty answer for an expiry is asked again after 15 minutes; non-empty answers are written to `ibkr_cache/yahoo_open_interest.json` and reloaded the same New York day (prior-session open interest does not change during the day). A missing or broken file is no cache.
* Verified: `python -m pytest -q` 1257 passed (2 new; they fail on the old code). Not verified live yet. Merged by the agent (rule 6).

## 2026-12-03 (Builder, scheduled): the intraday lab reads its whole stored history (board B-20261203-1)

* Dashboard not reachable from this cloud run (no link to the Mac), so /api/errors was not read; picked from the board and the
  plan. No open Builder P1/P2 that is not on hold for the owner (T-20261130-1/2 wait on B-20261130-3; B-20261202-5/6 are the
  owner's) or covered by an open PR (#155). Took the owner's critical path (backlog "Strategy selection", step 2).
* Found: `intraday_lab.load_bars` read `store.intraday_history(limit=5000)`, the newest 5,000 bars (~64 regular sessions),
  while the store keeps 400 days and the lab's docstring says the history grows every run. From about day 64 the lab would
  quietly roll its window instead of growing, and the planned 6-month IBKR backfill would have been ignored.
* Change: `Store.intraday_history_since` (no row cap) and `load_bars` reads every stored bar from the last 400 days
  (`HISTORY_DAYS`, same as the store's keep_days). Lab setups, split, costs and the pass bar are unchanged. Lab lanes still
  read the newest 5,000 bars (they only need recent sessions).
* Verified: `python -m pytest -q` 1262 passed; both new tests fail on the old code. Synthetic timing: evaluate is linear in
  sessions (4 names: 60 sessions 4.0 s, 120 sessions 8.5 s), so 20 names x 400 days is roughly minutes, not hours.
  Not verified on the Mac: the nightly run's real duration once history passes 64 sessions.

## 2026-12-04 — data alarm names the open-Gateway-dialog cause (72-hour test)
* Thu 2026-12-03 was lost: a Configuration window left open inside IB Gateway stopped it answering the API all session
  while the Gateway still showed "connected" (feed breaker tripped 256 times; no trade anywhere; exits waited for a bid).
  Closed by hand on Fri 11:20 Bangkok; data back within a minute.
* `feed_alarm.problem` now ends every data alarm with how to clear that (click Cancel on the dialog). Test added; fails
  on the old text. Not verified live (needs a market-hours outage). Merged by the agent working with the owner (rule 6).

## 2026-12-04 (Builder, scheduled 12:43 Bangkok): trades held past expiry settle at intrinsic (board B-20261204-1)

* Dashboard not reachable from this cloud run (no link to the Mac), so /api/errors, /api/alltrades and the bad-trading
  triggers were not read; picked from the board and the 72-hour test log. No workable open Builder P1/P2 (T-20261130-1/2
  wait on B-20261130-3; B-20261202-5/6 are the owner's).
* Found by reading the exits: `_short_exit` (all short-term lanes, `small-account-1k`, `challenge-10x`) and `_lab_exit` had no
  expiry rule. A trade carried past its contract's expiry has no quote, so it stayed open for ever: cost held as open, result
  never counted. At risk now: shortterm-options-aggr COIN 261204C110 / 261204P107 (expire 2026-12-04) if tonight's close is
  missed again.
* Change: `OptionLane._settle_expired` closes such a trade as `expired_unmarked` at intrinsic value on the underlying's
  expiry-day close (daily bars); with no such close it stays open with an error, never a made-up price. Same reason code and
  text the swing lanes already use. No threshold, size or verification rule changed for any tradable contract.
* Also: docs/AGENTS.md now carries the owner's ERROR LOOP (2026-12-04).
* Verified: `python -m pytest -q` 1267 passed (4 new; 3 fail on the old code). Not verified on the Mac (it updates from
  `stable`); not run against a real expired IBKR contract.

## 2026-12-04 — owner conversation: start v2, freeze v1 after the 72-hour verdict
* Owner decisions: start v2 and pause v1 lanes (yes); paid options history and a US server (later). Owner also asked for a
  full assessment of how everything runs, with adjustments made without asking.
* `lane_control.V1_FREEZE_AT` = 2026-12-05 09:00 UTC (Sat 16:00 Bangkok, after the 14:40 verdict): from then every lane,
  the main account (engine entry gate) and every lab lane open nothing new; open trades keep their exits. Pausing only
  removes entries, so it cannot add risk (hard rule 2). Tests: freeze on/off at the boundary, config cannot unfreeze,
  frozen main account opens nothing, paused lanes no longer count as "switched on" for the quiet-day alarm (a real bug:
  the owner-paused swing lanes would have alerted after 3 quiet sessions).
* `docs/V2_PLAN.md`, CLAUDE.md direction, `docs/AGENTS.md` roster (a Nightly agent on the Mac is proposed to replace the blind
  cloud Morning Brief, Builder and Lane Review; creating it needs the owner's approval). Snapshot branch `v1` = d1a4608 (tag pushes are refused by the session proxy); branch `v2`.
* Merged by the agent in the owner conversation (CLAUDE.md rule 6). Not verified on the Mac: the freeze takes effect
  Saturday; the Nightly run checks it.

## 2026-12-04 — one recurring agent (owner conversation)
* Owner: "I'm scared we're creating too many agents that are disconnected". Switched off the Morning Brief, Lane Review
  and Pre-open push; the Builder became the Nightly agent (review + verify + one PR, v2 direction). Creating a new
  Mac-linked agent was refused by the session's permission check, so the Nightly agent stays in the cloud until the
  owner turns on "Require this computer" for it. `docs/AGENTS.md` roster updated. Merged by the agent in the owner
  conversation (CLAUDE.md rule 6).

## 2026-12-04: the next-open preview respects lane pauses (owner: "stop with the shares account")
- The owner asked to stop the shares lane until shares come back as investing strategies. `swing-pullback` was already
  paused in `lane_control.PAUSED_BY_OWNER` (2026-12-02) and has opened nothing since 2026-11-24, but the next-open
  preview ignored pauses and kept listing share buys as "Likely buy" (XLF, XLV on 12-03; XLB, XLRE, MCD on 12-04).
- Fix: `nextsession.mark_paused` moves a paused lane's buys and queued lines into `blocked` ("lane paused: ...") and
  keeps its holds and exits. `/api/swing` now also returns `paused`. Tests added; full suite passes (1274).
- Not changed: the two open share trades keep their normal exits (a pause never closes positions). The v1 freeze on
  2026-12-05 09:00 UTC stops every v1 lane anyway; shares come back only as a v2 investing strategy.
- Not verified: the preview on the Mac after deploy until the next plan rebuild.

## 2026-12-04 (Nightly, second run, from the 72-hour watchdog's rows): lab-lane trades in /api/alltrades
* Watchdog (no GitHub write access) found live: lab-gap-go-short (2 open) and lab-orb-30-short (1 open) in
  /api/lab-lanes but not in /api/alltrades, so the Trades page, lane totals and Saturday's 72-hour window P&L left them out.
  Confirmed in code: `alltrades.build_all` never read the `lab_lanes` registry.
* Fix: `_lab_rows` lists every registered lab lane's ledger (real and fictional kept apart), with text for the lab's
  `setup_*` exit reasons. Display only: no entry, exit, size, risk or auth change.
* Verified: `python -m pytest -q` 1275 passed; the new test fails on the old code. Not verified on the Mac (it updates from
  `stable`); the watchdog's own patch was used as a reference and re-checked, not applied blindly.

## 2026-12-05 (owner in conversation): v2 phase 2a, SPY/QQQ 1-minute history from IBKR
* Owner said "yes" to the research-first plan (ASSESSMENT-2026-12-05): Gate A on Dec 20 needs SPY/QQQ 1-minute history
  back to 2019 to backtest the opening-range breakout and noise-area momentum on shares.
* `ibkr_feed.minute_bars` asks the platform's own read-only feed (client 72) for one regular session of 1-minute TRADES
  bars, through its existing pacing and breaker. `minute_history.MinuteBackfill` runs only while the market is closed,
  25 requests per engine loop in a background thread, newest day first, and resumes (stored days and days with no
  session are never asked again). One gzip CSV per symbol per day under `<db dir>/history/ibkr_1min/`, plus
  `quality.json` (short days, missing minutes). `GET /api/minute-history` shows progress and gaps.
* Why `main` and not the `v2` branch: the only running IBKR connection is the v1 process on the Mac; this is data
  recording, which the v1 freeze allows. v2 reads the files. CSV instead of Parquet: no new dependency; phase 3 can
  convert. No order, risk, exit or auth change; research data never feeds an order.
* Verified: `python -m pytest -q` 1283 passed (8 new tests with a test-fixture feed). Not verified: real IBKR answers
  for old dates (how far back 1-minute bars go on this account), until it runs on the Mac tonight.
* Also fixed in the same PR: CI failed 86 API tests on a fresh install. fastapi 0.165.1 (released this week) calls
  opentelemetry-api's `get_logger` in a way 1.46.0 rejects, so every HTTP request raised TypeError. A fresh install on
  the Mac would have broken the Desk the same way. `pyproject.toml` now caps `opentelemetry-api<1.46` (already a fastapi
  dependency; no new package). Verified in a clean venv: 86 failures before the cap, 1283 passed after.
* Follow-up (same day): the minute backfill now matches DATA-PLAN-2026-12-05 set D (agreed in another owner chat):
  it starts at 2016-01-04 instead of 2019, and stores under `~/OptionsData/ibkr/underlying_1min/` (market data stays on
  the Mac, outside the repo) unless `OPTPLAT_HISTORY_DIR` is set. Nothing had been fetched yet (the market was open
  since the merge), so nothing moves. 1284 passed.

## 2026-12-04 22:40 UTC (scheduled check of #181/#182, owner chat session): minute backfill running; three fixes
* Mac on build 44c2ff4: SPY 114 and QQQ 107 days stored (newest 2026-12-03, oldest 2026-06-24) since Friday's close,
  no missing minutes, last_error empty, IBKR history use 47 of 55 per 10 minutes. The 5 "no session" days were real
  holidays (Thanksgiving, Labor Day, July 3).
* Fixes (raised in START-HERE by another owner chat, all in my own #181 code):
  1. An empty minute answer was stored as "no session" forever; ib_async returns an empty list on IBKR errors, and the
     holiday table covers only 2026-2027. Now each year's trading days come from one IBKR daily-bar request per symbol;
     a day without a daily bar is a holiday; an empty minute answer on a trading day is retried after 6 hours and
     listed as failed after 3 tries. Old "no_session" entries are dropped so they are checked again.
  2. The backfill could use up the 10-minute IBKR history window right before the open. Now it stops 30 minutes
     before the open and starts 30 minutes after the close.
  3. keepawake held the Mac awake only around market hours, so the night/weekend backfill could stall on idle sleep.
     It now also holds (same 3-minute self-expiring holds) while the backfill has days left, and lets go when done.
* Verified: `python -m pytest -q` 1295 passed (11 new tests). Not verified: how IBKR answers for 2016-2019 minute bars.
## 2026-12-05 — read-only futures data probe (owner: "I have CME don't I?")
* `OwnIBKRFeed.futures_probe` + `GET /api/data-feed/futures-probe?symbol=MES|MNQ`: qualifies the CME front month and asks
  IBKR for ONE quote; answers LIVE, NOT_SUBSCRIBED (error 354/10089/10090/10091/10168 or a delayed data type),
  NOT_LISTED or NO_QUOTE. Data only: no order path, no futures anywhere else. Same token check as every route.
* Tests: LIVE, NOT_SUBSCRIBED with the error listener removed afterwards, and refusal of any symbol but MES/MNQ.
  1278 pass. Not verified live yet: merged after the 2026-12-04 session so the update's restart misses the 72-hour test.

## 2026-12-05 (Nightly, cloud, ~00:00 UTC run): ThetaData sets A-C downloader (DATA-PLAN-2026-12-05 build spec)
* No Mac access (no built-in browser in the cloud run): live checks not done. The 21:18 UTC firing of this task stopped
  at a usage limit; this is its retry.
* Own mistake, fixed: I first opened #184 (v2 phase 1 slice 3, the committee) before reading START-HERE, where the owner
  paused slices 3-5 until Gate A and assigned this run the ThetaData PR into `main`. Closed #184 unmerged; its branch
  stays for after Gate A.
* Added `src/optplat/optionsdata/` (stdlib only, CSV.gz like set D, no new dependency): sets A (1-minute quotes) and B
  (1-minute first-order greeks), SPY/QQQ, 0-14 DTE, strikes within 5% of set D's open; set C (EOD chain, open
  interest). Trading days, opens and early closes come from set D, newest first, after 18:00 New York. Temp file +
  fsync + rename, SQLite manifest with sha256 (re-hashed when size/mtime move), mkdir lock, 14-minute batches, 4 at a
  time, 50 GB disk guard, self-expiring caffeinate while days are left, `_status.json` with aggregates only. 471 and
  disk alert the owner (NEEDS YOU, at most every 6 h); 429/474/571/572 back off; 570 splits by expiration; 472 and other
  errors retry after 6 h and fail after 3. `deploy/setup_optionsdata_mac.sh` (Java 21 check or Temurin with SHA-256,
  jar, hidden key entry, config bound to 127.0.0.1, lib jar pin, two LaunchAgents, check-day test before the job is
  switched on). The watchdog reloads either agent if installed but not loaded. `.gitignore` keeps data files out.
* Verified: `python -m pytest -q` 1317 passed (22 new, fake Terminal on localhost: filtering, quality, DST and early
  close, newest-first, 570 split, 471, 472 retry/fail, transient retry, cut-off answers, resume after kill, checksum
  refetch, lock, disk guard, Terminal down, set D wait, check-day, watchdog reload, no tracked data files);
  shellcheck clean. Not verified: anything against a real ThetaData Terminal (endpoint names, row fields, timestamp
  format, `Next-Page`, the config file name, the lib jar name); the setup script on a Mac. The setup run's check-day
  is the first real test. The v1 trading path never imports the package (tested).

## 2026-12-05 01:40 UTC (scheduled re-check, owner chat session): backfill on its own thread
* Mac on build afe5a4d (#183 fixes included): SPY 340 and QQQ 324 days stored (oldest Aug/Sep 2025), 0 failed days,
  0 waiting retries, trading calendars for 2025-2026 fetched, holidays 12/11, keep_awake active.
* Found: after the update the first engine cycle took 18 minutes (01:14-01:32 UTC; overnight IBKR snapshots time out
  and fall back to Yahoo), and the backfill, stepped after each cycle, stood still that whole time. Same failure the
  option lanes had on 2026-12-01 (B-20261201-3).
* Fix: `Runner` gets a third thread (`optplat-data`) that calls `maybe_minute_history` every 5 minutes (same pace as
  before, ~25 requests per 5 minutes) whatever the engine cycle is doing; the main loop no longer calls it.
  `/api/engine/status` shows `data_thread`. Test: the backfill steps while a cycle is blocked.
* Not fixed (v1, not exit-related while the market is closed): the slow first cycle itself. It matters on a weekday
  restart; noted for Nightly.
* Verified: `python -m pytest -q` 1321 passed.
