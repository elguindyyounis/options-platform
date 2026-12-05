# Backlog

Ordered by priority. Agents: take the first item that is not **BLOCKED** and does not need a human
decision (see `CLAUDE.md`). Move finished items to Done with the PR link.

## Direction: a self-improving research platform (owner, 2026-11-11)

Goal: a paper-first research platform that keeps challenging its own decisions, measures what worked,
and tests better approaches, with entries and exits automated in paper mode only. Principles:

* Improvement is a research loop. A hypothesis and its pass criteria are written down **before** results
  exist, a challenger runs in shadow mode against an unchanged frozen baseline, and it is judged only
  by those criteria (minimum trade counts, out-of-sample split). Promotion, risk limits and the
  evaluation criteria belong to the owner. An agent never edits its own grading.
* Trading logic stays deterministic. Reasoning is a structured record (inputs, thresholds, the
  assumption relied on) stored per decision and joined to outcomes later. Language models review and
  propose hypotheses offline; they never place orders, and every order passes the risk gate.
* No signal is used by a strategy until it has shown predictive value in the framework.
* Free Yahoo data is delayed, unofficial, and updates open interest once a day. True unusual-activity
  detection needs licensed trade-level data (blocked on the owner). GEX is model-dependent.

## Standing direction: research first, broker last (owner, 2026-11-14)

The end goal is to place real trades through a broker one day, once entries and exits have been understood and
optimised well. Until then this is pure research on simulated and paper trades. Each run follows this loop, and
every run starts from what the previous one learned:

1. Form a hypothesis from what the data and post-mortems show. Write its pass criteria down **before** results exist.
2. Implement it as a research-only lane or challenger beside the frozen baseline (`frozen-baseline-options`).
3. Collect the evidence. Judge it only by the written criteria (minimum trades, out-of-sample split, stressed exits).
4. Post-mortem: what worked, what did not, and which assumption failed. Log it in `docs/AGENT_LOG.md`.
5. Repeat.

Agents never decide that the platform is ready for a broker. That is the owner's call, and it never loosens a risk
limit. Agents report evidence plainly, including when it is too thin to say anything.

**Broker-readiness checklist (the owner judges; an agent only fills in the evidence):**

* Entry quality: results by lane against the frozen baseline, above the 30-trade minimum, out-of-sample.
* Exit quality: results by exit reason, with stressed (size-aware) exits shown beside bid exits.
* Not a one-trade story: results with the best trade removed, and by underlying and by day.
* Real data only: nothing on synthetic data counts. Quotes need verified timestamps.
* Costs: fees and slippage included, and no lane judged on its best trade.
* Operations: restart recovery, the runner staying healthy, and the kill switch tested.
* Owner decisions still open: risk limits, position sizing caps, promotion, and the broker adapter.

Own data the owner provides stays out of commits and logs, and results are labelled by source.

## Next up

