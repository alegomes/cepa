---
id: docs-topology
name: Documentation team for an existing project
promise: An existing codebase gets documentation a newcomer can follow, where every "how" comes from the code and every "why" comes from a source or becomes a question to the owner.
pain: Asked to document a project, an agent writes confident reasons for decisions nobody recorded. The text reads well and is invented.
group: teams
state: works
evidence: None
evidence_source: no measurement exists
use_30d: one session in a WeGo repository used one of its 9 agents (the consistency reviewer, wego-faturamento-backend), and none of its six commands was typed. docs/next-major-version.md, section 7, reports 27 calls in one repository, a figure this count could not reproduce
use_source: token_usage events (field por_agente, agents named docs:*) and prompt events in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30
measure:
  use: {source: telemetry, agent: ["docs:consistency-reviewer", "docs:diataxis-inventory", "docs:doc-author", "docs:docs-lead", "docs:flow-tracer", "docs:how-extractor", "docs:rationale-archaeologist", "docs:structure-surgeon", "docs:tutorial-author"]}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a docs/ tree with four shelves (tutorial, how-to, reference, explanation), a working folder docs/_survey/ with the list of open questions, and a stop for the owner's approval between phases
pieces:
  - docs-topology/agents
  - docs-topology/commands/survey.md
  - docs-topology/commands/declutter.md
  - docs-topology/commands/checkpoint.md
  - docs-topology/commands/author.md
  - docs-topology/commands/finalize.md
  - docs-topology/commands/status.md
  - docs-topology/skills/how-why-boundary
  - docs-topology/skills/diataxis-discipline
  - docs-topology/docs-topology.md
harness_needs: [start a subagent, limit where a subagent may write, run a command file as a slash command, stop and wait for the owner between phases]
next_version: later
next_version_note: Later for Pi and out of this version (decided without asking in section 7 of docs/next-major-version.md).
---
## How it works

1. Survey. Four agents read the project: one lists the existing documents and separates living ones from leftovers of past work, one extracts endpoints, settings and commands from the code, one traces the main flows, one digs decisions out of commit messages, decision records and the tracker.
2. A decision that is visible in the code and explained nowhere is not explained by the agent. It goes on a list of questions for the owner.
3. After the owner approves, files are moved (not rewritten) to clear the clutter, and the authors write the four shelves from the survey. The tutorial is written last and marks every step it could not verify.
4. A reviewer reads the whole tree and fails it if any "why" has no source.

There are five phases, each its own command, with the owner deciding between them.

## Why it exists

No recorded incident. The first commit (2026-06-15) states the purpose, handing a project to engineers who were not there when the decisions were made, and adds that it had not yet been run on a real repository.

## Content angle

Agents can extract how a system works. They cannot extract why, because the why was never in the code. The honest output for a missing reason is a question, and this team is built around that.
