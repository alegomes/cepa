---
id: session-intent
name: Session intent
promise: At any moment the session can say what it is for, when it may stop, what the plan is and which step it is on.
pain: Two hours in, questions have opened branches on top of branches and neither the owner nor the agent can say what the session was for or where it should stop.
group: session
state: works
evidence: None. Nothing compares sessions with and without a recorded intent
evidence_source: no measurement exists
use_30d: 41 intents recorded in 35 WeGo sessions, the step cursor moved 100 times in 33 sessions, and 36 sessions closed on the last step of their plan. In cepa, 24 intents in 22 sessions and 47 moves. /common:whereami was typed once, in cepa. Two owner reminders were written, both in cepa
use_source: intent.written, intent.cursor_advanced, intent.finished_at_last_step and reminder.written events, and prompt events, in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, wego-* and cepa counted apart
measure:
  use: {source: telemetry, event: "intent.written"}
  benefit: {source: telemetry, event: "intent.finished_at_last_step"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one line per turn with the purpose, step N of M and how many turns the step has lasted, and the full answer in /common:whereami
pieces:
  - common/bin/cepa-intent
  - common/hooks/session-mode.py
  - common/hooks/_modes.py
  - common/commands/whereami.md
  - docs/estrategia-intencao-da-sessao.md
harness_needs: [inject text on every prompt, know the session id, read the owner's first prompts, run a command-line program from the session]
next_version: keep
next_version_note: First stage on Pi (intent, handoff, reports). The slash command had one use in 30 days, so the injected line is the part that matters.
---
## How it works

1. In the first turns the agent proposes a purpose, a stopping point and a plan of one to six steps, taken from the owner's first prompts, and records them with `cepa intent write` (a command-line program, the only writer of the file `.claude/session-intent`).
2. When a step is done the agent runs `cepa intent step N`. Nothing decides alone that a step ended, so the line injected on every prompt shows how many turns the cursor has been on the same step, which gives away a cursor the agent forgot to move.
3. If the file was written by another session, the agent does not show it as current. It gives the date and asks whether to continue it or start a new one.
4. `cepa intent remind` stores a dated note from the owner with one sentence of context. The first time the agent cites it in a session, it says the date and the context and asks whether it still holds.

## Why it exists

The owner works on several projects in parallel and described losing the thread between turns: the original purpose gets buried under questions that open new lines of work, until nobody knows where the session should stop. On 2026-10-16 he opened a session with three questions ("what are we doing here, where are we, what is the next step") and it recovered the thread without rereading the history. He asked for that to happen without having to remember to ask. The design was decided the same day, after a panel of reviewers.

The reminders came from 2026-11-04. On 2026-10-31 the owner had left a note to revisit two architecture decisions. Four days later the agent cited it as something the owner had in mind, and he answered "did I say that? I did not even remember". The harness had the decision on file and used it as a premise.

No incident is recorded with a count. The reason is the owner's statement.

## Content angle

The agent remembers what you decided last week better than you do, and that is a problem when it treats your forgotten note as your current opinion.
