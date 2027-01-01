---
id: maven-stale-module-guard
name: Stale module guard (Maven)
promise: A test run on one module of a multi-module Java project is refused when it would compile against old copies of the sibling modules.
pain: Tests fail the same way every time, so the failure looks real. The cause is a week-old jar in the local cache, and the agent starts fixing a bug that does not exist.
group: verification
state: works
evidence: In a sample of 366 sessions with a refusal in one client repository, 143 had a source edit after the last full install, so the refusal was protecting something (143 / 366 = 39%), and 187 did not (51%). The second group was then released automatically, on 2026-09-27
evidence_source: the opening text of common/hooks/maven-reactor-guard.py, citing docs/investigations/2026-09-25-stale-e-reactor-no-wego.md
use_30d: 44 refusals in two WeGo repositories, and 15 commands let through because none of their steps compiles (44 + 15 = 59 commands examined and recorded)
use_source: maven_reactor_block and maven_reactor_allow events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, repositories named wego-* only
measure:
  use: {source: telemetry, event: [maven_reactor_block, maven_reactor_allow]}
  benefit: {source: telemetry, event: [maven_reactor_block]}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the Maven command is refused with the corrected command to run
pieces:
  - common/hooks/maven-reactor-guard.py
  - common/hooks/capture-build-result.py
harness_needs: [refuse a shell command before it runs, read the output of a shell command after it runs]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Everyday locks go to Pi First and this one still refuses (97 in November and December), but it serves one build tool. It could ship as an optional rule for Maven projects.
---
## How it works

1. Before a shell command, a hook (a script the harness runs before an action, able to refuse it) checks three things: the command really calls Maven, it selects modules with `-pl` without `-am` (the option that also builds what those modules depend on), and the folder is a project with several modules.
2. If all three hold, the command is refused, and the message gives the same command with `-am`.
3. It lets the command through by itself when no step compiles anything, or when a full install of the project succeeded after the last source edit. A marker in the command (`# stale-ok`) releases it by hand.

## Why it exists

On 2026-07-21 (WEGO-1949) five end-to-end tests were red on the main branch, stable and reproducible. Running them again alone confirmed the wrong reading, "functional bug". The real cause was a jar from 16 July in the local Maven cache, built before a method the tests needed existed. It cost a whole investigation, produced a card blaming a delivered feature, and nearly produced a fix for a bug that was not there. The pattern was already written in the project's README and in the agent's notes, and it happened anyway.

The lock was then too strict. In one client repository 61.9% of refusals were simply retried with the release marker after an install that had already run: the lock was asking for a statement the command history already proved. The automatic releases of 2026-09-27 came from that count.

## Content angle

A test that fails the same way three times in a row feels like proof of a bug. It is only proof that the environment has not changed between the three runs.
