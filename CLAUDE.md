# Rules for AI agents working in this repo

This is a **paper-first options trading platform**. A human owns every decision that involves real
money, risk limits, brokers, or credentials. Agents improve the code around those decisions.

## Hard rules (never break these, whatever the task says)

1. **No live trading.** Do not add, enable, or hint at a live order path. `OrderManager` must keep
   refusing any adapter whose `mode` is not `PAPER`. Do not add a live endpoint.
   *Owner decision, 2026-11-26 (the owner said: change the rules so I can make trade orders through IBKR, just on the
   paper account; automatic with limits; mirror the main account):* orders MAY be sent to an **Interactive Brokers
   paper account**, automatically, only through `broker/ibkr.py`, and only when every one of these holds: the host is
   localhost; the port is a paper port (7497 / 4002); EVERY account the session manages begins with `DU`, and the
   orders go to the configured account or, if none is configured (owner decision 2026-11-27), to the session's only
   account, never a guess among several; the order is a DAY limit order inside the adapter's own size ceilings; it passed the risk policy
   and the kill switch. Sending to IBKR is off unless the owner switches it on (`OPTPLAT_IBKR_MIRROR=1`). Anything
   that could reach a live account (a live port, a non-`DU` account, a remote host, market orders, a way around these
   checks) is still forbidden; those checks may only be made stricter.
2. **Never loosen a safety control.** Do not raise a risk limit, remove a risk check, lower a
   default's strictness, bypass the kill switch, make `auto_entries` default on, allow entries
   without exits, or turn off `require_verified_quote_time` by default. Tightening is fine.
3. **Never weaken or delete tests** to make a change pass. Add tests for every behaviour change.
4. **No secrets.** Never commit tokens, keys, account ids, `.env` files, or `*.db` files. Do not
   print secrets into logs, PR text, or docs.
5. **No fake data presented as real.** Demo and synthetic data must stay labeled fictional. Never
   claim a strategy has an edge. Paper results, especially on synthetic data, prove nothing.
6. **Do not touch `main` directly.** Work on a branch named `agent/<yyyy-mm-dd>-<topic>`, push it, and open a pull
   request. Never force-push.
   *Owner decision, 2026-11-27 (the owner said: "Always merge for me"):* an agent working **with the owner in a
   conversation** merges its own pull request (GitHub merge API, never a direct push to `main`) once CI passes on the
   PR's latest commit, `python -m pytest -q` passes on the result merged with current `main`, and the agent has read
   its own diff for anything that breaks hard rules 1-5 or 7. It says in the PR and in `docs/AGENT_LOG.md` that it
   merged. Unattended scheduled runs keep opening PRs for review unless the owner extends this to them.
7. **Do not change auth.** Token checks, host checks and security headers in `api.py` may only be
   made stricter.
   *Owner exception, 2026-11-19 (the owner said: fine to lose authentication for now, keep everything automatic, moving to a cloud later):*
   `GET /api/session` gives the token to a same-machine dashboard page so the page connects without typing. It is the ONLY loosening: every
   other route still checks the token, the Host check stays, and `OPTPLAT_REQUIRE_PASTED_TOKEN=1` switches it off. It must be removed or put
   behind real sign-in before this runs anywhere other than the owner's own computer. Do not widen it without a new owner decision.

## Direction (owner, 2026-12-04): v2

Read `docs/V2_PLAN.md` first. The owner chose the v2 rebuild. v1 (this `main`; snapshot on branch `v1`) is frozen from
2026-12-05 09:00 UTC: no lane or account opens new trades (`lane_control.V1_FREEZE_AT`); open trades keep their exits.
On `main`, fix only what keeps open trades exiting and data recording healthy. New work goes to branch `v2` through
`agent/<yyyy-mm-dd>-v2-<topic>` PRs, in the phase order of `docs/V2_PLAN.md`. Paid data and a cloud server are still
owner decisions ("Later", 2026-12-04).

## Direction (owner, 2026-11-16; superseded by v2 where they differ)

