---
id: build-team
name: Web product team (build-team)
promise: A feature with a screen and a server is planned, built and checked by three leads and six workers, with the frontend and backend developers each kept to their own folders.
pain: A product with both a frontend and a backend does not fit the layered backend team, and the two-agent pair has nobody to think about the product or the user before code is written.
group: teams
state: partial
evidence: None
evidence_source: no measurement exists
use_30d: no session in a WeGo repository used any of its 9 agents in 30 days (0 of 691 token records). One client repository, wego-acesso-frontend, names it as its team
use_source: token_usage events (field por_agente, agents named build-team:*) in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30, and .claude/topology in the repositories under ~/coding/wego
measure:
  use: {source: telemetry, agent: ["build-team:backend-dev", "build-team:engineering-lead", "build-team:frontend-dev", "build-team:planning-lead", "build-team:product-manager", "build-team:qa-engineer", "build-team:security-reviewer", "build-team:ux-researcher", "build-team:validation-lead"]}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a one-page spec, the code, and a final verdict of ready to ship, ready with caveats or blocked
pieces:
  - build-team/agents
  - build-team/commands/plan-build-validate.md
  - build-team/build-team-topology.md
  - build-team/bin/cepa-queue
  - docs/topologies.md
harness_needs: [start a subagent, let a subagent start its own subagents, run several subagents at once, know which agent is calling]
next_version: later
next_version_note: Later for Pi and out of this version (decided without asking in section 7 of docs/next-major-version.md).
---
## How it works

1. The main session writes no code and hands the task to three leads in turn. The planning lead asks a product manager and a user-experience researcher, in parallel, and writes a one-page spec.
2. The engineering lead defines where frontend and backend meet, then gives each side to its developer. Each developer can write only in its own folders (see `role-write-lock.md`).
3. The validation lead asks a test engineer and a security reviewer, and gives one of three verdicts. It never gives a vague one.

It is called by `/build-team:plan-build-validate`. Compared with the backend team there is no review loop per task.

Why partial: it has no bug flow. `board-flow/commands/fix.md` aborts on a project that uses this team, and a queue with a defect has the same problem.

## Why it exists

No recorded incident. Its first commit is from 2026-04-26, the earliest of the teams checked for this inventory. The stated idea, in its instructions, is thinkers that never write and workers that never leave their lane.

## Content angle

The earliest design was the obvious one, a small company of agents with managers. It is also one with no use in the last 30 days, while a pair of agents and a specialised backend team do the work.
