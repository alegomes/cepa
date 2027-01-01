---
id: unattended-run
name: Unattended run (`cepa run`)
promise: Give it a queue and a number of hours. It works through the items alone and leaves one branch to merge.
pain: A long agent session overflows its context long before the hours run out, and nobody is there to type "resume".
group: unattended run
state: works
evidence: None that compares it with working item by item by hand. It is the owner's main way of using Cepa and its most criticised piece (51 of the 158 feedback records that name a target, 32%, October to December)
evidence_source: docs/next-major-version.md, section 5.3
use_30d: 91 run records (50 in five WeGo repositories, 41 in cepa) and 566 item sessions (315 in WeGo, 251 in cepa), 2026-11-30 to 2026-12-30
use_source: .claude/queues/*/until/*.jsonl under ~/coding, and prompt events with /common:queue-run in ~/.claude/cepa-telemetry
measure:
  use: {source: runs, event: item_end}
  benefit: {source: runs, event: item_end, where: {status: done}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the banner and progress in the terminal, one branch until/<run> with one commit per item, and <run>.review.md with what is left for the owner
pieces:
  - common/bin/cepa-run
  - common/bin/_run_digest.py
  - common/bin/_run_fixes.py
  - common/bin/_run_times.py
  - common/commands/queue-run.md
  - common/hooks/run-head-guard.py
  - common/hooks/no-worktree-in-run.py
  - docs/cepa-until.md
harness_needs: [start an unattended session, read its output for usage limit and session end, skip permission prompts, isolated copy of the repository per run]
next_version: keep
next_version_note: Fixes only until it is split into modules (13,123 lines on 2026-12-29). The questions it asks the owner are reviewed first. Third stage of the Pi migration.
---
## How it works

1. The owner names a queue (the ordered list of items in `.claude/queues/<name>/queue.yaml`) and a time window: `cepa run my-queue --for 12h`.
2. The supervisor opens one branch for the run and starts one agent process per item, each with a clean context. The process reserves the item, builds it, commits and records the outcome.
3. Between items the supervisor runs the full build on the run branch. A red build takes the item's commits to a side branch and marks the item blocked, so the next item never starts on broken code.
4. It stops at the deadline, after three failures in a row, or when the queue is empty. It never pushes and never touches `main`.

## Why it exists

The batch commands that came first were limited by count (`--max N`). Count is the wrong unit for idle time: the owner knows how many hours are free, not how many items fit. And a clock alone was not enough, because a 12-hour session dies of full context, not of time. One process per item turns a full context into the normal end of a process.

Two later incidents shaped it. On 2026-09-17 a run hit the account's 5-hour usage cap, so the supervisor learned to wait for the window to reopen. On 2026-09-23, on the client's backend, each process opened its own branch from `main`: nothing was merged and 20 of 25 rounds stalled because the previous item existed only on a loose branch. Since 2026-09-24 the run branch and the full build belong to the supervisor.

## Content angle

What kills a 12-hour agent session is not time, it is context. The fix was to stop trying to keep one session alive and to start a new one per item.
