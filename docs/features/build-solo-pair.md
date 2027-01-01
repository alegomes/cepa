---
id: build-solo-pair
name: Two-agent pair (build-solo)
promise: One agent builds and another reviews, and an item cannot close without the reviewer's written verdict.
pain: A full team of leads and workers is too heavy for a small change, and a single agent reviewing its own work is no review.
group: teams
state: works
evidence: None that compares it with the large team or with plain Claude Code. It is arm B of the bench specified on 2026-12-24, which has not run
evidence_source: docs/spec/bancada-de-medicao.md
use_30d: in the Cepa repository, the builder ran in 163 sessions and the reviewer in 195, taking 23.7% of the tokens spent there (470,502,889 / 1,981,248,247), and 47 verdict files were written. In the WeGo repositories it ran in 1 session
use_source: token_usage events (field por_agente, agents build-solo:pair-dev and build-solo:pair-reviewer) in ~/.claude/cepa-telemetry, repository cepa and repositories named wego-* counted apart, 2026-11-30 to 2026-12-30, and docs/pair-review in this repository
measure:
  use: {source: telemetry, agent: ["build-solo:pair-dev", "build-solo:pair-reviewer"]}
  benefit: {not_measured: "the pair reviewer's verdicts write no event"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one file per item, docs/pair-review/<item>.yaml, with OK, OK-WITH-NOTES or NEEDS-FIX, committed with the change
pieces:
  - build-solo/agents/pair-dev.md
  - build-solo/agents/pair-reviewer.md
  - build-solo/commands/plan-build-validate.md
  - build-solo/commands/reproduce-fix-verify.md
  - build-solo/build-solo-topology.md
  - build-solo/bin/cepa-queue
harness_needs: [start a subagent, give a subagent a fixed tool list, run the project's tests and read the result]
next_version: keep
next_version_note: First for Pi. If the bench shows it matches the large team, it becomes the default team of the canonical model.
---
## How it works

1. The main session hands the task to `pair-dev`, the agent that writes the code. The task description is the plan: there is no spec file and no lead.
2. `pair-reviewer`, an agent with no editing tool, reads the change and writes its verdict to one file. A "needs fix" goes back to the builder once. A second one blocks the item.
3. The main session runs the project's full test suite itself and commits. The queue refuses to mark an item done when code changed and the verdict file is missing.

The pair has no write lock by folder (see `role-write-lock.md`). The reviewer is kept read-only by the tools it is given.

## Why it exists

The pair itself has no recorded incident. It was the small option from the start, for one-file changes.

Its commands have a date. The queue runner sends each item to the build command of the project's team. On 2026-09-25 the Cepa repository had no file saying which team it used, and the pair had no build command, so an unattended start aborted at its first step. Both were added that day, and Cepa has been built by the pair since.

`docs/topologies.md` still lists the pair as having no commands.

## Content angle

Cepa builds itself with its smallest team, two agents, while its client work runs on fourteen. Nobody has yet measured which of the two delivers more proven items.
