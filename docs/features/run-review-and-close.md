---
id: run-review-and-close
name: Run review and closing session
promise: When a run ends, the leftovers it can settle alone are settled, and the owner gets only the questions that need a person.
pain: A finished run leaves a 10 MB log, side branches and half-open items, and the terminal ends by pointing at a file instead of saying what to do.
group: unattended run
state: works
evidence: None that measures owner time saved. Known instead, the run of 2026-12-09 ended with 4 decisions, 2 tasks and 4 side branches (23 commits outside the run branch) for the owner to sort by hand, and the closing session was specified the next day to take that work
evidence_source: docs/spec/fechamento-do-run-por-sessao.md, sections "Como chegamos aqui" and "Problema"
use_30d: 74 end-of-run reviews written (41 in five WeGo repositories, 3 of them failed, and 33 in cepa) and 33 closing sessions opened (18 WeGo, 15 cepa), 2026-11-30 to 2026-12-30
use_source: analise events in .claude/queues/*/until/*.jsonl under ~/coding, and prompt events with /common:run-review and /common:run-close in ~/.claude/cepa-telemetry (repositories named wego-* and cepa)
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["common:run-review", "common:until-review", "common:run-close"]}, note: "includes the reviews and closing sessions that the run opens by itself"}
  benefit: {source: runs, event: analise, where: {feita: true}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the file <run>.review.md next to the run record, a Claude session that opens by itself at the end of a run on a terminal, and the line "cepa run land <queue>/<run> --yes" that only the owner types
pieces:
  - common/commands/run-review.md
  - common/commands/run-close.md
  - common/bin/_run_digest.py
  - common/bin/cepa-until-digest
  - common/bin/cepa-run (subcommands digest, close, land, pending, close-dead)
  - docs/spec/fechamento-do-run-por-sessao.md
  - docs/estrategia-fim-do-cepa-until.md
harness_needs: [start an unattended session, start an interactive session with a first prompt, deny named commands to one session, independent reviewer]
next_version: keep
next_version_note: Part of cepa run, which goes to Pi first. The questions it leaves are reviewed before anything is built on it (phase 2 of section 5.3).
---
## How it works

1. A script (`cepa run digest`) picks what to read from the run: the whole record, the final report of each item session, the tail of each build, the current state of each item. It never opens the full log.
2. A read-only session (`/common:run-review`) reads that digest, checks in git whatever it is about to state, and writes `<run>.review.md`: what the owner has to do, as closed questions with a recommendation.
3. On a terminal, the run then opens a closing session (`/common:run-close`). It does by itself every pending action that passes four tests: it can be undone in the local repository, it does not change what the specification asks, it does not contradict a recorded owner decision, and a machine can check the result. Each action is written down with the command that undoes it.
4. What fails a test becomes a closed question. Taking the run branch to `main` is denied to that session: the owner types `cepa run land`, which merges, runs the full build and pushes.

`cepa run pending` lists runs still waiting to land and runs whose supervisor died. `cepa run close-dead` runs the build such a run missed.

## Why it exists

The summary a run printed only counted: so many delivered, so many stuck. On 2026-09-24 the owner's real to-do list was found by hand, in a session opened after the run. Reading the log directly was not an option: the log of the 2026-09-23 run was 10.6 MB, about 2.6 million tokens (10,617,662 bytes / 4 bytes per token), and a reading by search covers what the search found and silently drops the rest. The digest and the review came from that.

On 2026-09-26 the terminal still ended by naming a file, and the owner asked, with the summary on screen, "at the end of the run, what should I do?". On 2026-12-10 the owner wrote that he had lost trust in the final instructions and was opening a session by hand to resolve everything together. The closing session is that session, opened on purpose.

## Content angle

The hard part of an unattended run is not the eight hours alone, it is the first ten minutes after someone comes back. The answer was to let an agent clean up first and ask second, with a written rule for what it may do without asking.
