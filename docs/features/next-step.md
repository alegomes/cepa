---
id: next-step
name: What do I do next
promise: At any moment, one command names one next step and the reason it was put there, and separates what is waiting on you from what is waiting on an agent.
pain: After hours on one card the thread is gone. Test it by hand? Pull the next card? Which was the next card?
group: queue
state: partial
evidence: None. Nothing shows the owner finds the next step faster. The low count of typed commands suggests he asks in his own words or reads the queue another way
evidence_source: none
use_30d: /common:next typed 5 times in WeGo repositories and 6 in cepa. /common:whatnext and /common:queue-status typed 0 times in both. Use of the terminal forms (cepa queue status, ready, waiting) is not recorded
use_source: prompt events in ~/.claude/cepa-telemetry, repositories wego-* and cepa. Counting the terminal forms would need an event written by cepa queue
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["common:next", "common:whatnext", "common:queue-status"]}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one recommended step with its reason in the session, a numbered menu when there is no queue to read, and the whole queue grouped by status in the terminal
pieces:
  - common/commands/next.md
  - common/commands/whatnext.md
  - common/commands/queue-status.md
  - common/bin/cepa-queue (subcommands status, show, ready, waiting, propose, reconcile)
  - docs/execution-plan.md (section "Reading it")
  - docs/spec/proximo-passo-sem-fila.md
harness_needs: [run a command-line program from the agent]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Keep the terminal readers, which need no harness. The three slash commands are candidates to become one, given 5 typed uses in the client in 30 days.
---
## How it works

1. `/common:next` reads the queue and answers two questions that usually blur: what is pending on the owner (validate by hand, approve, rotate a secret) and which item is next. Then it names one step, with the reason recorded when the queue was ordered.
2. Where the project has Jira, it compares the queue with the live board first and says where they disagree. Where it has none, it answers from the file and says the statuses are self-reported.
3. `/common:whatnext` covers the case where the queue has nothing to say (finished, missing, or all waiting on the owner). A program builds a menu of up to 10 numbered options from fixed sources in a fixed order: an Epic cycle with no queue, a ready specification, dropped items, loose cards, the backlog.
4. `/common:queue-status` and `cepa queue status` list the whole queue by status. `cepa queue ready` and `cepa queue waiting` do it across every queue of the repository.

All of these only read.

## Why it exists

The same message that created the queue file: the owner, at the end of a session, asking whether he should test by hand or run a next card, and which cards there were. The handoff looks backwards and a recap says what was done. Nothing said what was left.

`/common:queue-status` came on 2026-09-28, when the only way to see a queue of 72 items was to open the file. `/common:whatnext` came after the owner asked, on 2026-11-24, for the answer to be built by code and not by the agent's reading ("the more deterministic, the better").

## Content angle

"What next?" hides two questions: what is waiting for me, and what is waiting for the machine. Tools answer the second and people get stuck on the first.
