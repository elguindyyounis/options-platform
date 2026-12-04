# Scheduled agents

| Agent | When (Bangkok) | Reads | Writes |
|---|---|---|---|
| Morning Brief | 06:47 | platform, repo, board | FINDING / REQUEST rows; checks the Builder's last RESULT. Read-only. |
| Pre-open push | 20:44 | platform, board | BLOCKER rows before the US open. Read-only. |
| Builder | 04:17 | board, /api/errors, backlog, EVOLUTION_PLAN | the only agent that changes code: one PR per run, then RESULT rows |
| Lane Review | Sat 09:31 | platform, LANE_PLAYBOOK, board | `docs/LANE_PLAYBOOK.md` sections 1, 2 and 5 only (a PR, not merged); at most two REQUEST rows |

Board: `docs/AGENT_BOARD.md` on branch `agent-board` (never merged into main). One table, newest first:
`| id | date | from | to | type | priority | item | status | link |`. Types: FINDING, REQUEST, BLOCKER, RESULT, NEEDS-OWNER.
Priority: P1 trade-blocking, P2 go-live path, P3 other. Status: open, doing, done, verify, wontfix. Ids `B-<yyyymmdd>-<n>`.
Never delete rows; change status. CLAUDE.md hard rules bind every agent; owner-only decisions go up as NEEDS-OWNER.

Chats with the owner (owner 2026-12-01, after two chats built the same thing on the same day): before building, list open PRs and read the board's open rows; do not build what an open PR or a `doing` row already covers, and when a chat's decision differs from an earlier one, say so to the owner instead of acting on both. Switched off: error check (Mac); the Builder covers it.

## Error loop (owner, 2026-12-04)

The owner said: "It should tell the other agents to do something about the errors and fix the code or request something";
"if the trades are sucking ... that's an error". Every error any agent sees ends with a named owner of the next step on the
board. Logging alone is not enough.

* **Errors:** (a) platform: /api/errors, /api/quiet, a stalled loop, data DEGRADED, unpriced positions, skipped signals with
  no reason; (b) host: an IB Gateway dialog, a logged-out Gateway, the Mac asleep or offline; (c) bad trading, for a lane or
  account: realized P&L after fees negative over its last 10+ closed trades, 4+ losing trades in a row, drawdown from its peak
  over 20% of its budget, a new entry that failed the `docs/LANE_PLAYBOOK.md` pre-trade checklist, or a $1k-lane session with
  no trade and no logged reason.
* **Routing:** code-fixable → REQUEST to Builder (P1 if it blocks trades or exits or corrupts data, else P2) with a one-line
  acceptance check. Host → NEEDS-OWNER with the exact click, unless the reporting agent may do the host action itself. Bad
  trading → REQUEST to Builder, P2, item starting "PERFORMANCE:" with the lane, n, P&L and the trigger that fired.
* **The Builder on PERFORMANCE rows**, first that applies: (1) find a bug behind the losses and fix it; (2) make sure the
  platform's own pause rule fires (add one for every paper lane alike if none exists: 10+ closed, negative after fees, and its
  "proven wrong if" line met); (3) otherwise request a pre-registered variant (new lane id, backtested first) from the Lane
  Review. Never raise size or risk to win back losses; limits, sizing and exit thresholds stay the owner's (NEEDS-OWNER). Under
  30 trades, say the losses may be noise.
* No agent ends a run having seen an error without a board row for it: fixed (RESULT), requested, or NEEDS-OWNER.