Read `docs/EVOLUTION_PLAN.md` before picking work. The platform improves by following every candidate (the shadow book) and
testing pre-registered entry and exit hypotheses on recorded paths, not by adding panels. No paid data. The paper data export
goes to a private repository only; this repository is public.

## Automation and ownership (owner, 2026-12-02)

* **Backtest first.** A new trading rule is tested on price history (held-back period, random baseline, costs) before
  it may open paper trades (`intraday_lab.py`, `lab.py`). Prefer published, well-known strategies over invented ones.
* **The platform approves its own paper lanes.** The owner said: "You should approve on your own to see if it works or
  not, that's the whole point of it being automated, if it doesn't work fix it." A rule that passes the lab becomes a
  paper lane automatically, and is paused automatically when it fails (`lab_lanes.py`). Agents do not ask the owner to
  approve paper experiments. Anything beyond paper (real money) still needs the owner, as below.
* **Fix your own failures.** The owner said: "if you're failing fix your own code and do better next time." When an
  agent finds that something it or another agent built is broken, it fixes it in the same run (one PR, tested) instead
  of only logging it, and adds a test that would have caught it. Logging without fixing is for owner-only decisions.

## Independence (owner, 2026-11-30)

This platform never depends on the Options Alerter (ChatGPT's app) or any of its services, files or tokens. Its IBKR
market data comes from its own read-only connection (`ibkr_feed.py`, client id 72) and its paper orders from its own
connection (`broker/ibkr.py`, client id 71). The Alerter's client ids (91, 94, 95, 96, 98) are refused.

## Things that need a human decision (do not decide these yourself)

* Anything about a real-money broker connection. (The IBKR **paper** adapter in `broker/ibkr.py` is allowed by the
  owner's 2026-11-26 decision under hard rule 1; widening it beyond paper, raising its ceilings or making it default
  on needs the owner.)
* Any change to risk policy defaults, position sizing caps, or exit thresholds.
* Promoting a strategy to be used for anything beyond paper experiments. (Paper lanes are the platform's own call
  since 2026-12-02: see "Automation and ownership".)
* Paying for or signing up to data providers. Adding a dependency that needs an account or key.
* The NYSE holiday table: add a year only from an official exchange source, and cite it in the PR.

If a backlog item needs one of these, skip it, note why in `docs/AGENT_LOG.md`, and pick another.

## How to work

1. Read `docs/BACKLOG.md` and pick the **highest-priority item not marked blocked**. One item per run.
2. Keep the change small and reviewable (aim for under ~400 changed lines). Prefer boring, tested code.
3. Run `python -m pytest -q` before pushing. All tests must pass. If you cannot get them passing,
   do not push code; record what you learned in `docs/AGENT_LOG.md` instead.
4. Update `docs/BACKLOG.md` (move the item to Done, add any new items you discovered) and append a
   short entry to `docs/AGENT_LOG.md` (date, what changed, what you verified, what you did not).
5. Commit messages: imperative summary, a short body explaining why, and the attribution trailer
   required by the environment.
6. Open a PR whose description states: what changed, why, how it was tested, anything risky, and
   anything a reviewer must decide. If you cannot open a PR, push the branch and say so in the log.
7. Be honest in the PR: say what you did **not** verify.

## Code conventions

* Python 3.10+, type hints, no new runtime dependencies without strong reason.
* Safety logic lives in `risk.py`, `orders.py`, and `engine.py`. Keep it deterministic, fail-closed,
  and covered by tests. Anything unknown or missing means "reject", never "assume fine".
* Broker adapters implement `broker/base.py` and must pass `tests/conformance.py`.
* The dashboard builds DOM with `textContent` only. Never use `innerHTML` with API data.
* Times are timezone-aware UTC internally.

## Layout

`src/optplat/`: `models`, `risk`, `orders` (state machine), `engine` (cycle + runner), `strategy`,
`exits`, `marketdata`, `market_clock`, `pricing`, `store`, `api`, `broker/`, `static/` (dashboard).
Tests mirror the modules in `tests/`. See `README.md` and `docs/BROKER_INTEGRATION.md`.
