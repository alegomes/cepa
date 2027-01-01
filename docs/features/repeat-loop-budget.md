---
id: repeat-loop-budget
name: Repeat budget for the build loop
promise: A lead agent cannot hand the same work to a worker again once it has come back three times with the same failure.
pain: The lead is told to iterate until the task is approved. A task whose test fails for a reason the worker cannot see goes round builder and tester with the same red until the session ends.
group: verification
state: works
evidence: None. It recorded no refusal and no warning in 30 days, in the WeGo repositories or in cepa
evidence_source: loop_block and loop_warn events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30 (0 found)
use_30d: zero refusals and zero warnings. No .claude/loop-state.json exists in any repository under ~/coding/wego on 2026-12-30
use_source: loop_block and loop_warn events in ~/.claude/cepa-telemetry, and a search for the state file on disk
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: [loop_block, loop_warn]}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the lead gets a refusal naming the failure that repeats, and is told to diagnose it or to declare the item blocked
pieces:
  - common/hooks/loop-budget.py
harness_needs: [see when one agent hands work to another, read the answer that comes back, refuse the next handover]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. It never fired in 30 days, and it depends on lead agents calling workers, which Pi does not have built in. The unattended run already stops after three failures in a row.
---
## How it works

1. Each time a lead agent gets an answer back from a worker, a hook (a script the harness runs around an agent action, able to refuse it) pulls a signature of the failure from the answer: the failing test, the exception, the file. With no failure in the answer, nothing is counted.
2. It keeps a count per signature in `.claude/loop-state.json`, a file the agent does not write. One short of the limit it warns.
3. At the limit (3 by default) it refuses the next handover and names the failure. The count for a signature is cleared by a green build, or after six handovers in which it did not appear.

## Why it exists

No recorded incident. It was built on 2026-08-17 from a review of the harness dated the same day, which noted that the instruction "iterate until each task is approved" had no ceiling and that a pathological card could cycle until the session ran out.

The design choice is the interesting part. The fix was not to tell agents to give up sooner, because stopping early is described in the same text as the most common and most expensive mistake. The fix was to tell apart iterating (each round brings new information) from repeating (the same round with the same red), and the sign is available without guessing: the failure is the same. The signature comes from the result and not from the request, because the request changes every round.

## Content angle

"Keep going until it works" and "stop wasting time" are both good advice. The way to give both at once is to count how many times the agent came back with exactly the same error.
