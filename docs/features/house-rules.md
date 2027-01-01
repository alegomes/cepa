---
id: house-rules
name: House rules for agents
promise: Every agent on the team follows the same short rules of conduct. Stay in scope, finish the job, say what was checked and what was assumed, read before asking.
pain: Each agent prompt repeated the same advice in different words, or left it out, and a worker would widen the task, stop at "almost done" or report a guess as a fact.
group: session
state: works
evidence: None. Nothing measures an agent with a rule against the same agent without it
evidence_source: no measurement exists
use_30d: not measured
use_source: the harness does not record which skill an agent loads. What can be counted is how many of the agent and command files name each rule, for example conversational-response and active-listener 49 each, scope-discipline 46, till-done 41
measure:
  use: {not_measured: "which skill an agent loads is not recorded"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: indirectly, in the shape of what agents hand back (a "Breaks" section, claims marked as verified or assumed, disagreements between reviewers named instead of averaged)
pieces:
  - common/skills/scope-discipline/SKILL.md
  - common/skills/till-done/SKILL.md
  - common/skills/evidence-over-assumption/SKILL.md
  - common/skills/active-listener/SKILL.md
  - common/skills/zero-micromanagement/SKILL.md
  - common/skills/name-the-disagreement/SKILL.md
  - common/skills/conversational-response/SKILL.md
  - common/skills/break-before-handoff/SKILL.md
  - common/skills/defense-in-depth/SKILL.md
  - common/skills/design-craft/SKILL.md
harness_needs: [load an instruction file by name into an agent, give a helper agent its own instructions]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Skills are to be written once in the standard SKILL.md format that all three harnesses read. Ten rules with no measurement are a candidate for merging into fewer.
---
## How it works

1. Each rule is a skill (an instruction file the agent loads by name), 40 to 80 lines long, with a description of the moment it applies.
2. Agent and command files name the rules they want. A worker is told to stay in scope and finish. A lead is told to delegate instead of doing the work itself. Whoever merges several reports is told to name where they disagree.
3. Nothing enforces them. Where a rule kept failing, a hook (a script the harness runs around an agent action, able to refuse it) or an independent reviewer was built for it, and that became a separate feature.

## Why it exists

Seven of the ten were committed on 2026-05-02 and 2026-05-03 with the first team topologies and have no recorded incident. Their files state a reason and no date. `design-craft` followed on 2026-06-18, also without one.

Two carry numbers. `defense-in-depth` cites a card of 2026-05-30 (WEGO-1705): a validation was relaxed at the API, two inner layers still required the field, and the documented example used exactly the payload that failed. `break-before-handoff`, the newest (2026-12-24), tells the builder to break each changed behaviour and watch a test fail before handing over. Its reason is a count in the cepa repository: from 2026-11-23 to 2026-12-23, 118 of 174 items (68%) were sent back by the proof reviewer at least once, and the sampled reasons were all the same.

The pattern the project keeps recording is that rules written as text hold until they are inconvenient. These ten are the ones that have not yet failed badly enough to earn a mechanism.

## Content angle

Rules of conduct for agents are a waiting list. Each one stays a paragraph of text until the day it fails expensively, and then it is rebuilt as something that can refuse.
