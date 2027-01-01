---
id: bounce-reasons
name: Named reasons on every item sent back
promise: An item sent back carries a reason from a short fixed list, and the builder is told to break its own change before handing it over.
pain: The item comes back with "not proven". The next session has to work out why from the diff, and the builder never learns what earlier returns had in common.
group: verification
state: works
evidence: None yet. The rate it is meant to lower is known. 118 of 174 items in the cepa repository were sent back at least once from 2026-11-23 to 2026-12-23 (118 / 174 = 68%), and 34% of client items up to 2026-12-21. No measurement after the change
evidence_source: docs/spec/unproven-reasons-reach-the-builder.md and docs/strategy-is-cepa-worth-it.md, section 2.3
use_30d: 15 unproven verdicts in the WeGo repositories carry reasons, the first on 2026-12-28 when the field landed (the other 150 of the 165 in the window have none). Named 24 times in all, a surviving break 15, a test that passes for another reason 5, a line no test reaches 4
use_source: proof_verdict events with a reasons field in ~/.claude/cepa-telemetry, repositories named wego-* only. Refusals by the comment hook were not recorded in the window of the hand reading, they are recorded since 2026-12-30
measure:
  use: {source: telemetry, event: proof_verdict, where: {reasons: [surviving-perturbation, vacuous-test, uncovered-line, other]}}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: bounce-reason-gate}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: unproven_reasons in docs/proof/<item>.yaml, a Reason line in the card comment, a Breaks section in the builder's report, and a count per reason in cepa metrics
pieces:
  - common/hooks/bounce-reason-gate.py
  - build-hex/hooks/proof-verdict-guard.py
  - common/skills/break-before-handoff/SKILL.md
  - common/bin/cepa-metrics
  - docs/spec/unproven-reasons-reach-the-builder.md
harness_needs: [refuse a write, refuse a tracker call before it runs, load an instruction file into a builder agent]
next_version: keep
next_version_note: Part of verification, Pi First. The count per reason is the first number that can say whether builders are learning, so it should survive the port unchanged.
---
## How it works

1. When the proof reviewer (the agent that tries to break each change) writes "unproven", the file must name why, from six fixed values such as "a break survived" or "the test passes for another reason". The hook that checks proof files (a script the harness runs before a write, able to refuse it) refuses the file without them.
2. When an item goes back on the board, a second hook refuses a return comment that has no filled `Reason:` line.
3. On the other side, every builder agent loads `break-before-handoff`, an instruction file that says to break each changed behaviour, see the covering test fail, undo the break and list all of it in a `Breaks` section. The agent that reviews the builder sends back a report without that section.

## Why it exists

The comment hook is the older half, added on 2026-07-21. No recorded incident: the stated reason is that a reason is cheap to write once and expensive to rebuild from the diff.

The rest was specified on 2026-12-23, when the owner asked what could shorten delivery time. Reading the history showed that the reason for a return was not kept anywhere: the proof file is overwritten when the item is proven again, so the text survived only in git, in 141 commits. Twelve of those reasons were read and all twelve said the same thing, a changed line that can be broken with no test failing. The builder's instructions were 32 lines long and none mentioned proof.

## Content angle

Two items in three were sent back for the same kind of gap, and the agent building the next item was never told. The reasons existed, and each new verdict was erasing the last one.
