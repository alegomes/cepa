---
id: investigate
name: Read-only investigation
promise: Ask whether something is broken, duplicated or missing and get a written answer that cites file and line, ends in one of four conclusions, and changes no code.
pain: Asking an agent "is this wrong?" tends to end with the agent changing the code before anyone agreed there was a problem.
group: teams
state: works
evidence: None. No record says how often its conclusion was right
evidence_source: no measurement exists
use_30d: never typed in a WeGo repository in 30 days (0 prompt events). One report was added to a docs/investigations folder in that time (wego-assinatura-backend, commit of 2026-12-28), and nothing ties it to this command. 34 reports exist on disk in all (22 + 12, two repositories)
use_source: prompt events with build-hex:investigate in ~/.claude/cepa-telemetry (repositories named wego-* only), and docs/investigations under ~/coding/wego
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "build-hex:investigate"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a report in docs/investigations/<name>.md and one line of conclusion in the session
pieces:
  - build-hex/commands/investigate.md
  - build-hex/agents/engineering-lead.md
  - build-hex/agents/integration-analyst.md
harness_needs: [run a command file as a slash command, start a subagent with read-only tools]
next_version: later
next_version_note: Destination confirmed by the owner on 2026-12-30. It exists only for build-hex and was not typed once in 30 days.
---
## How it works

1. The owner asks one question or states one suspicion, for example "these two endpoints look duplicated".
2. A lead reads the code, and for questions about an API contract passes the reading to a specialist. Every claim in the report cites file and line.
3. The report ends in exactly one conclusion: not an issue, a bug (go to the bug flow), real work that is not a bug (go to the build flow), or a design decision with the options and their trade-offs.

No code changes, no tests, no commits. The command answers the question asked and does not grow into an audit.

## Why it exists

No recorded incident (first commit 2026-05-06). The stated reason is in the command file: the other two flows assume you already know what the work is. This one is for when you do not, and it keeps "find out" apart from "fix".

## Content angle

The hardest instruction to give a coding agent is "only look". A flow whose single output is a report with one of four endings is a way to make looking a finished job.
