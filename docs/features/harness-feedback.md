---
id: harness-feedback
name: Feedback about the harness (`cepa feedback`)
promise: A complaint about Cepa made in the middle of other work is written down in the owner's own words, with where it happened, and later becomes a backlog item.
pain: Annoyance with the harness always shows up while doing something else, in a client repository. Stopping to open Cepa's backlog loses the task, and carrying on loses the complaint.
group: session
state: works
evidence: 77 sections of BACKLOG.md name a feedback record as their origin (count of lines with "Origem" set to feedback, 2026-12-30). The record also ranked where attention goes (51 of the 158 records that name a target, 32%, are about the runner)
evidence_source: BACKLOG.md and docs/next-major-version.md, section 5.3
use_30d: 103 complaints recorded from 2026-11-30 to 2026-12-30 (50 in WeGo repositories, 49 in cepa, 4 elsewhere) and 53 triage records. By origin, 55 typed by hand, 25 by the skill, 21 by a command, 2 by a hook (55 + 25 + 21 + 2 = 103)
use_source: ~/.claude/cepa-feedback/feedback-2026-11.jsonl and feedback-2026-12.jsonl, fields repo and origem
measure:
  use: {source: telemetry, event: feedback_capturado}
  benefit: {not_measured: "triage happens in the Cepa repository, which the wego- filter leaves out"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one line confirming the record with its id (fb-<date>-<n>), the list printed by /common:feedback, and backlog sections that quote the owner's words with the record id
pieces:
  - common/bin/cepa-feedback
  - common/commands/feedback.md
  - common/skills/feedback-capture/SKILL.md
  - common/hooks/feedback-nudge.py
  - ~/.claude/cepa-feedback/ (one file per month, outside any repository)
harness_needs: [inject text when the user sends a prompt, write outside the repository, know the current repository and branch]
next_version: keep
next_version_note: First group for Pi. The storage is plain files and needs no change; only the reminder hook depends on the harness.
---
## How it works

1. The owner complains in plain words, or types `/common:feedback <text>`. A skill (an instruction file the agent loads when the situation matches) tells the agent to record the complaint as written, without summarising it or arguing, and to carry on with the work.
2. A hook (a script the harness runs when the owner sends a prompt) looks for the shape of a complaint that also names a piece of the harness. Once per session it adds a reminder that there is a place to record it. It never blocks.
3. `cepa feedback add` appends one line to a file in the owner's home folder, with the repository, branch and session mode filled in automatically. Records are never rewritten.
4. Inside the Cepa repository, `/common:feedback --triage` turns the open records into backlog items. Triage is a new line that cites the record's id and says where it went.

## Why it exists

Added on 2026-08-26. The script opens with the problem: when the harness annoys, there were two exits, drop the task to open the backlog of another repository, or move on and forget, and "moving on and forgetting always wins". Three choices are argued there. The record is global, because the complaint happens in the client's repository and the target is Cepa. The context is captured automatically, because "an August complaint read in October without the command that caused it never becomes a card". The text belongs to the owner, not to the agent.

The reminder hook exists because of a lesson the repository says it had already learned three times: "a control that depends on the agent remembering on its own is not a control".

Volume grew from 11 complaints in September to 103 in December (file counts in the folder, triage lines excluded).

## Content angle

The best bug tracker for an agent harness is one sentence typed in anger, saved word for word with the branch you were on.
