---
id: session-recap
name: Asked and delivered
promise: Every request the owner typed is kept word for word, so a session can show at any time what was asked and what was delivered.
pain: In a long session the harness compacts the conversation and early requests drop out of it. A request that was never done disappears without anyone deciding to drop it.
group: session
state: works
evidence: None
evidence_source: no measurement exists
use_30d: /common:recap was typed 0 times (once in all recorded months, on 2026-08-23 in a WeGo repository). The log behind it is alive, with session-log.md written in 10 WeGo clones since 2026-11-30, and it is read by the handoff and by /common:whereami
use_source: prompt events with cmd common:recap in ~/.claude/cepa-telemetry, and modification dates of .claude/session-log.md under ~/coding/wego/*
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:recap"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the file .claude/session-log.md, and a table "you asked / I delivered" when the command is typed
pieces:
  - common/hooks/session-log.py
  - common/commands/recap.md
harness_needs: [run a script on every prompt, read the prompt text]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Keep the log, which the handoff and the intent depend on, and cut the slash command, which nobody types.
---
## How it works

1. On every prompt a hook (a script the harness runs around an agent action, able to refuse it) appends the owner's text, with the time, to `.claude/session-log.md`. It never refuses anything.
2. `/common:recap` reads that log and the current conversation and pairs each request with what was delivered, or with the fact that nothing was.
3. Other features read the same log: the handoff uses it for the owner's last requests, and `/common:whereami` checks the plan's current step against the latest prompts.

## Why it exists

No recorded incident. The stated reason is that long sessions blur what was asked and what was done, and that the log must survive the harness compacting the conversation.

## Content angle

The agent's memory of what you asked is the first thing a long session loses. A plain text file of your own prompts, written outside the conversation, is the cheapest fix there is.
