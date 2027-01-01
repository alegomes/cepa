---
id: e2e-cycle
name: Endpoint spec cycle
promise: Each HTTP endpoint has one written description of what it must return, and the description, the tests and the code can be compared three ways on request.
pain: Tests end up asserting whatever the code returns today, and a spec written by an agent fills the gaps with identifiers and dates that merely look real.
group: teams
state: works
evidence: None. The spec file exists in 2 of the 13 client backends that use this team (2 / 13 = 15%), so most of the work is built without it
evidence_source: specs/e2e-assertions.md and .claude/topology in the repositories under ~/coding/wego, counted on 2026-12-30
use_30d: none of the four commands was typed in a WeGo repository in 30 days (0 prompt events). One commit touched a spec file (wego-assinatura-backend, 2026-12-13)
use_source: prompt events in ~/.claude/cepa-telemetry (repositories named wego-* only) and git log of specs/e2e-assertions.md in the two repositories that have it
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["build-hex:spec-e2e", "build-hex:document-e2e", "build-hex:resync-e2e", "build-hex:audit-e2e"]}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a section per endpoint in specs/e2e-assertions.md, and a three-column table of differences from the audit command
pieces:
  - build-hex/commands/spec-e2e.md
  - build-hex/commands/document-e2e.md
  - build-hex/commands/resync-e2e.md
  - build-hex/commands/audit-e2e.md
  - build-hex/agents/integration-analyst.md
  - build-hex/agents/qa-engineer.md
  - docs/e2e-cycle.md
harness_needs: [run a command file as a slash command, start a subagent, limit where a subagent may write]
next_version: later
next_version_note: Destination confirmed by the owner on 2026-12-30. Four commands with no typed use in 30 days, and the spec file is present in 2 of 13 backends.
---
## How it works

1. `spec-e2e` writes an endpoint's section from the intent, before the code exists. Whatever the intent does not say is marked `<TBD>` and never filled with a plausible value.
2. `document-e2e` goes the other way for an endpoint that already exists: it reads the code and the seed data and writes what the endpoint does today, with every example value traced to a file and line.
3. `resync-e2e` rewrites the tests from the spec. `audit-e2e` changes nothing and reports where spec, tests and code disagree.

Each command has one direction, so none of them quietly "fixes" the spec to match the code or the other way round. Inside the backend team's build flow, the first step is meant to run automatically when a task creates an endpoint.

## Why it exists

No dated incident. `docs/e2e-cycle.md` gives the reason for the split in two directions: the analyst step used to describe endpoints from the code, which was "structurally broken" for a new endpoint whose code did not exist yet. Writing from intent and writing from code fail in different ways, so they got different names.

Not verified: whether the automatic step still runs. Two of the busiest client backends have no spec file at all.

## Content angle

"Document the endpoint" hides two opposite jobs: saying what it should do and saying what it does. An agent given the first job with the method of the second will invent the missing values.
