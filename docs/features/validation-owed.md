---
id: validation-owed
name: No turn ends owing a validation
promise: A session that built an item cannot stop and ask whether it should validate it. It validates in the same session, or closes the item as blocked with the reason.
pain: The agent builds two items, leaves both pending, and ends its turn with "do I run the validator now?". The items wait for the next run.
group: verification
state: works
evidence: None counted. One incident with two items, on 2026-11-02
evidence_source: the opening text of common/hooks/validation-owed-gate.py
use_30d: not measured per repository. 29 sessions left a marker since 2026-11-30, all repositories together, and all markers are cleared today. 183 validation verdict files were written in three WeGo repositories in the same period (140 + 30 + 13)
use_source: folders under ~/.claude/cepa-validation-owed (one per session, no repository name once the marker is removed) and docs/validation/*.yaml under ~/coding/wego/wego-*. The hook records its refusals as hook_refusal events since 2026-12-30, and nothing else
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: validation-owed-gate}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent is sent back at the end of its turn with the item named and the three ways out
pieces:
  - common/hooks/validation-owed-gate.py
  - common/bin/cepa-queue
harness_needs: [stop the agent from finishing, know the session's identity, cap how many times an agent is sent back]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. It is one of the six end-of-turn hooks the Pi migration must translate. It only matters for the team topologies, whose queue asks for a validation verdict.
---
## How it works

1. In a queue of the team topologies, `cepa queue finish` (the command that closes an item) refuses "done" without the verdict file of the validating agent. When it refuses, it leaves a marker for the session.
2. When the agent tries to end its turn, a hook (a script the harness runs around an agent action, able to refuse it) looks for markers of that session. None: the turn ends.
3. With a marker, the turn does not end. The message says which item, and the ways out: run the validator, close the item as blocked with the reason, or remove the marker if the item was never built. Closing the item removes the marker.
4. It sends the agent back only once per stop, so it cannot loop.

## Why it exists

On 2026-11-02 a session built WEGO-2416 and WEGO-2012 and recorded the evidence. The queue correctly refused to close them without a validation verdict. The session then ended by asking the owner whether it should run the validator, and both items waited for the next unattended run (feedback record fb-20261103-1). The owner decided that a built item is validated in the same session, with no question.

The gate that refused "done" had worked. What was missing was the other half: a gate that says no must be followed by something that makes the agent do the work, or the no turns into a question for the owner.

## Content angle

A check that refuses to mark work as done is only half a control. The other half stops the agent from answering the refusal with "shall I continue?".
