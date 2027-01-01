---
id: wrap-up
name: Wrap-up
promise: One confirmation ends the session. The work is committed, the handoff is written, the branch is merged and pushed, and the session copy is removed.
pain: Every session ended with the same five requests typed by hand (commit, merge, push, handoff, exit), and a forgotten one left work stranded on a branch.
group: session
state: works
evidence: None that compares it with closing by hand. The 57 uses spread over six WeGo repositories (26 in the billing backend alone), and 3 feedback records name the command, September to December
evidence_source: prompt events in ~/.claude/cepa-telemetry and the field alvo in ~/.claude/cepa-feedback/feedback-2026-*.jsonl
use_30d: typed 57 times in the WeGo repositories and 18 times in cepa, 2026-11-30 to 2026-12-30. The check on "safe to exit" refused 0 times in WeGo and once in cepa
use_source: prompt events with cmd common:wrap-up and safe_exit_gate events in ~/.claude/cepa-telemetry
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:wrap-up"}}
  benefit: {source: telemetry, event: safe_exit_gate, where: {bloqueou: true}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one plan to approve, then a final report that ends with "Safe to exit", and the session branch gone from the list of copies
pieces:
  - common/commands/wrap-up.md
  - common/hooks/safe-exit-gate.py
  - common/hooks/_dirt.py
  - common/hooks/worktree-guard.py
  - common/hooks/session-registry.py
  - common/hooks/session-next.py
harness_needs: [stop the agent from finishing, read the agent's final message, run a script at session end, run git from the session]
next_version: keep
next_version_note: Not named in the Pi table. It is the command that closes worktrees and writes handoffs, both in the first stage, so it goes with them.
---
## How it works

1. `/common:wrap-up` reads the state of the session branch and shows one plan. The owner approves once.
2. It commits, writes the handoff (the file the next session resumes from), merges the session branch into the branch it came from, pushes and marks the session copy for removal. Work the session proposed and did not build goes into a queue.
3. Three checks can still stop it midway: a build that is not green, another live session holding either branch, and a merge conflict.
4. The session copy is removed only after the last turn, by the hook that runs at session end, and a hook (a script the harness runs around an agent action, able to refuse it) refuses a final message that says "Safe to exit" while the main clone has uncommitted files.

## Why it exists

The command was committed on 2026-06-12 to replace the five requests typed at the end of each session.

Removal is deferred because of a trap. Removing the folder the session is running in makes the harness fail on the next hook, which can no longer start a shell there.

The check on "Safe to exit" came from 2026-11-05. A wrap-up closed with that sentence while a queue file was modified and uncommitted in the main clone, and the unattended runner refused to start there right after. Two rules contradicted each other in the owner's daily sequence, so the check now uses the runner's own definition of an unclean clone.

## Content angle

The end of a session is five small chores, and the one that gets forgotten is the one that strands the work. Chaining them behind one yes is only safe if each chore keeps its own right to stop the chain.
