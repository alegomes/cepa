---
id: jira-write-lock
name: Jira write lock
promise: Only one agent can change Jira, and every card it creates carries the fields the team's boards filter on.
pain: Any agent with a shell can create or move a card in one line. And Jira accepts a card with no team field, which then appears on nobody's board.
group: integrations
state: works
evidence: 35 cards were created without the two required fields on 2026-09-14 and 2026-09-22, and the owner filled them in by hand. Nothing counted what happened after the lock in the window of the hand reading, because the two hooks recorded nothing then; their refusals are recorded since 2026-12-30
evidence_source: docstring at the top of common/hooks/jira-create-fields-gate.py
use_30d: not measured
use_source: each hook records its refusals as hook_refusal events since 2026-12-30, without the agent, and nothing about the writes it lets through
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: [jira-write-lock, jira-create-fields-gate]}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent that tried gets a refusal telling it to hand the request to the Jira agent, or naming the field that is missing. The owner sees nothing
pieces:
  - common/hooks/jira-write-lock.py
  - common/hooks/jira-create-fields-gate.py
  - common/hooks/_jiramut.py
  - <project>/board-flow.yaml (per project, lists the required fields and their values)
harness_needs: [know which agent is calling, refuse a shell command before it runs, refuse a tool call before it runs]
next_version: keep
next_version_note: Travels with Jira to the second Pi stage. Count its refusals first (none were recorded in the window of the hand reading, they are recorded since 2026-12-30), as section 5.3 asks of every hook before porting.
---
## How it works

1. A shared module (`_jiramut.py`) looks at each shell command and decides whether it would change Jira. It judges by effect and not by the name of the tool, and a command that touches Jira and cannot be read (for example a raw API call whose body is in a file) counts as a change.
2. A hook (a script the harness runs before an action, able to refuse it) lets such a command through only when the caller is `atlassian-expert`, the one agent whose job is Jira, or the owner's own session. Reading is free for everyone.
3. A second hook checks every card creation, by any path, against the list of required fields in the project's `board-flow.yaml`. A card without them, or with a different value, is refused. This one applies to the owner's session too.

## Why it exists

While the only road to Jira was a set of dedicated tools, the rule "one agent writes" held by itself: only that agent had the tools. In August 2026 Atlassian released a command line tool (`twg`), installed and logged in on the owner's machine. A Jira change now arrived as an ordinary shell command, and the four existing checks, which matched on the old tool names, let it through without a word. On 2026-09-24 the Jira agent itself moved to the command line tool, which dozens of agents can also reach, and the lock was written the same day.

The field check came from a separate failure. On 2026-09-14 and 2026-09-22 the Jira agent created 35 cards (WEGO-2273 to 2278 and WEGO-2302 to 2330) without the team and module fields. Its instructions said to read the config first, every time. The request it received did not mention the fields, so it never opened the file. On 2026-09-17, between the two dates, the same agent got it right.

## Content angle

A rule tied to the name of a tool lasted until the vendor shipped a second tool. The four checks were not weakened that day, they were switched off, and nothing said so.
