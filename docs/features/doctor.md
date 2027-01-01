---
id: doctor
name: Doctor (`cepa doctor`)
promise: Thirty seconds that say whether the Cepa running on this machine is the one you think it is, and fix what needs no decision.
pain: A plugin that did not load, a weeks-old build record or a forgotten copy of the repository is found in the middle of a task, at the worst moment.
group: session
state: works
evidence: None that counts problems caught before they cost a task. What is known is that the voluntary form failed and the check had to be moved to session start (2026-08-17) and then to every launch
evidence_source: common/hooks/_pluginver.py (opening text) and common/bin/cepa (preflight comment)
use_30d: 1 typed /common:doctor in the WeGo repositories, 2026-11-30 to 2026-12-30. The automatic run at each launch is not recorded
use_source: prompt events with cmd common:doctor in ~/.claude/cepa-telemetry, repositories named wego-* only. Measuring the automatic run would need one event per doctor run with the count of warnings and fixes
measure:
  use: {not_measured: "the run at each launch records nothing, and it is the main use"}
  benefit: {not_measured: "problems found are not recorded"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a list of checks marked ok, warning or failure in the terminal, and one line at session start when the installed version is older than the repository
pieces:
  - common/bin/cepa-doctor
  - common/commands/doctor.md
  - common/hooks/_pluginver.py
  - common/hooks/session-registry.py (prints the version warning and the "doctor has not run" reminder at session start)
  - common/bin/cepa (runs the doctor before opening a session, at most once every 12 hours per repository)
harness_needs: [inject text at session start, know where the harness keeps installed plugins, run a script before the session opens]
next_version: keep
next_version_note: First group for Pi. It must learn both installations (the Claude Code marketplace and the Pi package), gap 21 of docs/pi-migration.md.
---
## How it works

1. `cepa doctor` reads the machine and the current repository and never changes a remote system. It checks that the Cepa plugins are enabled, that every hook (a script the harness runs around an agent action, able to refuse it) compiles, that the installed version matches the repository, and then the project: build record, stale copies of the repository (worktrees), expired handoff notes, ports and containers the project declares.
2. Each check prints ok, warning or failure. With `--fix` it applies only the repairs that need no choice and can be undone. Anything that needs a decision is listed under "needs you".
3. The `cepa` launcher runs it silently before opening a session, at most once every 12 hours per repository. Nothing is printed unless something needs the owner.
4. At session start a separate comparison (`_pluginver.py`, a small module shared with the doctor) prints one line when the repository holds a newer plugin version than the installed one. When all is up to date it says nothing.

## Why it exists

The doctor was added on 2026-07-11. Its opening text lists what it was built against: a plugin that did not load (cards created without their custom fields), a `board-flow.yaml` (the file that maps Cepa to the Jira board) copied from another module, a failed build record weeks old, orphan worktrees, stale handoffs after a rename.

A command somebody must remember to run was not enough. The session-start warning was added on 2026-08-17 for the reason written in the module: "nobody runs the doctor precisely when they suspect nothing". The same module names a second case the doctor alone cannot see: the plugins were reinstalled during a session, and that session keeps running the old hooks it loaded when it opened.

No recorded count of incidents avoided.

## Content angle

The most common bug in an agent harness is not in the harness. It is that the version you just edited is not the version that is running, and nothing on screen tells you.
