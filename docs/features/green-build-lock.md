---
id: green-build-lock
name: Green build lock
promise: A commit, push or pull request is refused while the last recorded build is red, out of date, or ran only part of the tests.
pain: The agent says "the fix is in" after looking at the diff, not after running the build. The claim is believed, and the break shows up later in CI.
group: verification
state: works
evidence: 668 commits or pushes refused in 30 days in the WeGo repositories. 312 (312 / 668 = 47%) had a green build that ran only some tests, 232 (35%) a red build, 83 (12%) a build older than the last edit, 27 (4%) a green run with zero tests, 14 (2%) no build at all before a push. Nothing records how many of these would have reached the main branch broken
evidence_source: gate_block events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, repositories named wego-* only
use_30d: 5,863 build results recorded in eight WeGo repositories (3,392 green, 2,369 red, 102 green with zero tests, so 2,369 / 5,863 = 40% red), 668 refusals and 376 warnings
use_source: build_result, gate_block and gate_warn events in ~/.claude/cepa-telemetry, counted on 2026-12-30
measure:
  use: {source: telemetry, event: build_result}
  benefit: {source: telemetry, event: gate_block}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the commit is refused with the reason and, for a red test, the names of the failing classes. The state is in .claude/last-build.json
pieces:
  - common/hooks/gate-advance.py
  - common/hooks/capture-build-result.py
  - common/hooks/mark-build-stale.py
  - common/skills/green-or-revert/SKILL.md
  - docs/green-or-revert.md
harness_needs: [read the output of a shell command after it runs, see which file an edit touched, refuse a shell command before it runs]
next_version: keep
next_version_note: First stage of the Pi migration ends with this lock working there (a red build refuses the commit). Listed under verification, Pi First.
---
## How it works

1. After every build or test command, a hook (a script the harness runs around an agent action, able to refuse it) reads the output and writes the result to `.claude/last-build.json`, the file that holds the state of the last build. The agent cannot write that result itself.
2. After every edit to production code, a second hook marks that file as out of date.
3. Before `git commit`, `git push`, a pull request or a deploy, a third hook reads the file. Red, out of date, or green with zero tests run: refused. A push with no build on record is refused too. A commit with no build on record passes with a loud warning.
4. Two cases are judged apart. A commit holding only a failing test passes, because writing the red test first is the rule. A green build that used a test filter does not cover a commit whose tests the filter skipped.

## Why it exists

The failure it was built for, as written in `docs/green-or-revert.md` (a document describing the lock): the agent edits code, is asked "is it working?", looks at `git diff`, and answers yes. The lock entered the repository on 2026-05-13. No single dated incident is recorded for that first version.

The later cases are dated. On 2026-10-02 the lock learned to collect builds that ran in the background, because the client's full build takes about 25 minutes and its result was never being recorded. On 2026-11-04 four items (WEGO-2511, 2513, 2514, 2515) could not commit the red regression test that the test-first rule asks for, so that one shape of commit was let through. On 2026-11-21 a build filtered to one test class went green and released a commit while another test of the same change was red.

## Content angle

The most common reason a commit was refused was not a red build. It was a green one that had run only the tests the agent chose to run (47% of refusals).
