---
id: jira-backlog-triage
name: Backlog triage
promise: Point it at the backlog and each card comes back sorted, with the evidence, as already built, ready to start, obsolete or waiting for your decision. Nothing moves until you say yes once.
pain: The backlog fills with cards nobody reads again. Some are already built, some are duplicates, some are too vague to start, and telling them apart means opening each one and searching the code.
group: integrations
state: works
evidence: None. No record says how many cards went to each bucket, nor how often a card it called "already built" later failed the proof
evidence_source: no measurement exists
use_30d: typed once in a WeGo repository, and one triage file written (wego-faturamento-backend, 2026-12-08). 13 triage files exist on disk in all, 12 of them from August to October in wego-acessos-backend
use_source: prompt events with board-flow:triage in ~/.claude/cepa-telemetry (repositories named wego-* only), and files named triagem-<date>.json under .claude/queues in ~/coding/wego
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "board-flow:triage"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one table with a line per card (bucket, where it goes, the evidence), one batch of questions, then the cards moving on the board and the order saved in .claude/queues/<project>/triagem-<date>.json
pieces:
  - board-flow/commands/triage.md
  - board-flow/agents/atlassian-expert.md
  - common/bin/cepa-queue
harness_needs: [run a command file as a slash command, start a subagent, search the code and the git history, ask the owner one batch of questions and wait]
next_version: keep
next_version_note: Goes with Jira to the second Pi stage. Its result already feeds the queue, so it survives tracking leaving the core.
---
## How it works

1. The command reads up to 15 cards from the backlog column and, for each one, searches the code and the git history for evidence.
2. Each card gets one of four labels. Already built (with file, line and the commit that added it), ready to start, obsolete (with the reason, for example a duplicate of another card), or needs a decision. A card too thin for any of these stays where it is.
3. The owner sees the whole plan at once and answers in one batch ("the duplicates yes, 1236 no"). Only then are cards moved.
4. The order the owner confirmed is written to a file in the main copy of the repository, so `cepa queue` can turn it into a queue later.

"Already built" only sends the card to the review column. The proof gate still has to pass it.

## Why it exists

No recorded incident for the first version. Two incidents on the same evening shaped the current one.

On 2026-08-18 a triage session started at 20:25 and by 21:45 had still not reached the execution plan, because the command asked for a separate confirmation for every obsolete card. Closing a card as "won't do" can be undone in Jira, so the confirmations cost more attention than the risk was worth. Now there is one yes for the batch.

That same session wrote the agreed order inside a temporary copy of the repository (a worktree). The copy was removed and the order went with it, invisible to git because the folder was ignored. The file is now written to the main copy.

## Content angle

Asking "are you sure?" once per card felt safe and cost 80 minutes without a single card moving. Safety that is paid in attention has to be priced like anything else.
