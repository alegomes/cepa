---
id: bug-fix-flow
name: Bug fix with a failing test first
promise: A bug is fixed only after a test fails for the reported reason, and that test stays behind as the guard.
pain: An agent "fixes" a bug it never saw happen. The test it adds passes before and after the fix, so it guards nothing.
group: teams
state: works
evidence: None of its own. The proof gate checks afterwards that a bug item's test really fails on the code from before the fix, so the gate's numbers cover this flow without separating it
evidence_source: build-hex/agents/proof-reviewer.md (description) and docs/features/proof-gate.md
use_30d: 30 of the 186 proof files written in WeGo repositories since 2026-11-30 are for a bug or defect item (30 / 186 = 16%), 20 in wego-faturamento-backend and 10 in wego-assinatura-backend. The flow itself is not counted, because a command called from inside a run leaves no event
use_source: field issue_type in docs/proof/*.yaml under ~/coding/wego, files changed since 2026-11-30, UI proofs left out. Direct counting would need an event when a flow command starts
measure:
  use: {not_measured: "the flow mostly runs from inside a run, which writes no event"}
  benefit: {not_measured: "the proof verdicts do not say which item was a bug"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a new test in the commit, shown failing first and passing after, and the item or card moving to review
pieces:
  - build-hex/commands/reproduce-fix-verify.md
  - build-solo/commands/reproduce-fix-verify.md
  - board-flow/commands/fix.md
harness_needs: [run a command file as a slash command, start a subagent, run the project's tests and read the result]
next_version: keep
next_version_note: Comes with the teams (build-solo first, build-hex second) and with Jira for the card wrapper.
---
## How it works

1. Reproduce. An agent writes a test that fails on the current code for the reported reason, and pastes the failure. If the bug's acceptance criterion names an HTTP endpoint, the test must call the endpoint. A bug that cannot be reproduced stops here, as "cannot reproduce" or "not a bug", and nothing is changed.
2. Fix. The agent that owns the responsible part of the code makes that test pass with the smallest change, and nothing else.
3. Verify. The full build must be green with the new test passing, a reviewer confirms the change is minimal, and an independent auditor confirms the criterion is shown at the surface it names.

There are three entries to the same flow: one for the large backend team, one for the two-agent pair, and `/board-flow:fix`, which wraps either one with the Jira card moves. A card of type Bug given to `/board-flow:execute` is sent here by itself.

## Why it exists

No recorded incident for the backend version (first commit 2026-05-06). The reason is the fear the proof gate names: a bug fix whose regression test passes with and without the fix.

The pair version has a dated cause. The queue runner sends each defect to the bug flow of the project's team. On 2026-09-25 the two-agent team had no such command, so a repository using it would abort at the first bug in its queue. The command was added that day.

One thing is out of date: `board-flow/commands/fix.md` still says only the backend team ships this flow.

## Content angle

"Do not fix a bug you could not see." If the agent cannot make a test fail for the reported reason, the flow stops before a single line changes.
