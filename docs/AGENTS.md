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
