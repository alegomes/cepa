---
id: session-chain
name: Session chain
promise: Close a session with its wrap-up and the next one opens by itself, in the right repository and mode, with the brief already on screen.
pain: The owner is the scheduler. He opens each session, picks its mode, pastes the brief from the last one and decides when the next begins.
group: unattended run
state: works
evidence: None. Nothing measures how many openings by hand it saved
evidence_source: none
use_30d: not measured. Lower bound from the worktree name the chain gives when it has no better one (chain-<date>), 3 such branches in WeGo repositories and 5 in cepa. A chained session that opens in the main copy of the repository leaves no mark
use_source: session_start events with a branch named session/chain-* in ~/.claude/cepa-telemetry. A count would need one event written by session-chain.py each time it opens a session
measure:
  use: {not_measured: "opening a chained session records no event of its own"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: after typing the exit of a session started with the cepa launcher, a new Claude session starts in the same terminal with the brief as its first message
pieces:
  - common/hooks/session-chain.py
  - common/hooks/session-next.py
  - common/hooks/session-registry.py
  - common/bin/cepa (the launcher, which calls session-chain.py when claude exits)
  - common/commands/wrap-up.md (step L7 writes the next step)
  - docs/epics/cepa-em-espiral.md (cycle 1)
harness_needs: [start an interactive session with a first prompt, know the id of the session that just ended, run a script at session start]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. It is the base the conductor needs (sessions opened by the program, second for Pi), and it lives in the launcher, outside the harness.
---
## How it works

1. At the end of a session, the wrap-up command writes a handoff (the note the next session reads). If that note has a line saying where to go next (repository, mode, command), a script saves it as a small file named after the session.
2. The `cepa` launcher does not hand the terminal over to `claude`. It waits for it to exit, then looks for that file.
3. If the file is there, the launcher deletes it, enters the named repository and starts a new session in the named mode, with the command on the first line and the brief below it. If the session that ended was in its own isolated copy of the repository (a worktree), the next one opens in one too.

Without the line in the handoff, nothing is chained. `CEPA_CHAIN=off` turns it off.

## Why it exists

No recorded incident with numbers. The stated reason is in the Epic `cepa-em-espiral`, opened on 2026-10-08: "Today the owner is the scheduler: he opens each session, chooses the mode, pastes the brief and decides when the next one starts." Chaining is cycle 1 of that Epic, and its demonstration script is the promise above. Cycle 2, a conductor that opens the sessions of a whole Epic cycle, is not built.

The next session's purpose is never taken from the brief. A brief talks about the session that ended, so without three explicit lines of intent the next session is born with none.

## Content angle

Between two agent sessions there is a human doing copy and paste. Removing him took one file and a launcher that waits.
