---
id: maestro
name: Maestro (parallel sessions in waves)
promise: Plan a set of independent pieces of work into waves, run each piece in its own session at the same time, and merge the results in one action.
pain: One session works on one thing. A backlog of independent items waits in line although nothing stops them from being built side by side.
group: teams
state: removed
evidence: None in favour. Its one run on real work (2026-08-24, 5 parallel sessions in a client backend) exposed four defects, the coordinating session died before the merge step, and the 5 branches were merged by hand. A full wave that lands by itself was never shown
evidence_source: docs/maestro.md at the tag before-maestro-removal, status note at the top
use_30d: 0 typed maestro commands in WeGo repositories and in cepa, 2026-11-30 to 2026-12-30
use_source: prompt events in ~/.claude/cepa-telemetry (no event with a cmd starting with maestro), repositories named wego-* and cepa
measure:
  use: {not_measured: "removed on 2026-12-30, the commands no longer exist"}
  benefit: {not_measured: "removed on 2026-12-30"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a plan file per program under .claude/programs/<name>/, one terminal pane per parallel session, and one merged branch per wave
pieces:
  - maestro/commands/program-plan.md
  - maestro/commands/run.md
  - maestro/commands/resume.md
  - maestro/bin/maestro-gatekeeper
  - maestro/bin/maestro-fork-settings
  - maestro/bin/maestro-poll
  - maestro/bin/maestro-wave-state
  - maestro/bin/maestro-prune
  - maestro/bin/maestro-programs
  - docs/maestro.md
harness_needs: [start several sessions at once from a script, give each its own copy of the repository, answer permission prompts for a session nobody watches, merge branches in order with a build between them]
next_version: cut
next_version_note: Removed on 2026-12-30. The tag before-maestro-removal holds every piece listed here and is the way back (git show before-maestro-removal:docs/maestro.md).
---
## How it works

Historical: the plugin was removed on 2026-12-30. What follows describes it as it was at the tag `before-maestro-removal`.

1. `/maestro:program-plan` turns a list of at least four independent pieces of work into a plan of waves. A check (`cepa dor`, described in its own sheet) refuses pieces that are not ready or that would write to the same shared file.
2. `/maestro:run` opens one real session per piece of the wave, each in its own copy of the repository. A gatekeeper script answers each session's permission requests from a list of rules, since nobody is watching them.
3. When the wave ends, the branches are merged one after another with a build between them, and the next wave starts from the result. `/maestro:resume` picks up a program that stopped.

It depends on a terminal multiplexer called `herdr` to open the sessions.

## Why it exists

It was built to go beyond one team in one session: where the other plugins run one group of agents in a single conversation, this one runs several conversations at once.

It ran once on real work, on 2026-08-24. Five sessions started, and the run exposed four defects: the gatekeeper's configuration in the wrong file, the progress check reading the wrong path, write rules rejected, and the gatekeeper letting writes pass as reads. They were fixed in version 0.4.3, but the coordinating session had died before the merge step and all five branches were merged by hand.

It was frozen on 2026-10-08 with the intention of reusing its parts in the unattended runner. In December that was revoked and it was marked for deletion, "frozen eleven weeks and still in the repository and the README".

## Content angle

Running five agents in parallel was the easy part. The run that tried it ended with a human merging five branches by hand, and the feature was never used again.
