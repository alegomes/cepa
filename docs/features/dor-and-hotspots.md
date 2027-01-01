---
id: dor-and-hotspots
name: Checks before parallel work (`cepa dor`, `cepa hotspots`)
promise: Before several sessions start in parallel, one check says which pieces of work are ready and another names the files they will fight over.
pain: Parallel branches look independent until they are merged, and most conflicts come from a couple of files that almost every piece of work touches.
group: session
state: frozen
evidence: The measurement behind them, on the client's repositories. 441 pairs of merges with no file in common gave 0 conflicts. Demanding fully separate file lists would have forbidden 184 of 461 pairs (184 / 461 = 40%), and 132 of those (132 / 184 = 72%) would have merged cleanly. No evidence from use after they were built
evidence_source: docs/spec/planejador-de-lotes-paralelos.md, measurement list at the top
use_30d: not measured
use_source: Terminal commands are not recorded. Their only caller, the maestro plugin (removed on 2026-12-30), had 0 typed commands in WeGo repositories and in cepa from 2026-11-30 to 2026-12-30 (prompt events in ~/.claude/cepa-telemetry)
measure:
  use: {not_measured: "commands typed in a terminal are not recorded"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: READY or NOT-READY per piece of work with the gaps named, and a ranked list of files with a conflict count
pieces:
  - common/bin/cepa-dor
  - common/bin/cepa-hotspots
  - docs/spec/planejador-de-lotes-paralelos.md
  - docs/cepa-cli.md (section Frozen)
harness_needs: [none beyond git and reading files]
next_version: cut
next_version_note: Cut approved on 2026-12-30, not done yet. They only serve the wave plans of maestro, removed that day (tag before-maestro-removal). The measurement is worth keeping as a document.
---
## How it works

1. `cepa hotspots <repo>` replays in memory every pair of real merges in the history that touched a common file, and counts which files came out in conflict. The ranking names the files that collect a contribution from almost every piece of work, such as an API description. With too little history it returns nothing and says why.
2. A plan for parallel work lists those files. `cepa dor <plan.yaml>` (DoR is "definition of ready") then checks each piece of work in a wave: it declares which files it will touch, no two pieces touch the same listed file, the acceptance can be observed from outside, no strategic decision is open, and the build was green at the starting commit.
3. Two pieces that share a listed file are both NOT-READY. Sharing any other file is only a warning.

Both commands only read. `cepa help` lists them last, under a "frozen" heading.

## Why it exists

The spec for planning parallel batches was opened on 2026-08-23, after choosing by hand which backlog items could run side by side. Its measurement gave the rule both tools apply. Conflicts between parallel work ran at about 11 to 13% in the four sets measured, and never happened between work with no file in common. A strict rule of separate file lists would have blocked 40% of pairs, most of which were harmless. So the veto was narrowed to the few files that cause the conflicts.

They were frozen with `maestro` on 2026-10-08.

## Content angle

Parallel agents do not collide at random. In one codebase, two files explained 85% of the merge conflicts, and you can find them from git history before starting anything.
