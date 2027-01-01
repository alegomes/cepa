---
id: session-worktrees
name: One copy of the repository per session
promise: Two sessions open on the same project never write over each other, and the owner does not have to think about it.
pain: Two agent windows in the same folder share one copy of the code and one build status. The last one to write wins, in silence.
group: session
state: works
evidence: None that counts collisions avoided. What is known is that the guard against deleting another session's copy refused nothing in the 30 days (0 worktree_remove_block events, 4 in all since October, all in the cepa repository)
evidence_source: worktree_remove_block events in ~/.claude/cepa-telemetry, all months
use_30d: 66 of 846 session starts in the WeGo repositories were on a session branch (66 / 846 = 8%), over 42 distinct branches. In cepa, 117 of 594 (20%). 28 copies cleaned up automatically (20 WeGo, 8 cepa). The six worktree slash commands were typed 0 times
use_source: session_start, worktree_auto_clean and prompt events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, repositories named wego-* and cepa counted apart
measure:
  use: {not_measured: "a session copy shows only in its branch name, which has no fixed value"}
  benefit: {source: telemetry, event: worktree_remove_block}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a folder ~/cepa-worktrees/<repo>-<name> on branch session/<name>, a warning at session start when another live session shares the folder, and a reminder of copies that still hold unmerged work
pieces:
  - common/bin/cepa
  - common/hooks/session-launch.py
  - common/hooks/session-registry.py
  - common/hooks/session-heartbeat.py
  - common/hooks/session-activity.py
  - common/hooks/session-subject.py
  - common/hooks/session-label.py
  - common/hooks/session-worktrees.py
  - common/hooks/seed-worktree.py
  - common/hooks/worktree-guard.py
  - common/hooks/worktree-remove-guard.py
  - common/hooks/_wtlib.py
  - common/commands/worktree-start.md
  - common/commands/worktree-merge.md
  - common/commands/worktree-discard.md
  - common/commands/worktree-list.md
  - common/commands/worktree-label.md
  - common/commands/worktree-rename.md
harness_needs: [run a program before the session starts, run a script at session start and end, run a script on every prompt, know the session id, refuse a shell command before it runs]
next_version: keep
next_version_note: First stage on Pi (worktree commands). The six slash commands had no use in 30 days, since the launcher opens the copy and wrap-up closes it, so they are the part to shrink.
---
## How it works

1. The owner starts a session with `cepa` (the launcher, a shell script that starts the agent). If another live session already sits in that folder, the launcher creates a git worktree (a second checked-out folder of the same repository, on its own branch `session/<name>`) outside the repository and starts the session there. Files git ignores, such as `.env`, are copied in.
2. A registry keeps one entry per live session, refreshed on every prompt. Merging a session branch is refused while another live session holds either side, and a hook (a script the harness runs around an agent action, able to refuse it) refuses a raw `git worktree remove` or `git branch -D` aimed at a live session.
3. At each session start, copies with no changes and no commits whose session is dead are removed. Copies with unmerged work are listed as a reminder. Before any removal, plans and proof files that git ignores are copied to `.claude/rescued/` in the main clone.
4. A copy ends in a merge (`/common:worktree-merge`, or `/common:wrap-up`) or in a confirmed discard that first shows what would be lost.

## Why it exists

Two windows in the same folder raced on the build status file, on the session log and, when both touched the same file, on the source itself. The registry only warned. The engine and the launcher were committed on 2026-06-06.

Three incidents shaped the guards. On 2026-08-17, in `wego-acesso-backend`, a session doing clean-up ran `git worktree remove` and `git branch -D` on the copy of another session that was still alive. The victim lost its working folder and every hook began to fail. The check existed, but only the slash commands called it, so it moved into a hook on the shell command.

On 2026-11-10 a conversation opened on the 7th was resumed and found its copy and branch gone. The clean-up had judged it dead, because "last seen" was refreshed only at start and on edits, with a 24-hour limit. The registry is now refreshed on every prompt, and a resumed session is told when its copy was removed.

On 2026-12-21 the clean-up learned to remove the empty folder a removed copy leaves behind, keeping its session diary first. That ran 17 times in the 30 days (3 in WeGo, 14 in cepa).

## Content angle

Isolation that the user has to remember to ask for does not get used: in 30 days nobody typed the worktree commands once, and 66 sessions were isolated anyway because the launcher decided.
