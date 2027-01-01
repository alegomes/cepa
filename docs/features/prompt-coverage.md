---
id: prompt-coverage
name: Coverage of a command written in prose (`cepa promptcov`)
promise: For a command that is instructions to an agent and not code, it shows which documented behaviours no test is watching.
pain: A prose command has no lines to instrument, so nobody can say how much of it a test exercises, and the proof gate could only mark coverage as assumed.
group: session
state: partial
evidence: None beyond its first case. It let the proof of one item (P1-sweep-mode) stop recording coverage as assumed. Only one command in the repository carries the marks it reads
evidence_source: docs/promptcov.md and a search for the mark pattern in every commands, agents and skills folder (1 file, the wave planner of maestro, removed on 2026-12-30; today only the fixture in tests/fixtures/promptcov carries marks)
use_30d: not measured
use_source: Nothing is recorded. The repository's own test suite runs it (tests/test_cepa_promptcov.py). It would need an event per run with the command file and the result
measure:
  use: {not_measured: "nothing is recorded"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a count such as 4 of 11 marks covered in the terminal, with the list of unwatched marks, and exit code 1 when any mark has no test
pieces:
  - common/bin/cepa-promptcov
  - docs/promptcov.md
  - tests/test_cepa_promptcov.py
  - tests/fixtures/promptcov/command.md (a fixture; no shipped command carries the marks)
harness_needs: [none beyond reading files]
next_version: cut
next_version_note: Cut decided by the owner on 2026-12-30, not done yet. The only marked command belonged to maestro, removed that day. Keep it only if the commands rewritten as SKILL.md files get marks.
---
## How it works

1. The author of a prose command puts a mark in bold before each behaviour that matters, in the form `[family:name]`, for example `[sweep:full-source]`.
2. The regression test for that command repeats the same `family:name` in the name of each check.
3. `cepa promptcov <command.md> <test.py>` compares the two sets and lists every mark in the command that no check mentions.
4. With no marks to measure it says so and exits with an error. It never reports 100% over nothing.

## Why it exists

An item called P1-sweep-mode changed `program-plan`, a command of the `maestro` plugin (removed on 2026-12-30) that was prose an agent follows. The reviewer of the proof gate could not give a clean verdict: the coverage level stayed "assumed", because no tool measured how much of the prose had a check watching it. The spec that item belongs to was opened on 2026-08-23.

The document is explicit about the limit. The tool shows that each marked paragraph has at least one mechanical check. It does not show that the check is right, or that an agent followed the prose in a real session.

## Content angle

How do you measure test coverage of a prompt? Not by line. By paragraph: tag each promised behaviour, and fail when a tag has no test that names it.
