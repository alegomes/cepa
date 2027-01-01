---
id: decision-debrief
name: Decision debrief (`/common:debrief`)
promise: After an unattended run, the owner judges the decisions the agents took alone, one at a time, and each verdict is written where the agent will read it next time.
pain: An agent working alone decides the same doubtful point the same wrong way every run, because nothing carries the owner's correction to the next session.
group: session
state: partial
evidence: None. 66 dated notes exist across the agents' files, and the newest is dated 2026-08-19, so nothing has been written for four months. No comparison of agent decisions before and after a note
evidence_source: common/expertise/*.yaml (count of date fields) and git log of that folder (last change 2026-08-24)
use_30d: 0 typed /common:debrief in WeGo repositories and in cepa, 2026-11-30 to 2026-12-30. Reads of the notes by agents are not recorded
use_source: prompt events in ~/.claude/cepa-telemetry (no event with cmd common:debrief), repositories named wego-* and cepa
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:debrief"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one question per decision in the session (keep, overrule or refine), and new entries in the agent's notes file
pieces:
  - common/commands/debrief.md
  - common/hooks/expertise-append.py (the write under a lock)
  - common/expertise/ (one notes file per agent role)
  - common/skills/mental-model/SKILL.md (tells each agent to read its notes file at start)
  - common/commands/consolidate.md (merges and retires old notes)
harness_needs: [a log of the decisions an unattended run took, give each agent role a file it reads at start, write one shared file safely from several sessions at once]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. No use in 30 days and no note since August. The run's closed questions (run-review, run-close) now carry the owner's verdicts.
---
## How it works

1. During an unattended run, an agent that meets an ambiguous point decides, and logs the decision with its reason and how far-reaching it is.
2. `/common:debrief` walks the owner through those decisions one at a time. By default it shows only the far-reaching ones (scope, a contract, a breaking change, a name users see). The owner answers keep, overrule or refine.
3. Overruled and refined answers are appended to the notes file of the agent that took the decision. A helper script (`expertise-append.py`) does the write under a lock and keeps at most 20 entries per file, dropping the oldest that are not marked as a principle.
4. Each agent reads its notes file when it starts a task (the skill `mental-model` tells it to). `/common:consolidate` merges repeated notes and retires the ones the current code contradicts.

## Why it exists

The command file states the purpose as "human-in-the-loop reinforcement": no model weights change, the correction is text the agent reads at its next start, "in practice that's enough".

The helper script exists because of how the notes are stored. The files are one physical copy shared by every project and every open session on the machine. Two debriefs, or two agents writing at the end of their tasks, would each read the file, add an entry and write it back, and one entry would be lost. The script makes them wait in line. No recorded incident with a date.

## Content angle

The cheapest way to make an agent learn from you is not training. It is a file of your past verdicts that it must read before it starts.
