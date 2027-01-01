---
id: discovery
name: Product discovery team
promise: A raw signal from a user becomes a framed problem, a tested assumption and, only if the evidence confirms it, a brief that engineering can build from.
pain: Ideas go straight to the build backlog. Nobody wrote down what would count as proof that the problem exists before looking for that proof.
group: teams
state: works
evidence: None
evidence_source: no measurement exists
use_30d: no session in a WeGo repository used any of its 6 agents in 30 days (0 of 691 token records). One file changed under a docs/discovery folder in that time (wego-product). 16 such files exist on disk in three repositories (7 + 8 + 1)
use_source: token_usage events (field por_agente, agents named discovery:*) in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30, and docs/discovery under ~/coding/wego
measure:
  use: {source: telemetry, agent: ["discovery:assumption-tester", "discovery:discovery-lead", "discovery:epic-briefer", "discovery:evidence-auditor", "discovery:opportunity-framer", "discovery:user-researcher"]}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a folder per card, docs/discovery/<card>/, ending in handoff.md, and the card moving across a seven-column board
pieces:
  - discovery/agents
  - discovery/commands/capture.md
  - discovery/discovery-topology.md
  - discovery/board-flow.example.yaml
  - board-flow/commands/advance.md
  - docs/tres-portas.md
harness_needs: [start a subagent, limit where a subagent may write, run a command file as a slash command]
next_version: later
next_version_note: Later for Pi and out of this version (decided without asking in section 7 of docs/next-major-version.md).
---
## How it works

1. `/discovery:capture` records a signal (a complaint, a sales note, an idea) as a card in the first column of a discovery board. Nothing else happens yet.
2. Each time the owner advances the card one column, the agent for that column runs: one writes the problem statement, one summarises the user evidence, one ranks the riskiest assumptions and writes a test for each, with the success criteria declared before the test runs.
3. An auditor reads the collected evidence against those criteria and says confirmed, invalidated or inconclusive. It may not move the bar after the fact.
4. A confirmed card gets a delivery brief, and a linked card on the engineering board. The specification interview (`/common:spec`) finds that brief by itself and offers its content as proposals marked "evidence".

It needs the Jira plugin, since the board is where the card moves.

## Why it exists

No recorded incident. It was added on 2026-05-05 as the step before the build teams: it owns "should we build this, and what exactly", not "how".

## Content angle

The useful rule in the whole flow is one line: write down what would confirm the idea before running the test, and let a different agent do the judging.
