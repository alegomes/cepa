---
id: harness-telemetry
name: Telemetry of the harness itself (`cepa metrics`)
promise: Cepa keeps a record of what its own checks did, so a change to the harness is argued with counts and not with memory.
pain: The harness audits cards, builds and proofs and knows nothing about itself. Whether a check blocks too much, or never, is a matter of who remembers what.
group: session
state: works
evidence: The review "is Cepa worth it" of 2026-12-24 was computed from this record (156,183 events, July to 2026-12-24), and its market comparison found no equivalent in the 22 frameworks read. No measure shows that reading the report changed day-to-day work
evidence_source: docs/strategy-is-cepa-worth-it.md, sections 1 (internal measurement) and 5 (row 7 of the comparison table)
use_30d: 44,389 events written from WeGo repositories and their worktrees (32 kinds of event), 2026-11-30 to 2026-12-30. The report was asked for once there (1 typed /common:metrics)
use_source: ~/.claude/cepa-telemetry/events-2026-11.jsonl and events-2026-12.jsonl, repository names starting with wego- only (Cepa's own tests also write events)
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "common:metrics"}}
  benefit: {not_measured: "no record of a change made because of the report"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one file per month in ~/.claude/cepa-telemetry, the report of cepa metrics in the terminal, and a reminder at session start when nobody has read the report for more than 7 days
pieces:
  - common/hooks/_telemetry.py
  - common/bin/cepa-metrics
  - common/commands/metrics.md
  - bin/features-usage.py (use and benefit per feature, from the same record)
  - common/hooks/session-log.py (records the name of each slash command typed, never the text)
harness_needs: [run a script on each agent action, run a script when the user sends a prompt, write outside the repository]
next_version: keep
next_version_note: First group for Pi. The refusal counts per hook decide which hooks are ported (docs/next-major-version.md, section 5.3).
---
## How it works

1. Every hook (a script the harness runs around an agent action, able to refuse it) calls one small library when something worth counting happens: a refusal, a build result, a proof verdict, a session starting or ending.
2. The library appends one line to a monthly file in the owner's home folder, shared by all repositories. A line carries the time, the kind of event, the repository name and short labels. It never carries a command line, file content or the text of a prompt. If writing fails, the hook carries on as if nothing happened.
3. `cepa metrics` reads the files and prints sessions per repository, share of red builds, refusals by reason, proof verdicts, and how many turns the owner spends before and after the main command of a session. `cepa metrics scorecard` prints three tracked numbers with numerator and denominator.

## Why it exists

Added on 2026-07-11. The library opens with the reason: the harness "collected nothing about its OWN behavior", and "every improvement was anecdotal".

The numbers quoted across the other feature sheets come from here, and `bin/features-usage.py` recomputes them into a dated table in `docs/features/usage/`. One example of a decision it carries: in November and December the refusals came from few families (write locks 8,113, build gate 1,171, idle waiting 825, background builds 245, Maven 97), while the `common` plugin registers 60 hooks. The plan for the next version is to count refusals per hook and port only those that refuse something.

A known trap, found while writing this inventory: Cepa's own test suite writes events too, under repository names such as `tmp*` and `isol-proj-*`. In the 30-day window 7,675 of 72,051 events (11%) came from names that are neither a client repository nor `cepa`. Any count must filter by repository name.

## Content angle

Most agent harnesses measure the agent. Almost none measures itself: how often each guard said no, and whether that no was right.
