---
id: board-truth-gates
name: Card comments that state the negatives, and no closing before the merge
promise: A delivery summary on a card must say what it leaves behind, and a card cannot be closed while its code is not on the main line.
pain: The summary says "pending merge" and nobody goes back to it. Weeks later the board still says so, and the next agent repeats it as fact because a tracker comment reads like a record.
group: verification
state: works
evidence: None counted. The review that created the closing check found six cards on the client board on 2026-08-01 whose comment still said the merge was pending, weeks after the code had landed
evidence_source: the opening text of common/hooks/merge-truth-gate.py
use_30d: not measured. The agent that writes to Jira ran in 213 of 691 WeGo sessions with a token record (213 / 691 = 31%), so the checks had comments to read
use_source: token_usage events (por_agente, board-flow:atlassian-expert) in ~/.claude/cepa-telemetry. Each hook records its refusals as hook_refusal events since 2026-12-30, and nothing about what it lets through
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: [summary-nulls-gate, merge-truth-gate]}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a refused comment listing the missing fields, or a refused transition to done that names the commits not yet merged
pieces:
  - common/hooks/summary-nulls-gate.py
  - common/hooks/merge-truth-gate.py
  - <project>/board-flow.yaml (per project, maps transition numbers to status names)
harness_needs: [refuse a tracker call before it runs, read the text of a comment before it is posted, read the git history]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Both ride on the Jira plugin (Second for Pi) and their refusals are recorded since 2026-12-30. Count them first. One known false positive is recorded in BACKLOG.md.
---
## How it works

1. Before a comment is posted to a card, a hook (a script the harness runs before an action, able to refuse it) checks whether it is a delivery summary. If so, it must carry four labelled fields that are easy to skip: new debt introduced, scope captured outside the card, whether a release is needed, and how a person can validate it. "None" is a valid answer. Leaving the field out is not.
2. If the summary declares new debt, it must also say what event brings that debt back into view.
3. Before a card moves to done, a second hook searches git for commits that mention the card. If such commits exist and none is on the integration branch, the move is refused. A card with no commits at all (a decision, a document) passes.

## Why it exists

For the summary check, no recorded incident. It entered on 2026-07-16 with a stated reason: for an agent, a silent omission cannot be detected, while a missing labelled field is a simple text match away.

For the closing check, the review of 2026-08-01. The summary is written when the work is done, which is necessarily before the merge, so it says "pending merge". Then nothing ever reconciles it with git. Six cards (WEGO-1646, 1657, 1726, 1763, 1779, 1732) carried that sentence while their code had been merged for weeks. The stale comment is the symptom. The cause is that closing a card checked nothing.

## Content angle

Agents treat a tracker comment as a fact. One "pending merge" written at the right moment and never revisited became the official state of six cards.
