---
id: autonomous-mode
name: Autonomous mode for one session
promise: Tell one session to keep going without asking, and find afterwards a file with every decision it took and why.
pain: You step away from a long task and the agent stops at the first doubt, or decides alone and leaves no trace of what it decided.
group: unattended run
state: frozen
evidence: None. No measurement compares a session in this mode with a normal one
evidence_source: none
use_30d: 0. Nobody typed /common:autonomous-start or /common:autonomous-resume in the WeGo repositories or in cepa. The 10 state files on disk in three WeGo repositories are older, the newest run being dated 2026-08-18
use_source: prompt events in ~/.claude/cepa-telemetry (repositories wego-* and cepa), and docs/autonomous/*/state.yaml under ~/coding/wego
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["common:autonomous-start", "common:autonomous-resume"]}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: docs/autonomous/<run-id>/state.yaml in the project, with one log entry per agent call and one entry per decision
pieces:
  - common/commands/autonomous-start.md
  - common/commands/autonomous-resume.md
  - common/hooks/autonomous-checkpoint.py
  - common/skills/autonomous-mode/SKILL.md
  - docs/autonomous-mode.md
harness_needs: [run a script after each subagent call, inject instructions for the whole session, set an environment variable for the session]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. Zero use in 30 days, and cepa run replaced it by starting one fresh session per item instead of keeping one alive.
---
## How it works

1. `/common:autonomous-start <task>` creates a run id and a state file, switches the session to a rule set (the `autonomous-mode` skill: never ask the user, write down every ambiguous decision with its reason) and hands the task to the team of agents configured for the project.
2. After every call to a subagent, a hook (a script the harness runs around an agent action; this one never refuses anything) appends who was called and what came back to the state file. The main agent cannot forget to do it.
3. If the session dies of full context or of the usage limit, `/common:autonomous-resume` reads the state file in a new session and continues from the last entry.

Not to be confused with `cepa-autonomy`, a small program that answers whether one action is "do and report" or "always ask". It belongs to `/board-flow:decide`.

## Why it exists

No recorded incident. The stated reasons in `docs/autonomous-mode.md` are two: a token limit hit in the middle of a run loses the thread, and decisions taken while the owner is away are forgotten unless something outside the agent writes them down. The command was added on 2026-05-06, almost four months before `cepa run`.

`cepa run` solved the same problem from the other side on 2026-08-30. This mode tries to keep one long session alive and resumable, and someone still has to type the resume. The run treats a full context as the normal end of a process and starts the next one.

## Content angle

The first idea for leaving an agent alone was a mode: "do not ask, write down what you decide". It lost to a plainer idea, which was to stop keeping the session alive at all.
