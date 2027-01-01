---
id: build-hex-team
name: Backend team with leads and workers (build-hex)
promise: A story on a layered Java backend is planned, built and checked by a team in which no agent both writes a change and approves it.
pain: One agent doing everything mixes the layers of the architecture, and passes its own work.
group: teams
state: works
evidence: None that it beats a pair of agents. The leads and the reviewers around the proof gate take 41% of the tokens (14% coordination + 27% reviewers), and nobody has measured whether the result is better. A bench to compare it with build-solo and with plain Claude Code was specified on 2026-12-24 and has not run
evidence_source: docs/spec/bancada-de-medicao.md (section Problema) and docs/strategy-is-cepa-worth-it.md, section 2.4
use_30d: 246 sessions in five WeGo repositories used at least one of the 13 team agents, 2026-11-30 to 2026-12-30. Together they took 42.2% of the tokens spent there (2,158,980,556 / 5,121,121,602)
use_source: token_usage events (field por_agente, input + output + cache tokens, agents named build-hex:* except proof-reviewer) in ~/.claude/cepa-telemetry, repositories named wego-* only
measure:
  use: {source: telemetry, agent: ["build-hex:adapter-dev", "build-hex:api-dev", "build-hex:code-reviewer", "build-hex:domain-dev", "build-hex:engineering-lead", "build-hex:epic-author", "build-hex:integration-analyst", "build-hex:planning-lead", "build-hex:product-manager", "build-hex:qa-engineer", "build-hex:refactor-advisor", "build-hex:security-reviewer", "build-hex:validation-lead"]}
  benefit: {not_measured: "no comparison with a smaller team is recorded"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one commit per task on the branch, and a verdict file per item in docs/validation/<item>.yaml saying ready or blocked
pieces:
  - build-hex/agents (13 team agents; the 14th file, proof-reviewer.md, belongs to the proof gate)
  - build-hex/commands/plan-build-validate.md
  - build-hex/build-hex-topology.md
  - build-hex/build-hex.example.yaml
  - docs/topologies.md
  - <project>/build-hex.yaml (maps each role to a module name)
  - common/hooks/lead-no-worktree.py (refuses a lead started in an isolated copy, where it loses the tool to delegate)
harness_needs: [start a subagent, let a subagent start its own subagents, run several subagents at once and get their results in the same turn, know which agent is calling]
next_version: keep
next_version_note: Second for Pi (stage 5). The bench decides first whether the canonical model carries the full team or a short one.
---
## How it works

1. The main session writes no code. It hands the story to three leads in turn. The planning lead and its three workers write a one-page spec.
2. The engineering lead splits the story into small tasks and gives each to the worker that owns that layer: domain, API or adapters. Each worker can write only in its own folders (see `role-write-lock.md`).
3. Every task goes through the same loop before the next one starts. A test engineer looks for gaps and must paste the literal "BUILD SUCCESS" line, an advisor lists code debt, and a code reviewer approves or rejects. A rejection goes back to the worker.
4. The validation lead runs the full build and a security review and gives the final verdict.

The team is called by `/build-hex:plan-build-validate`, usually from inside a queue run and not typed by hand.

## Why it exists

No recorded incident for the first version (first commit 2026-05-03). The stated reason, in `docs/topologies.md`, is the layout of the backends it serves: five modules (domain, application, API, infrastructure, bootstrap) with dependencies pointing inward, and a team whose workers and quality loop are tuned for that layout.

What is recorded is the cost of the hierarchy. A measurement on 2026-08-26 over five real runs found 912 minutes (15 hours) spent in commands that did nothing, between 19% and 52% of each run's clock, almost all of it leads waiting for a worker. Compiling, which everyone took for the bottleneck, was between 3% and 17%. Runs without leads had no waiting at all.

A second measurement, on the run `until/2026-10-15-1946` of a client backend, found the cause: a lead that starts a worker in the background never receives the result, because the notice goes to the session at the top. The owner's session had to wake the leads by hand 10 times in 5 rounds, and one item cost US$ 22.54, 41.8% of the run. Leads now wait for their workers in the same turn.

## Content angle

The team of agents spent up to half of each run waiting, and the build everyone blamed took 3% to 17%. The hierarchy costs 41% of the tokens, and whether it buys anything is still an open measurement.
