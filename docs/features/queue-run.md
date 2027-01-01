---
id: queue-run
name: Queue batch in one session
promise: Run several items of the queue in the order the queue keeps, each one reserved before it is touched and closed with a recorded outcome.
pain: The owner wrote an order into the queue, and the only command that ran work in batch took its order from the board's ranking, the very order the queue was meant to replace.
group: queue
state: works
evidence: None of its own. It is the step every item of an unattended run goes through, so the run's numbers apply. Of 307 item sessions that ended in WeGo runs in 30 days, 188 closed done (61%), 39 blocked, 25 back to pending and 55 were left in progress
evidence_source: item_end events in .claude/queues/*/until/*.jsonl under ~/coding/wego, 2026-11-30 to 2026-12-30
use_30d: 315 sessions started with /common:queue-run in five WeGo repositories and 251 in cepa. Nearly all were started by cepa run, one item each. Batches typed by hand are not told apart
use_source: prompt events with cmd common:queue-run in ~/.claude/cepa-telemetry, repositories wego-* and cepa
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["common:queue-run", "common:drain-plan"]}, note: "nearly all are item sessions opened by cepa run, one item each, not batches"}
  benefit: {not_measured: "what an item session delivers is counted under the unattended run"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: items moving from pending to in progress to done in the queue file, one commit per item, the Jira card moving with it where there is one, and a list at the end of every route left for the owner
pieces:
  - common/commands/queue-run.md
  - common/bin/cepa-queue (subcommands batch, start, proof-level, finish)
  - build-solo/commands/plan-build-validate.md
  - build-hex/commands/plan-build-validate.md
  - docs/execution-plan.md (section "Status", stage 3)
harness_needs: [know the id of the calling session, call the project's team of agents, run a command-line program from the agent]
next_version: keep
next_version_note: First for Pi with the queue and cepa run. Its text tells the agent to call subagents, which Pi does not have (gap 17, neutral wording).
---
## How it works

1. The command asks `cepa queue batch` which items may run now. The list is walked from the top and stops at the first item it cannot resolve alone, or at `--max`. It never skips a stuck item to reach the one below, because that would reorder the queue in silence.
2. For each item it reserves it (`cepa queue start`), then hands it to the build flow of the project's team: one developer and one reviewer, or the larger team for the layered backends. A defect goes to the flow that writes the failing test first.
3. It records the outcome with evidence (`cepa queue finish`). An item that needs the owner is deferred with its closed question and the batch goes on.
4. In a project with Jira it compares the queue with the board before building the batch, and moves the card of each item that is a card: in progress on reserve, in review on finish, a comment with the reason on block.

A parallel plan (several items at once in separate copies of the repository) is refused, not flattened.

## Why it exists

Until 2026-08-25 the queue could be written and read but not run. `/common:next` names one item and only reads. The one batch command, `/board-flow:drain`, never opened the queue file: it took the Jira column in the board's own ranking. In a repository with no tracker there was no batch at all, only naming the next item and running it by hand, one at a time.

It kept what the older batch got right: stop at the first stuck item, and a ceiling on the count. Five days later, on 2026-08-30, `cepa run` was built around it, calling it with a ceiling of one item per fresh session.

## Content angle

The interesting rule is the one about not being clever: when an item is stuck, the batch stops instead of jumping to the next. Skipping is how an agreed order quietly becomes the agent's order.
