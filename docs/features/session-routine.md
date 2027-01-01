---
id: session-routine
name: One-purpose session (/common:session)
promise: Say what the session is for, answer every question once at the start, and get one report at the end.
pain: Before reaching its purpose a session charged the owner a diagnosis, a cascade of fixes and the routine's confirmations, then more back and forth at the end until it was clear the work was over.
group: session
state: works
evidence: None
evidence_source: no measurement exists
use_30d: 0 uses in WeGo or cepa, 2026-11-30 to 2026-12-30. Over all recorded months it was typed 33 times (32 WeGo, 1 cepa), all between 2026-08-19 and 2026-09-17
use_source: prompt events with cmd common:session in ~/.claude/cepa-telemetry, all months
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:session"}}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: session-routine-guard}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: up to four questions at the start, silence during the routine, one final report and an offer to wrap up
pieces:
  - common/commands/session.md
  - common/hooks/session-routine-guard.py
  - common/hooks/_cmdmeta.py
  - common/bin/cepa-doctor
harness_needs: [refuse a prompt before the agent sees it, read a command's own file, run another command inside the session]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. No use since 2026-09-17. Batches now go through the unattended runner (315 item sessions in WeGo in the same 30 days).
---
## How it works

1. The owner types `/common:session <routine>`, where the routine is a batch command such as proving every card in the review column.
2. The command runs the doctor (Cepa's own health check) and fixes what is mechanical. It then reads the routine's file to find the questions it would ask midway, and asks them all at once, at most four.
3. It runs the routine without interruption. An irreversible choice that shows up is recorded and brought to the final report.
4. A hook (a script the harness runs around an agent action, able to refuse it) refuses the launch when the routine is an interview, such as the specification command, whose next question depends on the previous answer.

## Why it exists

It was added on 2026-08-18, together with the rule "decide instead of asking", after the owner said the confirmations before and after each routine cost him the thread of what the session was for.

The hook covers a contradiction between two rules. This command tells the agent to ask nothing midway, and the specification interview tells it to ask until the scope closes. Without the refusal, four generic questions would be asked at the start and the rest of the specification guessed, in a well-formed file that passes every format check. No incident with a date is recorded for it: the hook's header describes the failure it prevents. It also records that its own first version read an old installed copy of the command and let the call through.

## Content angle

"Ask everything up front" works for a batch job and quietly ruins an interview, where the tenth question only exists because of the ninth answer.
