---
id: spec-interview
name: Specification interview
promise: The agent asks until a loose idea is a list of criteria that can each be tested, and builds nothing while it asks.
pain: A specification that reads well and says "the system must validate the registration", with no place where anyone could see that it did. It fails three weeks later, when someone else reads the sentence differently.
group: queue
state: works
evidence: None for Cepa. docs/strategy-is-cepa-worth-it.md marks it "keep, evidence gap" and found no controlled study for or against specification interviews. The planned measurement bench records whether each item came from a specification with a declared failing test
evidence_source: docs/strategy-is-cepa-worth-it.md, section 7 (component table) and the line "No evidence found"
use_30d: 7 specifications closed as ready to build in two WeGo repositories, with 90 success criteria (8 + 8 + 21 + 18 + 15 + 10 + 10), and 13 in cepa with 133 criteria. 8 WeGo queues changed in the period were written from a specification. The command was typed once in WeGo and 9 times in cepa
use_source: files added under docs/spec since 2026-11-30 (git log) whose Status is ready-to-build, counting their "### CS-" headings, in ~/coding/wego/wego-* and in cepa. Prompt events with cmd common:spec in ~/.claude/cepa-telemetry
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:spec"}}
  benefit: {not_measured: "a refusal of the readiness hook does not say whether it was an Epic or a specification"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: docs/spec/<name>.md in the repository, growing answer by answer, and a refused write when it claims to be ready with a hole in it
pieces:
  - common/commands/spec.md
  - common/hooks/spec-readiness-gate.py
  - common/skills/guided-interrogation/SKILL.md
  - common/bin/cepa-queue (subcommands from-spec, decisions, verdict)
  - docs/tres-portas.md
harness_needs: [refuse a file write before it runs, hold a conversation over many turns, inject instructions for the session]
next_version: keep
next_version_note: First for Pi (table in section 6 of docs/pi-migration.md). The refusals of the hook were not recorded in the window of the hand reading (they are recorded since 2026-12-30), so it cannot yet pass the test of hooks that refuse something.
---
## How it works

1. The owner describes what he wants in prose. `/common:spec` asks in rounds and writes each answer into a file in the repository, so the interview can stop and resume. Inside this command the rules that tell the agent to decide alone are suspended: here asking is the job.
2. Each success criterion must name the surface where it can be observed (an HTTP endpoint, a command line, a screen, an event) and a test that fails today.
3. A hook (a script the harness runs before a write, able to refuse it) lets a draft be written freely. It refuses only the claim "ready to build" while any criterion lacks its surface or its failing test, a question is still open, or the file does not say in one sentence what the owner originally asked.
4. Decisions the agent took without asking are listed in the file under "Decided without asking", each open to a veto. `cepa queue --from-spec` then turns each criterion into a queue item, in the order of the text.

## Why it exists

Before this command nothing in Cepa asked. One command took prose and broke it into stories, but had no stop: by its fourth step it was already building. The discovery agents answer in one message each and hold no conversation. The missing information was in the owner's head, where no agent can read it.

The hook exists because of how interviews end: by tiredness. The agent decides it is good enough and writes "ready". On 2026-11-04 the owner opened a finished specification and wrote that he had no idea how they had ended up on that subject (feedback fb-20261104-2). Since then a specification is not ready without the sentence that says where it came from.

## Content angle

An interview with an agent does not fail by being too short. It fails by ending when the agent gets tired of asking. So the end is not the agent's call: a script checks that every promise names where it can be seen and a test that fails today.
