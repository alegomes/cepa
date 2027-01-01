---
id: context-fork
name: Side discussion in its own session
promise: Take a tangent to a separate session and come back with only its conclusion.
pain: A side question settled inside the main conversation stays in its context until the end, burying the thread it interrupted.
group: session
state: frozen
evidence: None
evidence_source: no measurement exists
use_30d: 0 uses. Neither command appears in any recorded month, and no .claude/forks folder exists in the WeGo repositories, in cepa or in the session copies
use_source: prompt events with cmd common:branch or common:return in ~/.claude/cepa-telemetry (July to December), and a search for .claude/forks/stack.yaml under ~/coding/wego, ~/coding/cepa and ~/cepa-worktrees
measure:
  use: {source: telemetry, event: prompt, where: {cmd: ["common:branch", "common:return"]}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a folder .claude/forks with one snapshot and one resolution per side discussion
pieces:
  - common/commands/branch.md
  - common/commands/return.md
  - docs/context-forking.md
harness_needs: [start a second session by hand, read and write files in the project]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. No recorded use. The intent design of 2026-10-16 left routing long detours here to a conditional second cycle.
---
## How it works

1. In the main session, `/common:branch <topic>` writes a snapshot of where the conversation stands, plus the question, and pushes an entry on a stack kept in `.claude/forks/`.
2. In a new session, `/common:branch resume` loads that snapshot, and the side discussion happens there.
3. `/common:return` in the side session writes the conclusion. Typed again in the main session, it brings in only that conclusion and removes the entry from the stack. Forks can be nested.

## Why it exists

No recorded incident. The commands were committed on 2026-05-30 with a stated reason: a session is one growing context with no way to open a frame and close it again, so the only real isolation is another session and a distilled answer.

## Content angle

You cannot un-read a tangent. The only way to keep a long conversation clean is to hold the detour somewhere else and bring back one paragraph.
