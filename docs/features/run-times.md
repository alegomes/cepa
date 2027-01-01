---
id: run-times
name: Where the time of a run went
promise: After a run, see how long each item took, how much of that was the build, and how this run compares with the last ten.
pain: Everyone guesses where the hours go. The guess was "the build" when it was idle waiting, and later "the agents" when it was the build.
group: unattended run
state: works
evidence: The measurement changed decisions twice. In August it showed 19% to 52% of five sessions spent blocked in waiting loops, which a hook now refuses. In December it showed the supervisor's builds took 59% of run time (708,654 / 1,199,177 s over 34 runs), which led to the build per batch
evidence_source: the docstring of common/bin/cepa-clock, and docs/spec/_archive/tempos-do-run.md, section "Problema"
use_30d: not measured for the command. The data it reads is there, 144 forecast records in WeGo runs and 104 in cepa, and item records carry each agent's time
use_source: estimativa and item_end events in .claude/queues/*/until/*.jsonl under ~/coding. Only "cepa clock --emit" writes an event (clock_breakdown). Counting calls would need one from "cepa run times" and plain "cepa clock"
measure:
  use: {not_measured: "cepa run times and plain cepa clock record nothing, only cepa clock --emit writes an event"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a Time panel at each item launch and at the end of a run, "cepa run times" for one run or for the latest runs side by side, and "cepa clock" for one interactive session
pieces:
  - common/bin/_run_times.py
  - common/bin/_run_fixes.py
  - common/bin/cepa-run (subcommand times)
  - docs/spec/_archive/tempos-do-run.md
  - common/bin/cepa-clock (where the wall-clock time of one session went)
harness_needs: [read a session's transcript with a time per tool call and per subagent]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Gap 14 of the Pi migration is a reader for Pi's session files, which this needs for the time per agent.
---
## How it works

1. The run record already has a time for every event. A small module adds them up per item: start, end, time in agent sessions (every attempt), time in builds. A build that checked several items is counted once in the run total.
2. From the transcript of each item session it reads how long each agent of the team worked.
3. `cepa run times` with no target lists the latest runs of the repository, one line each. Next to the time it shows a hint of quality: how many later commits whose subject starts with "fix" changed lines that the run wrote.
4. Before each item the run prints a forecast: how long this item should take, given the earlier ones, and whether it will miss the deadline.

`cepa clock` is the older sibling, listed as a piece of the telemetry sheet (`harness-telemetry`). It does the same for one interactive session and separates blocked waiting from build time.

## Why it exists

Until 2026-08-26 nobody knew where the time of a long routine went, and the going guess was "build". The first measurement, over five recorded sessions, showed blocked waiting at 19% to 52% of the clock and build at 6% to 16%. That is the origin of `cepa clock`.

On 2026-12-16 the owner asked for the start and end of each item on screen, and for the time of each stage to be kept "to speed up the process without losing quality". The starting measurement over the 34 runs finished since 2026-11-15: 333 hours in total, 59% in the supervisor's builds and 37% in item sessions (439,381 / 1,199,177 s).

## Content angle

Twice the team was sure where the agent's hours went, and twice the stopwatch disagreed. Speed next to a count of later fixes is the honest version of the number: a fast run that needed five fixes was not fast.
