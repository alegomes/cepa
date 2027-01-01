---
id: full-build-per-batch
name: Full build by the supervisor, per batch
promise: The next item never starts on code that did not pass the whole test suite, and the suite does not run once per item.
pain: Each agent swears its item is green, but it ran the build before its last change, or only its own module. And one full suite per item can take more of the night than the work.
group: unattended run
state: works
evidence: 33 items declared done failed the supervisor's build in 30 days and left the run branch (9 WeGo + 24 cepa). Whether batching cut build time is not measured since it landed on 2026-12-24; before it, the full build took 13h18 of 49h30 in the last 10 cepa runs (798 / 2970 min = 27%)
evidence_source: volta_vermelha events in .claude/queues/*/until/*.jsonl under ~/coding, and docs/spec/full-build-per-batch.md, section "Problema"
use_30d: in five WeGo repositories, 196 full builds for 188 delivered items (162 green, 34 not), 78 builds postponed to a later item, 9 red returns, and 13 starting points built before the first item (6 of them red). In cepa, 226 builds and 24 red returns
use_source: verify, verify_adiado, volta_vermelha, partida_conferida and item_end events in .claude/queues/*/until/*.jsonl under ~/coding, 2026-11-30 to 2026-12-30
measure:
  use: {source: runs, event: verify}
  benefit: {source: runs, event: verify, where: {verde: false}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: build lines between items in the terminal, a side branch until/<run>-vermelho-<item> holding a red item's commits, and the item back in the queue with the failed test named
pieces:
  - common/bin/cepa-run
  - docs/cepa-until.md (sections "One full build per batch of items" and "The starting point is checked first")
  - docs/spec/full-build-per-batch.md
  - .claude/quick-check (per project, the short check run after each item)
harness_needs: [run the project's tests, throwaway copy of the repository, move commits between branches]
next_version: keep
next_version_note: Part of cepa run. It depends on git and on the project's build, not on the harness.
---
## How it works

1. Before the first item, the supervisor checks that the starting commit passes the full build, unless a record says that exact commit already passed. A red start ends the run with no item started.
2. After each item declared done it runs a short check: the project's quick command plus the tests named after the changed files. A red check sends the item back on the spot.
3. The full build runs once per batch of up to 4 done items (`--batch N`). If it is red, the failed tests run on the commit where each item ended, in order, which names the first culprit.
4. The culprit's commits move to a side branch, the run branch goes back to where it was, and the item returns to the queue with the reason (blocked on the second return). Items after it go back to pending, and what is left of the batch gets a full build of its own before it counts as delivered.

## Why it exists

In the run of 2026-09-23 on the client's backend, one item closed as done with a full build that had run before its last refactor, and the agent whose job is the final build did not run in any of the 5 cards. Since 2026-09-24 the full build belongs to the supervisor, not to the item's agent.

The starting check came from run 2026-12-05-1222, which started on a red `main` and found out 67 minutes later, in the first item's build. Batching came from a measurement on 2026-12-23: 52 builds for 47 delivered items, about 15 minutes of suite each (798 min / 52 = 15.3), against 70 seconds for the quick check.

## Content angle

"The tests passed" is a claim with a timestamp. The run stopped trusting the agent's timestamp and runs the suite itself, and then had to learn to do it once per four items so the checking did not cost more than the work.
