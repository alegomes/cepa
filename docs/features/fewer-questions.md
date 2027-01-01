---
id: fewer-questions
name: Decide instead of asking
promise: The agent acts on what can be undone and reports it afterwards. Only what cannot be undone, costs real money or is a matter of taste becomes a question, and questions come together at the start or the end.
pain: Each routine asked for confirmation before and after the real work, and the owner almost always answered yes. The questions cost him the thread of the session and changed nothing.
group: session
state: partial
evidence: None that the number of questions fell. On 2026-10-07, 205 of the owner's 911 messages (205 / 911 = 22.5%) were "1. sim" or "1. sim 2. sim". On 2026-12-23 he said he had been answering yes to everything because he had lost the thread
evidence_source: docs/strategy-is-cepa-worth-it.md, section 2.5
use_30d: not measured
use_source: the hook injects the rule without recording an event. Two counts would be needed, one of injections per command and one of questions that reach the owner per delivered item, which docs/next-major-version.md lists as not measured
measure:
  use: {not_measured: "the injection of the rule records no event"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: decision-altitude-gate}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a routine that runs to the end without stopping to confirm, and a final report that lists what was decided alone next to the few questions left
pieces:
  - common/skills/default-yes/SKILL.md
  - common/skills/guided-interrogation/SKILL.md
  - common/hooks/default-yes-inject.py
  - common/hooks/_cmdmeta.py
  - common/hooks/decision-altitude-gate.py
harness_needs: [inject text when a command starts, read a command's own file, refuse a file write before it runs]
next_version: keep
next_version_note: Kept, and reviewed first. Phase 2 of the plan is the review of questions, which ends when a run closes with only the questions that need a person.
---
## How it works

1. Every command file declares `interaction` as `routine` or `conversational`. When the owner starts a routine, a hook (a script the harness runs around an agent action, able to refuse it) injects the rule of the skill `default-yes` (an instruction file the agent loads) into the turn, so it also reaches the commands and helper agents that routine calls.
2. Before writing a question the agent classifies the action. Reversible, or only a record: do it and account for it in the report. Irreversible: ask, in a batch, at the start or in the final report.
3. An interview command (a specification, an Epic) gets nothing injected, and the skill `guided-interrogation` suspends the rule there, because guessing in a specification produces a plausible and wrong one.
4. In unattended runs each decision the agent takes alone is written as a block with an "altitude" field saying who reviews it: the owner, the lead, or nobody unless asked. A second hook refuses any other value. The review itself is the feature in `decision-debrief.md`.

## Why it exists

The owner recorded the complaint on 2026-08-18 and added that he usually accepted the recommendation anyway.

The skill alone did not hold. On 2026-08-22, 6 of 56 commands cited it (11%). A batch command cited it and the four commands it called per card did not, so the rule held at the start, where a question is cheap, and vanished in the middle, where answering means reloading the whole context. The hook was committed that day.

The altitude check came from 2026-08-19. Four unattended runs produced 57 decision blocks and 51 of them (89%) carried a free word in that field, 35 different values. The filter that picks decisions for the owner showed three and hid the most consequential ones.

The other half of the problem is open. The questions that remain became closed questions with a recommendation, and the owner reported approving them without understanding. That is why the next version starts by reviewing them.

## Content angle

Asking permission for everything is not caution. More than one message in five from the owner was a bare "1. yes", which means the questions were costing attention and deciding nothing.
