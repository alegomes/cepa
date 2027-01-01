---
id: epic-interview
name: Epic interview and value ladder
promise: A large piece of work becomes a ladder of cycles, and each cycle ends in something a person can watch working.
pain: Work too big for one queue is cut by technical layer, and for weeks nothing can be shown. Nobody can say where the Epic stands without reading every queue.
group: queue
state: partial
evidence: None. Four Epics exist in two WeGo repositories and one in cepa, and no measurement compares them with work planned another way. The owner parked Cepa's own Epic on 2026-12-18
evidence_source: docs/strategy-is-cepa-worth-it.md, section 7 (component table)
use_30d: no new Epic. One existing Epic changed in 9 commits in wego-faturamento-backend, and 5 WeGo queues changed in the period were written from an Epic cycle. /common:epic was typed once in WeGo and 0 times in cepa
use_source: git log since 2026-11-30 on docs/epics in ~/coding/wego/wego-*, the source field of queue.yaml files, and prompt events with cmd common:epic in ~/.claude/cepa-telemetry
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:epic"}}
  benefit: {not_measured: "a refusal of the readiness hook does not say whether it was an Epic or a specification"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: docs/epics/<name>.md with a table of cycles, and "cepa queue epics", which says for each cycle whether it is closed, in progress or has no queue yet
pieces:
  - common/commands/epic.md
  - common/hooks/spec-readiness-gate.py (the Epic check)
  - common/skills/guided-interrogation/SKILL.md
  - common/bin/cepa-queue (subcommands from-epic, epics)
  - docs/epics/cepa-em-espiral.md
  - docs/estrategia-cepa-proximo-nivel.md
harness_needs: [refuse a file write before it runs, hold a conversation over many turns, inject text at session start]
next_version: keep
next_version_note: Second for Pi, with the conductor (table in section 6 of docs/pi-migration.md). The conductor that would run a whole cycle alone is not built.
---
## How it works

1. `/common:epic` interviews the owner one question per turn, in prose, with no menu. The agent proposes an answer, the owner corrects it, and each answer is challenged once ("who sees this, and where?") before it is written down in the same turn.
2. The result is a value ladder: a table of cycles, each with a demonstration script, the effect on screen and the effect in the backend. The Epic also says who it is for, what stays out, at least one thing that must never regress, and which number will show it helped.
3. The same hook that guards specifications refuses "ready" while any cycle lacks its script or effects. "Closed" is also refused without an Impact section with that number measured after the last cycle.
4. `cepa queue --from-epic --cycle N` turns one cycle into a queue, and `cepa queue epics` derives where each Epic stands from the ladder and the queues linked to it. Nobody writes the progress by hand.

## Why it exists

A specification closes by criteria, which suits a piece that fits in one queue. For a package that takes several queues the question is another one: in what order does the value show up, and how does the owner check that it did. The format was first written by hand for Cepa itself on 2026-10-08 (`docs/epics/cepa-em-espiral.md`), and the command followed.

"Grill me" was the owner's own request that day. No incident with numbers is recorded. The state is partial because the piece that would make the ladder pay off, a conductor that takes a cycle from plan to demonstration without the owner opening each session, is cycle 2 of that Epic and has not started.

## Content angle

Plan big work by what someone will be able to watch at the end of each step, not by what gets built. If a step has no demonstration, it is not a step yet.
