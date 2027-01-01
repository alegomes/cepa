---
id: handoff
name: Session handoff
promise: A new session picks up where the last one stopped, without the owner writing a summary or saying "resume".
pain: Long sessions fill their context and get expensive, and a crash or a usage limit drops everything in the middle of a thought. The owner used to type a request to save the state, and mention it again in the next session.
group: session
state: works
evidence: None measured. Three earlier comparisons with another plugin (ECC) judged the handoff ahead of it, which is an opinion from reading, not a count
evidence_source: docs/strategy-is-cepa-worth-it.md, section 6
use_30d: 105 handoff files written or refreshed in 10 WeGo repositories since 2026-11-30, and 56 in cepa. 22 of the 105 name the next session to open (22 / 105 = 21%). /common:handoff itself was typed 0 times, because /common:wrap-up writes the handoff (57 uses in WeGo)
use_source: modification dates and content of .claude/handoffs/*.md under ~/coding/wego/* and ~/coding/cepa, and prompt events in ~/.claude/cepa-telemetry
measure:
  use: {not_measured: "wrap-up writes most handoffs and records nothing about them"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: handoff-seeds-gate}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the file .claude/handoffs/<branch>.md, and a new session that continues without being told where things stood
pieces:
  - common/commands/handoff.md
  - common/hooks/session-checkpoint.py
  - common/hooks/_handoff.py
  - common/hooks/session-registry.py
  - common/hooks/handoff-seeds-gate.py
  - docs/handoff.md
harness_needs: [run a script when the agent finishes a turn, inject text at session start, refuse a file write before it runs]
next_version: keep
next_version_note: First stage on Pi (intent, handoff, reports). Refusals by the gate that demands the origin sentence were not recorded in the window of the hand reading, they are recorded since 2026-12-30.
---
## How it works

1. After every turn a hook (a script the harness runs around an agent action, able to refuse it) rewrites the factual half of the handoff file for the current branch: commits made, folders touched, the owner's last requests. A crash never loses it, because it is always current.
2. `/common:handoff`, usually called by `/common:wrap-up`, adds the half only the agent can write: where things stand, the decisions and why, the single next step, and one line with the owner's original question in his own words. A hook refuses the file when that line is missing.
3. When a new session starts on the same branch, the handoff is given to it, once. A second session is told who already took it.
4. If the handoff names a repository, a mode and a command for the next session, that session is opened automatically. That part is its own feature, described in `session-chain.md`.

## Why it exists

The command dates from 2026-06-09 and automated a phrase the owner typed by hand at the end of each session and repeated at the start of the next.

The "taken once" rule came from two sessions that both picked up the same next step, because one had been opened in a subfolder and the check compared exact folders.

The origin line came on 2026-11-04. The owner opened a specification generated from the previous session's handoff and said he had no idea how they had arrived at that subject. Handoff, specification and report carried only the labels of the conversation ("O2", "D1") and no sentence with the question that started it.

## Content angle

A summary written for the next agent is useless to the human if it speaks in the labels of a conversation he no longer remembers. One required line fixed it: the question that started all this, in his own words.
