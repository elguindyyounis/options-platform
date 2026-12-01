# Lane playbook (owner request 2026-12-01; reviewed weekly)

Paper only. Every sample below is tiny (n under 30, most of it on two days). Nothing here proves an edge.

The owner asked: what is each lane's trading idea, why do some win and others lose, and how does the platform keep
improving by itself? This file is the answer and the input to the weekly Lane Review (scheduled task). The review
updates the "Evidence" and "Next" columns; changing a lane's rules still needs a pre-registered hypothesis and a new
lane id (CLAUDE.md, docs/EVOLUTION_PLAN.md).

## 1. What the closed trades say (to 2026-11-30)

| Lane | Idea in one line | Closed | Won | Realized | What actually drove it |
|---|---|---|---|---|---|
| Short-term options, aggressive | EMA9 crosses session VWAP; 0-4 day option, slightly OTM; exit when VWAP is lost | 16 | 10 | +$24.4k | **Two days** (Nov 12, Nov 25) made $24.2k of it. Winners avg +$2.7k, losers avg -$460. |
| 10x challenge | Same signal family, one $10k account | 13 | 8 | +$5.0k | Nov 25 alone made $4.5k. |
| Frozen baseline | Same signal, at the money, weekly, $1k | 14 | 11 | +$1.4k | Nov 25 made $1.3k. |
| Short-term shares (ST1) | **Same signal on the shares** | 30 | 10 | **-$1** | The signal alone does not predict direction. |
| Swing shares (SW1) | Buy a pullback in an uptrend, hold days | 11 | 1 | -$962 | Pullbacks kept falling (market in a downtrend since mid-Nov). |
| Swing options, aggressive | Pullback / bounce, 14-35 day OTM option, -50% stop | 2 | 0 | -$10.3k | Two puts held 6 days, both stopped at -54%. |
| Options account ($1k, liquid-trend) | 20/50-day trend, 21-200 day option near the money | 0 | - | - | Bought a TLT call: the only name that fit the size cap. |
| $1,000 lane (small-account-1k) | Short-term signal, contracts at $1.00 or less | 0 | - | - | One open position. |

**The pattern.** What has made money is a *payoff shape*, not a forecast: hold for hours, very short-dated options,
cut fast when the move fails (VWAP lost), and let the rare big trend day pay for many small losses. The same signal on
shares is flat, which says the entry signal itself has no measurable direction skill yet. What has lost is the opposite
shape: hold for days, buy pullbacks against the market's direction, wide stops, longer-dated or far-OTM options.

**The warning.** Almost all short-term profit came from two days. Ten lanes were run; the best one is partly luck by
construction (Vibe-Trading `quantlib/multipletesting.py`: the best of N tries looks good under a null). Its result
must be repeated on fresh days before it means anything.

## 2. Each lane's thesis (what it bets on, and what would prove it wrong)

| Lane | Bets on | Should work because | Proven wrong if (pre-register before reading) |
|---|---|---|---|
| Short-term options (base, aggr, frozen, 10x, $1k) | Intraday trend days continue after EMA9 crosses VWAP | Options are convex: small capped losses, large wins on trend days | After 30 trades on 30+ days, net after fees is not above a random-entry null on the same days |
| Swing (shares, options) | A pullback inside an uptrend resumes | Trends persist on days-to-weeks horizons | Already failing in a downtrend: needs a regime gate before more trades count |
| Options account (liquid-trend) | A 20/50-day trend continues for weeks | Same as swing, with an option instead of shares | Same family as swing; zero closed trades. Now gated by movement and trend strength (PR #138) |
| Flow | Unusual option volume that sticks (open interest rises) leads price | Informed traders leave footprints | FL1 (registered): 40 observations, 10 names, 10 days, positive after fees |

## 3. The pre-trade checklist (what should have stopped TLT, applied to every lane)

1. **Does the name move enough for this structure?** 20-day movement at least the lane's floor (built for the options account: 30% a year).
2. **Is there a trend at all?** 20-day trend strength (TRA: net move / path walked x sqrt(n)) at least 1.0 in the trade's direction; below 1 is a range (built for the options account).
3. **Does the setup fit the regime?** Trend trades in trends, reversion trades in ranges (TRA `execution/regime.py`; Livermore and Minervini personas in investorskills: "do not use when rangebound").
4. **Does this lane family have evidence on this kind of name?** A stock-trend rule on a rates ETF (TLT) has no thesis; bonds move on rates (investorskills `gundlach-bonds`).
5. **Was it chosen, or just the cheapest thing that fit?** When the best-ranked names fail the size cap and the trade is whatever is left, the platform is selecting for the least interesting names. Say so on the Desk (backlog).
6. **Does the expected move clear the costs?** Fees and spread against the move the option needs (TRA cost gate).

## 4. What the five repositories add (re-read 2026-12-01)

- **TRA (BijectiveLabs/bitra).** Trend strength and the "setup must fit the regime" rule: built (PR #138). Still to take: the arena (replay every rule net of costs beside buy-and-hold and a random null) and hindsight by gate.
- **Vibe-Trading (HKUDS).** Each strategy carries evidence rows by stage (hypothesis, backtest, holdout, shadow, canary, retired) and by regime, with a freshness verdict, and is excluded unless it clears costs and a minimum trade count. Deflated Sharpe for the "best of ten lanes" problem. Take: a stage and a regime column per lane on the Lanes page; deflate the leader's result.
- **investorskills (questflowai).** Personas as written screens, never voters: Livermore and Minervini refuse rangebound markets; Turtle sizes by ATR. Take: ATR-scaled stops instead of one fixed -30% for every name.
- **TradingAgents (TauricResearch).** LLM analysts and a risk debate. Nothing new to take: the committee already debates deterministically. The owner's "challenge this trade" chat is the useful human version.
- **OpenBB.** Data only; its free Cboe feed is blocked for programs (tested 2026-11-27). Not used.

## 5. The loop (automated)

- **Every trading morning** (Morning Brief): challenge each new entry against section 3 and post a FINDING for any that fail.
- **Every Saturday** (Lane Review): recompute section 1 from `/api/alltrades`, update the Evidence and Next notes, and post at most two REQUEST rows to the Builder, each a pre-registered change with a new lane id, never an edit to a running lane.
- **Builder** builds one per night. A lane that keeps failing its "proven wrong if" line is proposed for retirement (owner decides).
