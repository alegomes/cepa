---
id: queue-with-reasons
name: Queue file with reasons
promise: One file keeps the order of the work and the reason for each position, and it refuses to mark an item done without evidence.
pain: A board keeps the list of cards. It keeps neither the order agreed in a planning session nor why, so the priority becomes prose in a note and is gone the next day.
group: queue
state: works
evidence: None that compares work with and without it. Known instead, all 392 items of the 20 WeGo queues changed in 30 days carry a reason (the writer refuses an empty one), and 8 items still hold a recorded refusal to close, 6 of them dated inside the 30 days. A comparison with Beans, a task list for agents, on 2026-12-29 found it could replace the storage and none of the rules
evidence_source: queue.yaml files under ~/coding/wego/wego-*/.claude/queues, field finish_recusado, and docs/next-major-version.md, section 5.2
use_30d: 20 queues changed in six WeGo repositories, 392 items (249 done, 90 pending, 36 dropped, 13 blocked, 4 in progress), 326 commits touching a queue file. By source, 8 from a specification, 5 from an Epic, 1 from a Jira triage, 6 by hand or other
use_source: git log since 2026-11-30 on .claude/queues/**/queue.yaml in each ~/coding/wego/wego-* repository, and the status and source fields of those files
measure:
  use: {not_measured: "queue writes record no event"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: .claude/queues/<name>/queue.yaml in the repository, reviewed in git like any text file, and "cepa queue status"
pieces:
  - common/bin/cepa-queue
  - common/commands/queue.md
  - common/plan-schema.yaml
  - common/hooks/_queuepath.py
  - docs/execution-plan.md
  - board-flow/bin/cepa-queue (shortcut that finds the real one from another plugin)
  - build-hex/bin/cepa-queue (same shortcut)
harness_needs: [know the id of the calling session, run a command-line program from the agent]
next_version: keep
next_version_note: First for Pi (gap 15, accept a Pi session as owner of a claim). The file is split in block 5, and tracking may move behind a small interface while execution control stays in the core (section 5.2, not decided).
---
## How it works

1. One program, `cepa queue`, is the only writer of the file. `/common:queue` holds the conversation and hands it the list. Items come from four sources: the success criteria of a specification, one cycle of an Epic, a triage of Jira cards, or a list dictated by hand.
2. The order of the list is the order of execution, and every item must say why it sits there. An empty reason, a repeated id, or two items blocking each other is refused.
3. Before work starts the item is reserved, and the reservation is signed with the session, the process and the machine. A second session is refused by name. If the signer is dead, the next one may take the item over, so a crashed run never locks the queue.
4. Closing needs evidence. `done` is refused with uncommitted changes, with a build that ran zero tests, or without the reviewer's verdict the project's team requires. An item that stops for the owner must carry a closed question with what a yes and a no do.

## Why it exists

At the end of a long session on one card, the owner wrote that after so many detours he no longer knew what came next: the card had been prioritised with several others in an earlier session, and he could not recall which ones or in what order. `docs/execution-plan.md` reads that as three losses: the order does not survive the session that produced it, the end of a card points nowhere, and a long session dissolves the thread. The file has existed since 2026-07-28.

The writer became a program on 2026-08-24, because an instruction such as "check the reason before writing" erodes in silence when it lives only in a command's text. The signed reservation exists so a supervisor can tell a live session from a dead run. On 2026-10-14 an owner's "I did not understand", said in chat about something else, was recorded as his answer to an item. Since then a reply that is itself a question is refused.

## Content angle

Trackers remember what is in the backlog and forget why it is in that order. Writing the reason next to each item, and refusing to save without it, turned out to be the part no task tool for agents copies.