* **Strategy selection, owner 2026-12-02 (critical path, replaces 'pick one signal and wait').** In order:
  (1) run the intraday lab nightly after the close and show it on the Lab page;
  (2) IBKR 5-minute backfill to 6+ months (1-week requests, after hours, inside the feed's budget) so the lab is not limited to 60 days (prerequisite DONE 2026-12-03, B-20261203-1: the lab now reads every stored bar up to 400 days, not the newest 5,000);
  (3) price candidates as options from the platform's recorded quotes (real spreads, delta, decay) instead of the declared rough bar;
  (4) a CANDIDATE becomes a new pre-registered paper lane (owner decides); setups that fail stay out of paper trading.
  Finding 2026-12-02: the daily lab (`lab.py`, first run ever) rejected all 4 daily long setups on 12 names over 1 year;
  `pullback-trend`, the swing lanes' rule, averaged -1.6% a trade (30% won, 0 of 4 windows positive). A TradingView
  backtest of the live EMA9/VWAP rule on 6 months of 5-minute bars: SPY +0.5%, QQQ -4.6%, NVDA -9.3% (long only).

* **Kronos follow-ups (after K1 has data, display only first).** A Lab card for `/api/kronos`. Descriptive only until K1 has a verdict: would the short-term lanes' trades have done better when Kronos agreed? Any filter or vote from Kronos needs its own registered test with costs and the owner.

* **Debit spreads for the options account (owner, 2026-12-01).** With the movement floor (below) most volatile names
  are "too expensive for the size cap" on $1,000, so the account may sit idle. A one-strike-wide debit spread costs a
  fraction of the call. Build order: a simulated spread lane first (needs the multi-leg position model noted under the
  capital plan), then an IBKR paper combo order only after the owner approves the order-path change (hard rule 1).
* **Lane thesis and review loop (owner, 2026-12-01).** Started: `docs/LANE_PLAYBOOK.md` (thesis, evidence, pre-trade
  checklist, repo lessons) and a weekly Lane Review scheduled task. Still open from it:
  * "Cheapest fit" flag: when every higher-ranked name failed the size cap, the Desk says the trade was what was left.
  * Regime gate for the swing family (TRA: trend setups only in trends); a new lane id, pre-registered.
  * Stage and regime column per lane on the Lanes page; deflated result for the best of N lanes (Vibe-Trading).
  * *Owner decision:* ATR-scaled stops instead of one fixed percentage (exit thresholds are the owner's).
  * *Owner decision:* point the $1,000 options account at the short-term family (the only one with wins so far,
    n tiny) instead of liquid-trend.
* **Stream 5-minute bars instead of asking for them again (found 2026-12-01).** IBKR can keep a bar request open and push each new bar (`keepUpToDate`), so the core names would cost one historical request per day instead of two every 10 minutes. Needs resubscribing after the Gateway's daily restart; test on the Mac before relying on it.
* **Verification misses on thin contracts (found live 2026-12-01).** "IBKR could not verify ... not bought" on UNG, ASML, CRWD, GLD (Jan 2027 and Dec 2026 options): IBKR's newest timestamped BID_ASK tick must be under 5 s old, and quiet contracts do not tick that often. Not a data-budget problem. Options that keep the rule: ask again once or twice a few seconds later; prefer the nearer, busier expiry. Loosening the 5 s rule is an owner decision.

* **Flow lane coverage (found 2026-11-30, display first).** Half of the Nov 27 sightings (20 of 40) have an UNCLEAR side, and the lane needs BUY or SELL plus rising open interest, so those can never qualify. Show on the Lanes page how many sightings reach each step (sighted, side known, open interest rose, extreme, entered) so a quiet flow lane is explained, not guessed. Changing the qualifying rule needs a new lane id (FL1).

0000000. **Capital plan lanes (owner, 2026-11-28).** Plan: https://claude.ai/artifact/GnYyVRc5TaVxJDTY3bvYjp. Lane 1, the
   $1,000 account, is built (see Done). Still open, each paper only and written down before its first result: (2) the
   short-term signal as one- or two-strike debit spreads; (3) LEAPS, 12 to 24 months, delta about 0.75, on SPY/QQQ/core
   names above their 200-day average; (4) LEAPS with a 30- to 45-day short call; (5) the wheel on ETFs; (6) Minervini
   trend-template swing calls. Spreads and short calls need a multi-leg position model the lanes do not have yet.
   *Owner decision:* a registered pass test for the $1,000 account (it is not in `lane_hypotheses.REGISTERED`, whose
   family size and Bonferroni split must not move without the owner).

000000. **Challenge 10 (2026-11-21).** Check that no Desk equity or lane P&L figure sums only some positions' marks; show "n of m marked" instead. See `docs/CHALLENGES.md`.

00000. **Callouts follow-up (2026-11-19).** `callouts.py` is built; still open: record `days_to_earnings` and the 5-day pre-event return in the shadow book so E6 can run, then evaluate E6/C1 only after 30 resolved callouts.

0000. **Owner roadmap (2026-11-17).** Bigger pieces, in order, in `docs/OWNER_ROADMAP.md`. Item 1 (Market context page) is done; take item 2 next.

000. **Evolution plan, Phase 1 (owner priority, 2026-11-16).** See `docs/EVOLUTION_PLAN.md`. Shadow book first slice is built
   (`shadow.py`, see Done). Still open, in order (R1 regime reading per follow DONE 2026-11-24, but the scanner only started passing it on 2026-11-27; a and b need strategy plumbing and an earnings source, so (c) was taken first): (a) follow the top candidates of each strategy and lane, not only the generic
   most-active pick: strategies DONE 2026-11-19 (`chosen_by` tags, top 3 per strategy per chain); the five options lanes DONE 2026-11-23 (`follow_lane_pick`, tagged `chosen_by` `lane:<name>`; the $1,000 challenge account is not included; a path grows only when the engine scan reads that chain); (b) record IV percentile and days to earnings per followed contract (listed in `missing_features`): IV percentile DONE 2026-11-18 (`name_iv`, `iv_percentile`; appears once a name has 20 prior days, so unknown until then), days to earnings DONE 2026-11-21 (`earnings_context`, from the event calendar's unofficial Yahoo dates, labelled `unofficial estimate`; unknown when the source cannot say; days SINCE earnings and the trailing 5-day return DONE 2026-11-22 (`last_earnings` learns a report date from the name's own earlier follows once it has passed, labelled `earlier shadow-book estimate`; `return_5d_pct` from the snapshot's last 6 daily bars; both absent = unknown). The exact 5-day return BEFORE a report is not recorded: E6 must take it from the bid-path underlying prices or accept the trailing figure);
   (c) exit replay harness over `shadow_points`: DONE 2026-11-17 (`exit_replay.py`, `GET /api/shadow/exits`; not yet fed real data); (d) independent-observation counting: DONE 2026-11-17 (`one_per_underlying_day`, `independent_observations` in `/api/shadow`; used by `exit_replay` and, as of 2026-11-25, `entry_replay`); (e) entry replay for E1-E4, S1, R1: DONE 2026-11-25 (`entry_replay.py`, `GET /api/shadow/entries`; not yet fed real data). Note: the $1,000 challenge lane already follows via `OptionLane._enter`.

00. **Follow-ups from the tracker (owner decisions marked).** Once the tracker has 20 or more marks in a group, check whether any feature
   beats the average; only then consider letting the `flow` agent support a trade (owner decision, since it adds conviction). Add a "chains read" count to the tracker page. Single-stock watchlists need a first real run to see spreads and earnings handling.

0. **Challenger agent's list.** The open challenges (counterfactual journal, display-only GEX, stressed lane P&L,
   signal provenance doc) live in `docs/CHALLENGES.md`; the daily agent takes one per run.

1. **Schedule the weekly report.** `python -m optplat.weekly` exists; running it on a timer and where the
   owner reads it (file, email, notification) is the owner's choice.

2. **Use scan results.** Let unusual-activity and most-active names feed the committee's sentiment agent and, if the owner
   wants, an auto-managed watchlist (single stocks need a known earnings date). Record scan chains for replay.
2b. **Swing lane, next steps.** Register it as a pre-registered experiment with pass criteria, compare it with the frozen
   baseline on the same days, record daily bars for honest replay, and decide with the owner whether a version should trade
   options with 7 to 45 days to expiry (that fits the risk policy; it needs an owner decision to promote).
3. **Short-term lane, next steps.** The EMA9/VWAP lane exists (Done). Next: register it as a pre-registered
   experiment with pass criteria, record intraday bars for honest replay, and add a second rule to compare. Real intraday
   option fills need the owner to change the risk policy's 7-day minimum and a real-time quote source.
4. **Scale in and out of held positions.** The committee sizes new entries between 10% and 100% of the
   engine cap and learns that share from outcomes. Trimming a loser or adding to a winner needs exit-manager
   support (partial sell orders; adds must still pass the risk gate and its per-order and total-premium caps).
5. **Agent coverage the owner can unblock.** News sentiment needs a data source. The events agent covers
   earnings and FOMC only; CPI, jobs data, dividends and index events need a source. Earnings dates come
   from Yahoo's unofficial calendar and are unverified, so a paid or official earnings feed would be better.

Existing items, in order:

6. **Trailing stop exit.** Optional trailing stop alongside the fixed take-profit/stop-loss, off by
   default, with tests for ratchet behaviour and unobservable quotes.
6. **Audit view.** Dashboard panel and endpoint for the audit log of a selected order.
7. **Storage hygiene.** Schema version table and a simple migration runner; indexes on
   `orders(state)`; paginate `list_orders`.
8. **CI hardening.** Add `ruff` and a type check (`mypy` or `pyright`) to the workflow; fix what
   they find without changing behaviour.

0000. **UX follow-ups (owner, 2026-11-21).** Swing lane rule is technicals only: add a reason-to-buy (catalyst, earnings context, relative strength) from free sources, registered as a hypothesis before use (strategy change; no sizing or exit change). Market page: confirm heat map reads well populated. Context page: hold until gamma data exists. Short-term: keep minimal. Agents: matured-vote record stays empty until entries run; explain on page.

00000. **R1 market-regime data (owner, 2026-11-23).** Record SPY RSI14, SPY drawdown from its 20-day high and SPY's day return on every shadow follow (SPY chain/closes are read each scan), then evaluate R1 with `research.py`. Related display idea: show net call/put exposure across open positions on the Desk.

000000. **Regime follow-ups (2026-11-24).** Feed the scan's breadth (share of names up) into `RegimeSource`; record the regime reading on every shadow follow for R1; show the regime as a pill on the Desk; add the guard to the swing and short-term share lanes; consider market-trend alignment (puts only when SPY is not in an uptrend) as hypothesis R2.

* **Swing lanes' expired-contract close uses the latest daily close, and 0 when no bars** (found 2026-12-04 while fixing B-20261204-1): `_long_exit` settles at `intrinsic(spot=r["close"])`, the newest completed daily close, which is not the expiry-day close when checked days later, and records 0 when the daily read fails. Use `_settle_expired` there too (with a test).

## Blocked on a human

* **Closing a day-only trade when IBKR cannot verify a bid** (found 2026-12-02, B-20261201-3): today the trade is carried overnight and an alert fires. Options for the owner: close at the last unverified mark after N failed tries (records a fill price IBKR did not verify), or start the flat-time close earlier. Both change exit behaviour, so they wait for the owner. Related: on early-close days (next: 2026-12-24, close 13:00) the short-term lanes may enter until 15:00 and flat by 15:45, both after the close, so a morning trade is carried; the alert now fires at 13:05, but the flat time itself is an exit-rule decision.

* **Option lanes on IBKR data (found 2026-11-27).** `pick_contract` refuses every unverified IBKR or fallback chain and
  `_marks` returns nothing under `execution_veto`, so no lane can open, price or exit a trade on `OPTPLAT_DATA=ibkr`.
  Proposed (no loosening): verify the one chosen contract with `execution_quote` at entry and for marks. Spends the
  Alerter's shared historical budget, so it waits for the owner's OK.

* **Validating any signal.** `VALIDATED_SIGNALS` in `signals.py` is empty. Adding a name is the owner's
  decision, after `study_signal` and a pre-registered experiment support it.

* **Daily loss halt.** Stop new entries once equity is down X% from the day's start; exits keep
  working. Needs the owner to choose X (a risk-limit default) before anyone builds it.
* ~~Real broker adapter (IBKR paper).~~ Built 2026-11-26 on the owner's instruction (see Done). Next: a report comparing IBKR paper fills with the simulator's from the `ibkr_mirror_*` audit; a first live paper run during market hours.
* **Licensed, timestamped options data.** Needs an account and budget decision.
* **Earnings and event blackout.** Needs a trustworthy event-calendar source.
* **FOMC table beyond 2027.** `events.py` fails closed for later dates. Add a year only from federalreserve.gov.
* **2027 NYSE holiday table.** Needs an official source; the clock fails closed for unknown years.
* **Risk-limit tuning, strategy promotion.** Owner decisions, driven by evidence from the research loop.

## Ideas (unscheduled)

* From the outside-repository review (`docs/EXTERNAL_REPOS_2026-11-27.md`): a seeded random-entry null row in exit replay and
  lane results; TRA's typed-judge pattern if a news source is chosen; Cboe chains as a quote cross-check (owner: data source);
  resting stop/target orders at IBKR paper (owner: order types under hard rule 1; taken off the critical path 2026-12-01: they would protect only the IBKR copy of the main account, not the simulated lanes, and would disagree with the simulator's record; revisit for live trading); swing-lane "reason to buy" hypotheses
  (relative strength, volatility contraction), registered before use.

* Recorder storage: snapshots are about 20 KB of JSON each. At the default 5-minute interval and two
  symbols that is roughly 3 MB a day (about 90 MB for the 30-day default). Compress, or store only
  rows near the money, before running a short interval or a long watchlist.
* Record the strategy name on each order (schema change) so `/api/results` can report per strategy; freeze a point-in-time GEX snapshot per entry like the alerter.

* Turn the size-vs-liquidity note into an entry check, plus bid-concession exit stress like the alerter's `exit_stress` (risk change: owner decision).

* Fee/commission model for the sim broker (needs an owner-chosen cost assumption).
* Dashboard UX steps (one per run): top candidates and why-taken/skipped from cycle data; per-account view (alerter-only data); upcoming calendar (needs event source); Node UI contract test like the alerter's.

* Per-sector concentration limit once a sector map exists.
* Notification hook (email/webhook) for kill-switch, stalled runner, unresolved orders.
* Multi-leg support is deliberately out of scope until single-leg paper results are understood.

## v2 research (owner "yes", 2026-12-05)

* Gate A (Dec 20): pre-registered opening-range breakout (5-min, QQQ) and noise-area momentum (SPY) backtests on shares,
  on the phase 2a files (`minute_history.read_day`), held-back last 30%, random baseline, costs. Write the specs and
  pass criteria **before** running. Needs the backfill to reach at least 2022.
* DONE 2026-12-05 (Nightly): ThetaData sets A-C downloader (`optplat.optionsdata`, `deploy/setup_optionsdata_mac.sh`,
  watchdog reload). Waits for the owner's purchase and the setup run (PASS). Open: record the Terminal version in the
  manifest, contract count vs the listed chain, cross-check trading days against ThetaData's calendar, add
  `thetaterminal.log` / `optionsdata.log` to the log mirror allowlist.

## Done

* **Short-term and lab trades held past expiry settle at intrinsic** (board B-20261204-1, Builder 2026-12-04): a trade carried past its contract's expiry (IBKR could not verify a bid at the close, as on 2026-12-03) had no way out, because an expired contract has no quote: `carried_over` waited for ever, the cost stayed counted as open (the $1k lane's 25% room) and the result was never recorded. `OptionLane._settle_expired` (used by every short-term lane, `small-account-1k`, `challenge-10x` and the lab lanes) closes it as `expired_unmarked` at intrinsic value on the expiry-day close from daily bars; with no such close it stays open and says so. Swing lanes keep their older rule (latest daily close; 0 when none), noted as a follow-up below.

* **Intraday lab reads its whole stored history** (board B-20261203-1, Builder 2026-12-03): `load_bars` read only the newest 5,000 stored 5-minute bars (about 64 sessions), so the lab's history could never grow past ~64 days although the store keeps 400 days and the lab says the history grows every run; a 6-month backfill would also have been ignored. It now reads every stored bar from the last 400 days (`intraday_lab.HISTORY_DAYS`, `Store.intraday_history_since`). Runtime is linear in sessions (synthetic: 4 names, 60 sessions 4 s, 120 sessions 8.5 s). Lab rules and pass bar unchanged.

* **Logs readable by Cowork agents** (board R-20261201-1, Builder 2026-12-02): the watchdog (every 5 minutes) runs `python -m optplat.logmirror`, which copies only the allowlisted logs (server, ibgateway, feedalarm, watchdog, autoupdate, update) to `~/Applications/OptionsPlatform/logs-mirror/`: newest 2,000 lines, token / ntfy topic / account ids and any secret-looking config.env value blanked, folder 700 and files 600, gitignored. Never config.env, the database or backups; symlinks are skipped. Needs no reinstall: the watchdog script updates with `stable`.

* **Option lanes on their own thread; no restart near the close** (B-20261201-3 root cause, owner conversation 2026-12-02): live at 15:50 New York on 2026-12-01 the short-term lanes had not checked since 15:27 and still held AAPL 261204C352.5 and COIN 261204P112. The lanes were stepped only after each engine cycle, and the Mac had restarted at 15:45:45 for a `stable` update, so a cold cycle (about 40 s per symbol) ran through the close. The runner now steps the option lanes on a separate thread every 60 s (each lane keeps its own throttle and lock), and `deploy/update.sh` defers a restart from 30 minutes before the close to 10 minutes after (`deploy.restart_held`).

* **Owner alert when a day-only trade is held past its flat time** (B-20261201-3, owner conversation 2026-12-02): on 2026-12-01 short-term SPY 261210C735 and META stayed open overnight because IBKR could not verify a bid at 15:45, and the only trace was an ordinary lane error. `flatcheck.py` lists open trades in the short-term and lab lanes 5 minutes past their flat time (at the close on early-close days, and every day after while carried); `/api/errors` shows each as a P1 `NOT_FLAT_AT_CLOSE` owner alert, and the Mac feed alarm sends it to the phone once per trade, at any hour, then an all-clear. No exit rule, flat time or fill rule changed.

* **Self-approving paper lanes** (owner 2026-12-02: "approve on your own ... if it doesn't work fix it"): `lab_lanes.py`. A lab CANDIDATE becomes a paper options lane at once; trades on the setup's own signal and exits; paused automatically after 20 closed trades not positive after fees, or 2 lab runs in a row that reject it. The intraday lab runs itself nightly after 16:15 New York. `GET /api/lab-lanes`. CLAUDE.md records the owner's rules (backtest first, the platform approves paper lanes, fix your own failures).

* **Published SPY/QQQ strategies in the intraday lab** (owner 2026-12-02): 5-minute ORB (Zarattini & Aziz 2023) and noise-area momentum (Zarattini, Aziz & Barbon 2024), rules as published, coin-flip-direction baseline. A pass becomes a proposed SPY/QQQ options lane (owner decides).

* **Simplify, step 1: losing lanes paused** (owner 2026-12-02: "Yes ... keep our successful lanes that are almost there"): `lane_control.py`. `swing-options-aggr`, `swing-options-base`, `swing-pullback` and `shortterm-ema9-vwap` open no new trades; open trades keep their exits; records and SW1/ST1 stay. Kept: short-term options (aggr, base, frozen), 10x challenge, $1,000 account, flow options (single names, FL1), the main account. Next: the two published SPY/QQQ strategies in the intraday lab.

* **Intraday strategy lab** (owner 2026-12-02: backtest before paper trading): `intraday_lab.py`, 8 declared setups x long/short on 5-minute bars of the core names, holdout = last 30% of days, random-entry comparison (Bonferroni over 16), options cost bar, `GET /api/intraday-lab`, `POST /api/intraday-lab/run`. Downloads 60 days (research history only) and stores them, so history grows.

* **One unpriceable held option no longer pauses every entry** (owner 2026-12-02): a thin TLT call (Feb 2027 $81, no live IBKR quote) froze the main account's entries for the whole session. With the simulator as the broker, entries go on and are sized as if that position were worth $0 (equity minus what the simulator counts it at; the open-premium cap is checked on the same $0 view). Any other broker still pauses. The position still exits only on a real quote. Error advice no longer points at the Alerter's data service.
* 2026-12-01: IBKR feed circuit breaker: a connected but silent session no longer stretches a cycle past 15 minutes (B-20261201-2). Still open: a per-cycle IBKR time budget in the engine (the unpriced TLT hold is handled by #148).
* **Kronos shadow forecaster + K1** (owner 2026-12-01): optional, record-only (`kronos_shadow.py`, `deploy/install_kronos.sh`, `GET /api/kronos`). Stores 5-minute bars of the short-term names (30 days) so the model has multi-day context; forecasts in a background thread; K1 pre-registered.

* **Movement floor on the options account + decider label (2026-12-01).** The options account bought a TLT call
  (bond ETF, about 0.7% a day) because it was the only name that fit the $348 size cap. `MovementFloor` now skips
  names whose last 20 days moved less than 30% a year (about 1.9% a day). The Desk no longer shows the shadow test
  decider as "Committee would reject". `TrendStrengthGate` refuses trend trades in a 20-day range (TRA's measure).

* **End-to-end test for the $1,000 account** (owner critical path 2026-11-30): `tests/test_e2e_small_account.py` drives the engine's own lane call (not forced, market hours enforced) through an entry, a target exit, the account report over the API and the no-trade alarm. Removing the $1,000 lane from the lane step makes it fail.
* **Mac stays awake around market hours** (owner 2026-11-30, critical path item 1): `keepawake.py` renews a 3-minute `caffeinate -i -s` hold every minute while the loop runs, from 90 minutes before the open to the close on trading days. Managed Mac install only; off with `OPTPLAT_KEEP_AWAKE=0`. State in the loop status (`keep_awake`). Limits: a closed lid still sleeps; a Mac already asleep before the window is not woken (optional owner command: `sudo pmset repeat wakeorpoweron MTWRF 20:00:00`).
* **The IBKR budget counts what IBKR really receives** (owner 2026-12-01: "we're reaching our limits consistently"). Every option chain counted as one request even when the feed answered it from its cache, so the main account's 20-name watchlist alone used 40 of 50 and the scanner was held to Yahoo while IBKR had received about 10 of its 60. Now the tiers are checked against the feed's real historical count, cached answers are never held, daily bars are kept for the whole session (refreshed every 2 hours while open, once after each close) and on disk across restarts, and the Desk's Data feed panel shows "IBKR history requests in the last 10 min: N of 60".
* **A failed lane entry is retried, not dropped** (errorfix 2026-11-30, owner: "Still so many errors"): swing bars and flow sightings were marked done before the entry was tried, so one chain timeout or unverified quote silenced `swing-options-aggr` and `flow-options`. Now only a signal-free bar or an opened trade finishes one; capped flow sightings wait for the next check.
* **A quiet check no longer erases the lane check that explains a quiet lane** (errorfix 2026-11-30): swing lanes decide once per daily bar, so the hourly checks after the decision overwrote its skips and errors with an empty "last check" (`swing-options-aggr`, 5 quiet sessions, showed nothing). Each lane now also keeps `last_tried` (the last check that opened, closed, skipped or failed something), shown on the Options page and in `/api/optlanes`. Still open: per-session skip history (see the open question below).
* **A trade in today's session clears the no-trade alarm at once** (errorfix 2026-11-30, owner in conversation: "Errors are still there"): lanes that traded in the morning still read "10+" because only completed sessions were checked for entries.
* **No-trade alarm counts only sessions a trader existed for** (errorfix 2026-11-30): the main account (new epoch after the Nov 27 close) and the $1,000 account (added Nov 28) read "10+ sessions quiet" with no session behind them. `quietday` now starts the main account's count at its epoch and the $1,000 account's at its first session; the platform-wide streak is sessions with no entry by anything switched on.
* **Open question (owner/agent):** `shortterm-options-base` has 0 trades ever while `frozen-baseline-options`, with identical settings, made 13 since Nov 23. Base runs first in each pass; suspected: IBKR's per-contract verification refusing the first request for a contract and accepting later ones. Unconfirmed: lane skips are kept for the last check only. Next step: keep each lane's skip reasons per session. Update 2026-11-30 17:20 UTC: base opened its first trade (SPY, 17:07 UTC), so it is not blocked outright; the gap with the frozen lane is still unexplained.

* **FL1 registered** (owner 2026-11-30): pass test for the `flow-options` lane, written before its first trade. The lane had made 0 trades because the scanner's first real unusual sightings are from Nov 27 and the lane needs the next day's open interest, so its first possible entries are the Nov 30 open.

* **Outcome scoring fixed** (owner 2026-11-30): `journal.forward_return` and `signals.study_signal` re-checked recorded snapshots against the cycle START time, so a download that finished >5 s later read as "ahead of the clock" and the outcome was UNOBSERVABLE (about 90% of 4h and 24h outcomes). Now judged at the snapshot's own time when within one cycle (`read_moment`). Agent weights had not moved since Nov 12 because of this.

* **Fees on every simulated trade** (owner 2026-11-30): `fees.py` (IBKR Pro Tiered options incl. the $1 order minimum, OCC, CAT, highest ORF, SEC/TAF on sells; IBKR Pro Fixed shares). Applied to the main account (sim broker cash and closed-trade P&L), every option lane (incl. 10x challenge and $1,000 account) and both share lanes. Next: compare with what the IBKR paper mirror actually charged.

* **No-trade alarm** (owner 2026-11-30): `quietday.py`, `GET /api/quiet`, NO_TRADES / NO_TRADES_ANYWHERE items on `/api/errors` and as ACTION lines on the Desk. Short-term lanes and the main account alert after 1 quiet session, swing and flow after 3.

* 2026-11-29: display-only "effective positions" (challenge 11): `/api/exposure` counts open option trades as independent bets, merging the alerter's SPY/QQQ/IWM and growth/tech baskets by direction; Desk exposure line says so when baskets are shared. No limit added (a basket cap needs the owner).

* 2026-11-28 (owner request): the $1,000 account lane (`small_account.py`, lane `small-account-1k`): the aggressive
  short-term rule with tier 1 limits (10% of equity per trade, 25% open, contracts of $1.00 or less, settled cash only,
  10% daily brake, never restarted). `GET /api/small-account`; shows on the Trades and Lanes pages with a $1,000 balance. #122.

* 2026-11-28 (daily challenger) UX-12: `/api/not-taken` and the Trades page strip, entries looked at and not taken by reason (display only). Weekend scan rewrote `docs/MONDAY_PLAN.md`. New: UX-13 (list the skipped ideas by name).

* 2026-11-28: one platform budget for IBKR bar-costing requests (27 of the service's 30 per 10 minutes) with priority:
  the main account may use all of it, lanes and previews 21, research (scanner, Lab) 12. Held requests are not sent and
  use the research fallback. Measured before (#109): scanner 45 of about 104 per 10 minutes.

* 2026-11-27: platform share of IBKR 5-minute bars: measured on the Mac (#109) as most of the platform's bar
  requests (19 of 27 in the first minutes; about 75 per 10 minutes against a 30-per-10-minute budget for all consumers).
  Each name is now fetched once per completed bar, inside 12 new fetches per 10 minutes; the short-term lane's six
  names come first, others use the research fallback when the share is full. Next: re-measure; chains (`snapshot`)
  still each cost a daily-bar request on a service cache miss.
- 2026-11-27: option lanes verify the one picked contract with IBKR before any fill (entries and exits).

* 2026-11-27: error explainer (owner request): `errorhelp.py` gives each cycle and lane error a cause, a fix, who acts
  (wait / you / agent / Alerter / decision) and cycles in a row; the Desk Act card shows it, `GET /api/errors` returns
  cycle, lane and IBKR-mirror errors explained for the scheduled error check. IBKR service refusals now keep their
  status and reason (`HTTP 503 SNAPSHOT_DEADLINE`, not a bare `HTTPError`), and the fallback remembers per symbol why a
  chain left IBKR. Display only.

* 2026-11-27: next-session plan (Desk card, API): what the swing lanes would buy and sell at the next open, built after each close (`nextsession.py`).

* 2026-11-27 (challenger): UX-11 in part. `/api/regime.held_back` and a Desk sentence count regime-held entries over 24 h as "at least" N. New item: UX-12, a "not taken" strip on the Trades page (regime holds, `NOTHING_AFFORDABLE_WITHIN_SIZE_CAP` on the $1,000 account). PR below.
* 2026-11-27: Paper account sized like the planned live account (owner decision: "Yes please" to a $1,000 paper account with sizing that can buy a contract). `account.py`: `OPTPLAT_PAPER_START_CASH` starts a new paper account (epoch) at that size; the account, reports and equity curve count only orders since the start, earlier orders stay in the database and the export, and old open positions are counted and not carried over. `OPTPLAT_MAX_POSITION_PCT` / `OPTPLAT_MAX_TOTAL_PREMIUM_PCT` are owner-set limits read from config.env; code defaults unchanged. Finding on demo data: at $1,000 with 35% per order the baseline strategy can afford nothing (its SPY picks cost $1,700-2,800 a contract).
* 2026-11-27: Top bar navigation (owner: "nav bar is kinda off", chose the agent's recommendation): one sticky bar replaces the side rail and the separate status strip. The four daily pages are tabs with live status (Desk needs-you count, Trades open count, Lanes ready count, System dot when the loop is stopped or stalled with automation on, or the kill switch is on); Research and Market are menus whose entries say what each page is for; the safety line "Paper only. No live orders exist in this app." stays under the name. On phones the four tabs become a bottom bar. Pages get the rail's width back.
* 2026-11-27: System controls and IBKR fills (owner request, UX proposal 3 of 3): kill switch and loop buttons say what pressing them does and are enabled only when they apply; settings split into "Changes what gets traded" and "Research only", with an unsaved-changes marker, and the periodic refresh no longer overwrites unsaved edits; Orders shows IBKR paper fill and the gap against the simulated fill, with a one-line mirror summary (`GET /api/mirror`, read-only, the #81 report); readiness check 6 now reads it (waits until 30 paired fills, then IBKR must be no worse at the median); the "Broker connection" guardrail says whether the IBKR paper mirror is on instead of "Read-only".
* 2026-11-27: Lanes decision readiness (owner request, UX proposal 2 of 3): the Lanes board is now a table of the six checks from the owner's reading guide (real data, 30+ closed on 30+ entry days, beats the baseline per trade after costs, pre-registered, older and newer halves agree, IBKR fills match), each pass / fail / waiting / does-not-apply, with the distance to the next evidence level. A lane is ready only when every applicable check passes; a ready lane adds a Needs-you line on the Desk. `/api/alltrades` sources carry their registered hypothesis (SW1, ST1). Display only: nothing promotes or switches off a lane. Check 6 waits until the mirror report is on the dashboard (3 of 3).
* 2026-11-27: Decision-first Desk (owner request, UX proposal 1 of 3): evidence before money (hero shows closed trades against 30 with the Too early / Directional / Counts bar; P&L sits under it with its sample), "Can I decide yet?" replaces "Result vs baseline" in the band, fix buttons on "Needs you" (Start loop, Turn on market-hours check; nothing that loosens), one attention count, Activity shows rank instead of a bare score and flags trades the committee would have refused (engine journals `rank`, `of`, `committee` on the entry line, display only), lane cards lead with evidence, GEX / flow / candidates moved to Market, nav grouped Daily / Research / Market. Next: Lanes decision-readiness row (2 of 3), System controls and IBKR fill columns (3 of 3).
* 2026-11-27: robustness beside every registered pass rule (`robustness.py`, from BijectiveLabs' falsification chain):
  an interval resampled by whole days and the mean in three consecutive blocks of days, on SW1/ST1, entry hypotheses and
  exit-rule comparisons. Warns, never changes a verdict. Next: show the warning on the Lab page (display only).

* 2026-11-27: IBKR first, Yahoo only where IBKR has no research data (owner decision): `fallback_data.py`, on by default
  with `OPTPLAT_DATA=ibkr` (`OPTPLAT_DATA_FALLBACK=none` turns it off). Order quotes stay IBKR-only; option lanes refuse
  `yahoo-fallback` chains. Cboe as a second source was dropped: its data file returns a Cloudflare block to programs.
* 2026-11-27: IBKR paper vs simulated fill report (`python -m optplat.mirror_report --db <path>`, read-only), and the mirror
  reads back still-working IBKR orders while idle so later fills are audited (`ibkr_mirror_status`). Status-doc next step 2.

* 2026-11-26: IBKR paper orders (owner decision, CLAUDE.md rule 1 amended): `broker/ibkr.py` implemented and passing the conformance suite on a fake IB; `MirroredSimBroker` copies main-account orders to IBKR paper behind `OPTPLAT_IBKR_MIRROR=1` (default off). Not yet run against a real paper account.

* 2026-11-26: registered SW1 (swing lane vs SPY) and ST1 (short-term lane vs zero) with pass criteria in code (`lane_hypotheses.py`), on the owner's instruction with criteria delegated to the agent. Confirmatory trades start 2026-11-27. Next: show their status (COLLECTING n/60, n/100) on the Lab page; display only.
* 2026-11-27: Desk line for open option greeks (net delta, theta per day, vega per vol point), `GET /api/exposure`, display only, entry-time spot and IV. Next candidates: refresh spot and IV from the lane marks; use IBKR model greeks once the owner's feed exists; any delta or theta rule needs the owner.
* 2026-11-26: Desk regime line (UX-9): `GET /api/regime` and a one-line Desk reading of the market-regime guard (blocked puts/calls and the rule, "unknown" and "off" never shown as all-clear, fictional data labelled). Display only. Next candidates: challenge 11 "effective positions" count (display only); challenges 12 and 11's cap need the owner.

* Shared read-only IBKR data consumer (owner priority, 2026-11-26): opt-in
  `OPTPLAT_DATA=ibkr` reads the authenticated localhost service maintained in
  Options Alerter. Preserves unverified BBO times and vetoes fills in both risk
  paths and experimental options lanes. No TWS order adapter implemented;
  deployment awaits human review/merge. See `docs/IBKR_DATA.md`.

* 2026-11-25: paper balance says when positions are carried at cost (no bid): `Account.carried_at_cost`, Desk "(estimate)" label (challenge 10 / UX-10). Next candidates: UX-9 current-regime line on the Desk; challenge 12 needs the owner.

* 2026-11-23: UX-7 follow-up / challenge 10: the Desk "All accounts" table and the Trades sources table now say "partial, N unmarked" when an open trade has no bid (`open_complete`, `open_unmarked` in `/api/alltrades`; number unchanged). Still unchecked: Desk KPI cards, Orders page, Desk paper equity. New: UX-8 (browser check of the new label).

* 2026-11-21: challenge 9, pinned the exit rules saved at entry for open option-lane trades (3 tests in `tests/test_optionlanes.py`). Follow-up: save `expiry_near` days, `FLAT_BY` and the trend rule per trade (owner may decide).

* 2026-11-20: UX-5 Desk feed filter ("Orders placed (paper)", "Blocked or skipped", "Opinions only", "Other"). New: challenge 9 (do open lane trades keep entry-time exit rules?).

* "Taken or skipped, and why" feed on the Desk (UX-4, 2026-11-19): `decisionVerdict`/`decisionTally` in `app.js`, one plain verdict per journal line, unknown shown as Other; node-harness test in `tests/test_api_engine.py`. UX-5 logged in `docs/CHALLENGES.md`.
* Research progress panel on the Desk page (UX-1, 2026-11-18): gate progress, independent sample and export caveat from `/api/shadow`; `tests/test_api_engine.py`. New UX items UX-3, UX-4 are in `docs/CHALLENGES.md`.
* Shadow book, first slice (evolution plan Phase 1.1): `shadow.py`, tables `shadow_follows`/`shadow_points`, hooked into the scan after the tracker, `/api/shadow` gate progress, tables added to the export allow-list. Follows up to 6 liquid contracts per underlying per day with features at entry, then records the bid path (every scan for 10 trading days, daily to 30). Research only.
* Nightly secret-free paper-data export (`export.py`, `deploy/export_push.sh`, a third LaunchAgent in `install_mac.sh`): allow-listed tables, redaction, read-only, pushes only to a repository confirmed private. Needs the owner to create the private repository and set `OPTPLAT_EXPORT_REPO`.
* Refresh-to-update (owner request 2026-11-16): `deploy.py` build id on `/api/health`, token-protected `/api/deployment/check-on-refresh`, `deploy/` installer and fast-forward-only updater for the `stable` branch, `promote-stable.yml`, dashboard reload on a new build. See `docs/DEPLOYMENT.md`. Reaches the Mac only after integration is merged to `main`; untested on macOS.
* Tracker 30 trading day marks: `HORIZONS` is now (1, 3, 7, 30) and the watch window is 50 calendar days so a flag stays watched until its 30 day mark; Tracker page shows the new horizon. Display and research only.
* Signal provenance doc (challenge 5): `docs/SIGNALS.md` lists each signal, label and post-mortem tag with origin, status and caveat; a test fails if it drifts from `SIGNAL_NAMES`, `VALIDATED_SIGNALS` or `postmortem.CAUSES`.
* Frozen baseline lane (challenge 3): `frozen-baseline-options`, a literal copy of the first short-term rule, settings pinned by `FROZEN_FINGERPRINT` and a test. Simulated only.
* Trades, tracker, rotation, research and desk (owner request 2026-11-13): readable contract names, `/api/alltrades` and the unified Trades
  page, `tracker.py` with a Tracker page, the tighten-only `flow` agent, `rotation.py`, `learning.py` and the Research summary, sector
  presets for the watchlist, and a redesigned Desk.
* 10x challenge account (owner request 2026-11-13): `challenge.py`, restartable, critic on every trade, attempt history, dashboard panel.
* Alerter comparison (owner request 2026-11-12): `docs/COMPARISON_ALERTER.md`, liquidity tiers and exit stress in post-mortems
  (`liquidity.py`), and `docs/CHALLENGES.md` as the log for the daily challenger agent. Open challenges are listed there.
* Options-first research (owner request 2026-11-12): scanner v2 (200-name sector-mapped universe, very-low-open-interest rule,
  weekly expirations, last-trade buy/sell inference, next-day open-interest confirmation with a day-by-day memory), sector
  heat map and sentiment, five simulated option lanes (short-term base and aggressive, swing base and aggressive, unusual
  flow that stuck) beside the share lanes as benchmarks, automatic post-mortems with a digest, per-sector caps. Options
  page on the dashboard. Research only: no orders, `RiskPolicy` untouched.
* Swing research lane: pullback-in-uptrend on daily bars, simulated share trades, own stops, earnings-aware, off by default.
* Short-term research lane: EMA9/VWAP on 5-minute bars, simulated share trades in a separate ledger, off by default.
* Dashboard v2: six pages, trade blotter with per-trade files (reasoning, agent votes, exit, audit trail), market scan
  views, agent record, phone layout. No PR chores.
* Run 25: glance warns that no daily loss halt exists when auto entries are on (item 3 itself still open).

* Last-trade age on Top candidates (run 23, display only; a staleness *filter* would be an owner strategy decision).
* Glance line "Coming up" from the clock's holiday/early-close table (run 22, challenge 21); display only. Earnings/Fed events still blocked on an event source.

* Glance line "Strategy in use" (run 21, challenge 20); display only. Per-strategy results still need the strategy recorded on each order.

* Multiple-testing note in `/api/results` and the dashboard (challenge 3, run 20); per-strategy split still open: record the strategy on each order.

* `FlowFollowStrategy` (`flow-otm`, `flow-near`) selectable with `OPTPLAT_STRATEGY`; default unchanged (owner request, challenge 18).

* Unusual-turnover radar `flow.py` with dashboard panel (owner examples, challenge 17); display only.

* Size-vs-liquidity note per entry (`size_vs_liquidity`, run 18, challenge 16); display only, nothing blocked.

* Fee headroom (`breakeven_fee_per_contract_usd`, `contracts_closed`) in `/api/results` and a Results row (run 17, challenge 15); display only, no fee assumed.

* Promotion-readiness block (`promotion`: never recommended, evidence-missing list) in `/api/results` and a Results row (run 16, challenge 14); display only.

* Exit plan on open positions: `exit_plan` levels in `/api/engine/status.exit_plans` and dashboard columns plus an exits ON/OFF note (run 15, challenge 13); display only.

* Cumulative closed P&L (last 20 trades) and longest losing streak in `/api/results` and the Results panel (run 13); still no chart or open-mark curve.

* Runner health server-side: `Runner.status()` reports last success/failure, failure streak, seconds since success and `stalled`; glance uses it (2026-11-16, run 12).

* Glance strip states market open/closed, warns when the market-hours check is off and when a running loop looks stalled (client-side; server-side runner health, item 4, still open).

* Candidates show volume/open interest ("not reported" when null); skip reasons separate unreported from low liquidity data; display only.

* Dashboard "At a glance" strip (safety, activity, what needs the owner) built from existing API data; tested under node.

* Modeled net GEX: `optplat/gex.py`, cycle report `gex`, dashboard panel with assumption label; display only.

* Top candidates: cycle report `candidates` (top 3 per symbol, best 10) and a dashboard panel; display only.

* Rolling outcome tally (last 50 cycles) in engine status and the Decisions panel (run 14, challenge 12).

* Dashboard Results panel (`/api/results` shown with sample-size verdict, split-half, unrealized n/a handling; textContent only).

* Split-half stability check in `/api/results` (`split_half_check`): earlier vs later half of closed trades, withheld below the sample gate. Not an out-of-sample test.

* Open-position marks in `/api/results` (`summarize_open_positions`): bid-based, verified and fresh quotes only, null total if any position is unmarkable.

* Closed-trade summary (`closed_trades.py`, renamed from main's `evaluation.py` when merged with the strategy-evaluation module, `GET /api/results`): sample-size gate, null win rate for zero trades, best-trade concentration, closed-only drawdown, limitations list. Partial progress on item 2 (no out-of-sample split or baseline comparison yet).

* Foundation: models, fail-closed risk engine, order state machine with reconcile, broker contract,
  simulated broker, conformance tests, token-protected API.
* MVP: sell-to-close, exit policy, demo/static/Yahoo data providers, baseline strategy, market
  clock, trading engine + runner, same-underlying concentration limit, re-entry cooldown, dashboard.
* Quote and snapshot recorder: every snapshot the engine sees is stored (labelled real or fictional,
  with source and time), retention setting, hourly prune, dashboard count.
* Replay provider: `ReplayDataProvider` (no look-ahead), `ReplayClock`, `run_replay` drives the real
  engine over recorded snapshots in a throwaway store; reproducible via `ReplayResult.fingerprint()`.
* Strategy evaluation report: `evaluate()` / `python -m optplat.evaluate`; in-sample vs out-of-sample
  segments, drawdown, do-nothing and buy-and-hold context, MEASURED only above minimum trade counts.
* Data-quality gate (roadmap step 1): `dataquality.py` drops crossed, zero-ask, non-finite, expired and
  duplicate rows, rejects stale/future/bad-price snapshots, flags frozen feeds, logs every issue.
* Decision journal (roadmap step 2): append-only record of every entry, exit and rejected/not-chosen
  candidate with rationale, provenance and assumptions; forward outcomes of candidates from recorded
  snapshots (UNOBSERVABLE rather than guessed); `/api/journal`, `/api/journal/summary`, dashboard panel.
* Champion/challenger (roadmap step 3): `research.py`; frozen baseline by fingerprint, append-only
  hashed pre-registered hypotheses, criteria floors, confirmatory runs on post-registration data only,
  one final verdict, `python -m optplat.research register|evaluate|list`.
* Options signals (roadmap step 4): `signals.py` volume/OI and unusual-activity flags, call/put ratios,
  liquidity tiers, coverage, partial-chain GEX with stated assumptions; all UNVALIDATED, a strategy
  cannot use one until the owner adds it to `VALIDATED_SIGNALS`; `study_signal` and
  `python -m optplat.signals scan|study`; `/api/signals/{symbol}`.
* Runner health: seconds since last good cycle and a stalled flag (3x interval) on `/api/health`
  (no error text) and `/api/engine/status` (with error); dashboard shows LOOP STALLED.
* Dashboard question audit (roadmap step 5): every panel states the trading question it answers (a test
  fails on a section without one); a "can I trust this right now" panel replaces three plumbing lines;
  equity/drawdown curve recorded per cycle while trading is allowed (kept apart for fictional vs real data),
  with a sample-size notice against the 30-trade minimum; positions show exit levels and days to expiry;
  experiments panel reads pre-registered hypotheses; duplicated per-cycle table removed.
* Weekly research report (roadmap step 6): `weekly.py`, `python -m optplat.weekly`; read-only, rule-based
  summary of data health, paper results, decisions, forward outcomes and experiments, plus questions worth
  a pre-registered test (data reliability, a dominant risk rejection, ranking vs passed-over candidates),
  each with its evidence and sample-size caveat. It registers nothing and never proposes loosening a limit.
* Agent committee (owner direction 2026-11-11: experimental, adaptive, no promotion step): `agents.py`
  (technical, volatility, options-sentiment, execution, exposure, skeptic), `committee.py` (decision, sizing,
  learning, scorecard, lessons), `committee_mode` off/shadow/active, `/api/committee`, dashboard panel.
  Weights and trust are refit from 4 h outcomes of every journaled vote, including rejected candidates, and
  every change is logged in `agent_weights`. Bounds: it can refuse or take less than the engine cap, never more.
* Event and earnings agent: `events.py` (FOMC decision days from the Fed's published calendar, earnings from
  Yahoo's unofficial calendar, unknown is never treated as safe) and the `events` gate in the committee: unknown
  earnings for a single stock is a hard veto, earnings within 5 days is a learnable veto, later earnings and
  an FOMC decision tomorrow weigh against; the skeptic now reports which calendar gaps remain.
* Scanner and trade ledger: `scanner.py` (most-active names, unusual option activity, fixed universe),
  `trades.py` (entries matched to exits with reasoning), `/api/scan`, `/api/trades`.
* Lane summaries show realized P&L at the bid and under the stressed exit side by side, over the same trades (challenge 4).
* Tracker splits flagged contracts by size of open interest (challenge 7), display-only.
* GEX display upgrade (challenge 2): `signals.gex` now also returns a sign-free gross figure, both dealer-sign conventions as exact mirrors, a zero-gamma spot found by revaluing the chain, and skip reasons (implausible IV, far from spot). Still UNVALIDATED; nothing reads it.
* Quote and snapshot recorder (branch `agent/2026-11-10-quote-recorder`): every `MarketSnapshot` and
  held-position quote the engine sees is stored in SQLite (`market_snapshots`, `market_quotes`) with
  recorded-at time, provider `as_of`, source, verified flag and fictional flag. `record_market_data`
  (default on) and `record_retention_days` (default 90, 0 = forever) are engine config.
* Fill-model label on `/api/results` and the Results panel (run 11, challenge 7/9); no equity curve yet.

* Glance line "Worst case today" (open premium as % of equity), display only (challenge 19).

* Glance list sorted most-urgent-first with action/note/ok counts, frontend only (run 24, challenge 23).

## 2026-11-22 (daily challenger)

* Done: challenge 10 for lane and trade summaries (partial open P&L is flagged, not silently summed).
* New: challenge 11, a display-only "effective positions" count for correlated baskets (SPY/QQQ/IWM). Any cap needs the owner. Check Desk equity and the Orders page for the same partial-sum gap.

* DONE 2026-11-30 (UX-13, half): `/api/not-taken` returns the newest skipped ideas (`items`) and the Trades strip lists them. Open: per-reason filter chips; UX-14 (join skipped ideas to later marks); owner decision whether lanes should de-risk after an adverse holdout like the alerter's `agent_paper_policy.py`.
