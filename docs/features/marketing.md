---
id: marketing
name: Content production team
promise: A content request becomes a set of commercial texts that all quote the same sourced numbers and have each passed a brand check and a fact check.
pain: Several texts written from the same offer drift apart. One says 30%, another 35%, and a third promises something that is still on the roadmap.
group: teams
state: partial
evidence: None
evidence_source: no measurement exists
use_30d: no session in a WeGo repository used any of its 5 agents in 30 days (0 of 691 token records), and no repository under ~/coding/wego has a docs/marketing folder
use_source: token_usage events (field por_agente, agents named marketing:*) in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30, and a search on disk
measure:
  use: {source: telemetry, agent: ["marketing:brand-style-critic", "marketing:content-lead", "marketing:content-strategist", "marketing:copywriter", "marketing:fact-checker"]}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a folder docs/marketing/<name>/ with one brief (BRIEF.md), one file per text, and a pass or revise report from each of the two checkers
pieces:
  - marketing/agents
  - marketing/commands/brief-write-review.md
  - marketing/marketing-topology.md
  - marketing/brand-rules.example.yaml
harness_needs: [start a subagent, run several subagents at once, limit where a subagent may write]
next_version: later
next_version_note: Later for Pi and out of this version (decided without asking in section 7 of docs/next-major-version.md).
---
## How it works

1. `/marketing:brief-write-review` first has a strategist turn the request into one brief: the audience, the offer, the brand rules and a table of numbers, each with its source. Only this agent may edit the brief.
2. Copywriters write one text each, in parallel, each locked to its own file. A copywriter may not use a number that is not in the table.
3. Two checkers read every text independently. One checks banned words, reserved terms, names that must stay anonymous and claims that run ahead of the roadmap. The other traces every number and claim to a row of the table. Both must pass.

A project can add its own brand rules in a file. Without it the brand checker applies only the general rules and says so.

Why partial: the installer refuses `--topology=marketing`, so the team's instructions must be copied into the project by hand.

## Why it exists

No recorded incident. It was added on 2026-09-26, the newest of the teams, as a flow of brief, writing and review for work that is prose and not code. Whether it needs a Jira board was settled with the owner on 2026-09-27: the board is optional.

## Content angle

The trick for consistent copy from agents is the same as for code: one source of truth that the writers can read and cannot edit, and a checker whose only job is to trace each number back to it.
