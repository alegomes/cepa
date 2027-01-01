---
id: design
name: Product design team
promise: A feature brief becomes a design spec that engineering can build from, with the flows, the look, a prototype to show people and a critique that can send it back.
pain: Engineering agents invent the interface as they code. States such as loading, empty and error are forgotten, and each screen gets its own colours and spacing.
group: teams
state: partial
evidence: None
evidence_source: no measurement exists
use_30d: no session in a WeGo repository used any of its 6 agents in 30 days (0 of 691 token records), and no file changed under a docs/design folder. 10 such files exist on disk, in one repository
use_source: token_usage events (field por_agente, agents named design:*) in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30, and docs/design under ~/coding/wego
measure:
  use: {source: telemetry, agent: ["design:design-critic", "design:design-lead", "design:design-system-keeper", "design:prototyper", "design:ux-architect", "design:visual-designer"]}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: files under docs/design/ in the project, a link to a prototype, and a verdict of ship, revise or block
pieces:
  - design/agents
  - design/commands/explore-critique-spec.md
  - design/design-topology.md
  - board-flow/commands/advance.md
harness_needs: [start a subagent, limit where a subagent may write, give one subagent alone the tools of an external service]
next_version: later
next_version_note: Later for Pi and out of this version (decided without asking in section 7 of docs/next-major-version.md).
---
## How it works

1. `/design:explore-critique-spec` gives the brief to two agents in parallel. One works out how the feature behaves (screens, flows and every state), the other how it looks.
2. A third agent matches every colour, spacing and component against the product's existing design system and turns one-off choices back into reuse.
3. One agent, the only one holding the tools of the slide and mockup services (Gamma and Canva), produces a prototype people can open.
4. A critic that designed none of it checks usability rules, accessibility and consistency, and answers ship, revise or block. Revise goes back to step 1.

It produces documents only, never code.

Why partial: the installer refuses `--topology=design`, so the team's instructions must be copied into the project by hand (`docs/topologies.md` gives the steps).

## Why it exists

No recorded incident. It was added on 2026-06-18 to sit between discovery ("should we build this") and engineering ("how do we build it"), owning what the experience is.

## Content angle

The same separation that works for code, the one who makes it is not the one who judges it, applied to design: the critic agent has no tool to draw with.
