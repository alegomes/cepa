---
id: proof-gate
name: Proof gate
promise: A change only counts as done after someone tried to break it and a test noticed.
pain: The agent says "done" and the tests pass, but no test would fail if the change were wrong.
group: verification
state: works
evidence: 224 of 656 client items were sent back at least once (224 / 656 = 34%), counted up to 2026-12-21
evidence_source: docs/strategy-is-cepa-worth-it.md, section 2.3
use_30d: 439 verdicts for 179 items in six WeGo repositories, 2026-11-30 to 2026-12-30 (181 proven, 163 unproven, 94 needs-human, 1 unreadable)
use_source: proof_verdict events in ~/.claude/cepa-telemetry, repositories named wego-* only (Cepa's own tests also write these events)
measure:
  use: {source: telemetry, event: proof_verdict}
  benefit: {source: telemetry, event: proof_verdict, where: {verdict: [unproven]}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: PROVEN, UNPROVEN or NEEDS-HUMAN in docs/proof/<item>.yaml, and the item moving forward or back in the queue or on the board
pieces:
  - build-hex/agents/proof-reviewer.md
  - build-hex/hooks/proof-verdict-guard.py
  - common/hooks/proof-isolate-guard.py
  - common/bin/cepa-prove
  - common/bin/cepa-mutate
  - board-flow/commands/prove.md
  - board-flow/commands/prove-drain.md
  - docs/proof-gate.md
  - common/bin/cepa-isolate (runs a command so that it cannot signal any process outside itself)
harness_needs: [independent reviewer, refuse a write, throwaway copy of the repository, run the project's tests]
next_version: keep
next_version_note: The reviewer becomes a separate process started by the runner, so it works on a harness with no subagents (Pi).
---
## How it works

1. An agent that did not write the change (`proof-reviewer`) takes the item's diff and, in a throwaway copy of the repository, breaks each changed behaviour on purpose.
2. It re-runs the test that should guard that behaviour. The test must fail. If the change is visible from outside (an HTTP endpoint), only a test at that outside surface counts.
3. It writes one file per item with what it found at each level. A hook (a script the harness runs before a write, able to refuse it) recomputes the verdict from those levels and refuses a file that says "proven" next to a check that was skipped or failed. It keeps a copy of every file it refuses in `refused-proofs/` under the telemetry folder (`~/.claude/cepa-telemetry/` by default), outside the repository, so the refusal can be audited later.

The verdict sends the item on (PROVEN), back to the builder with the exact gap (UNPROVEN), or to the owner (NEEDS-HUMAN, when a check could not run or the adversarial inputs found something).

## Why it exists

The review column of the client's board grew past what one person could read. The fear behind each review was always the same: a rule that exists in the domain code and never reaches the endpoint, or a bug fix whose regression test passes before and after the fix. A green build shows neither.

The hook came later, from two items (WEGO-1711 and WEGO-1785) where the reviewer recorded the gap honestly in the levels and still stamped "proven". The rule was already written in its prompt. Up to 2026-12-21 the hook refused 51 such files; an audit could decide 29 of them, and 16 were a real gap (16 / 29 = 55%).

What the numbers do not show: how many of the 224 items sent back would have become a production bug. There is no record of escaped defects to compare against.

## Content angle

Green tests are not evidence. Evidence is a test that goes red when you break the change on purpose, and one item in three failed that check after being declared done.
