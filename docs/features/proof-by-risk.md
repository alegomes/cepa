---
id: proof-by-risk
name: Proof level per item
promise: An item that changes only plain documentation closes without the proof reviewer, and a command decides that, not the agent.
pain: The reviewer applies the same ritual to an item with no code and to one with 300 changed lines. Items with zero lines of code took a median of 16 minutes of proof each.
group: verification
state: works
evidence: None yet. No item has been waved through. The ceiling measured before building was small. Items with no code line were 12 of 120 in the WeGo repositories and took 154 of 4,175 proof minutes (154 / 4,175 = 4%), and 5 of 87 in cepa with 129 of 1,867 minutes (7%)
evidence_source: docs/spec/proof-proportional-to-risk.md, measurement of 2026-12-23
use_30d: 54 proof verdicts in the WeGo repositories carry a level since the field landed, all of them full. Zero at level none, and no proof file in those repositories says proof_level none
use_source: proof_verdict events with a level field in ~/.claude/cepa-telemetry, repositories named wego-* only, and a search of docs/proof/*.yaml
measure:
  use: {source: telemetry, event: proof_verdict, where: {level: [full, none]}}
  benefit: {source: telemetry, event: proof_verdict, where: {level: none}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the word none or full printed by cepa queue proof-level, and proof_level in docs/proof/<item>.yaml
pieces:
  - common/bin/cepa-queue
  - build-hex/hooks/proof-verdict-guard.py
  - docs/spec/proof-proportional-to-risk.md
  - .claude/queues/proof-proportional-to-risk/queue.yaml
harness_needs: [read the item's diff, refuse a write]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. It is small and lives inside the queue program, but it has not skipped a single proof so far. Review the count before porting.
---
## How it works

1. Before calling the reviewer, the flow runs `cepa queue proof-level <item>`, a command that reads the item's diff.
2. If every changed file is a `.md` file that is not a prompt, the answer is `none` and the command itself writes the proof file. Anything else gives `full`: code, tests, configuration, and the `.md` files that instruct agents. When the starting commit is missing or the diff is empty, the answer is also `full`.
3. The hook that checks proof files (a script the harness runs before a write, able to refuse it) looks at the diff again and refuses a file that claims `none` for an item that touched anything else.

## Why it exists

On 2026-12-23 the owner asked what could shorten delivery time. The measurement behind this feature: in one run the proof reviewer cost about as much as building (296 minutes against 282), and it treated a 5-line item like a 300-line one.

The first design also had a "light proof" for items up to 20 lines. It was removed the same day, after the owner said he had been answering "yes" without following the reasoning and asked for each decision to be checked against the quality already won. Light proof meant one break per block instead of one per line, and it would have saved little: those items take 11% of proof time in cepa (204 / 1,867) and 1% in the WeGo repositories (28 / 4,175). Only the narrow exemption stayed.

## Content angle

The obvious way to speed up verification is to verify small changes less. The numbers said small changes were 1% of the cost, so the shortcut would have lowered the bar for nothing.
