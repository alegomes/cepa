---
id: jira-drain
name: Jira column drain
promise: Build up to N cards from the ready column in one command, and stop at the first card that gets stuck.
pain: Working a column one card at a time means typing a command per card and coming back for each one.
group: integrations
state: works
evidence: None. The newer batch command says the opposite of praise (drain takes its order from the board rank, "exactly the order the queue exists to replace")
evidence_source: common/commands/queue-run.md (description)
use_30d: never typed in a WeGo repository in 30 days (0 prompt events), against 315 for the queue batch that replaced it
use_source: prompt events with board-flow:drain and common:queue-run in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "board-flow:drain"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: cards leaving the ready column one after another, a lock comment on each card while it is being built, and one report at the end with done, blocked and skipped
pieces:
  - board-flow/commands/drain.md
  - board-flow/agents/atlassian-expert.md
harness_needs: [run a command file as a slash command, start a subagent, keep one session alive across several items]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. Replaced by the unattended run over the queue. The lock comment on the card is the one idea to carry over.
---
## How it works

1. The command lists the cards in the ready column (To Do by default), up to a limit (`--max`, 5 by default). When the project has a queue file, the queue gives the order. Without one, the board's own ranking does.
2. Before touching a card it writes a comment on it that works as a lock: this run has the card, and the lock expires in 90 minutes. A card that carries a fresh lock from another session is skipped.
3. Each card runs the full flow of `/board-flow:execute`, inside the same session.
4. The batch stops at the first card that ends blocked, so the budget is not spent on a column where something is wrong.

## Why it exists

No recorded incident. It is one of the early batch commands (first commit on 2026-05-03) and its limit is a count of cards. `docs/features/unattended-run.md` tells what came next: a count is the wrong unit for idle hours, and one long session dies of full context before the cards run out.

The lock comment has a stated reason in the command file: the list read at the start is a snapshot, and between reading it and reaching a card another session may have taken that card. The contested thing is the board column, so the reservation is made on the board.

## Content angle

Two agent sessions can pick the same card from a board, because a list read a minute ago is not a reservation. The fix was a comment on the card that says "taken" and expires on its own.
