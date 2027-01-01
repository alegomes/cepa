---
id: session-modes
name: Session modes
promise: A session declares one kind of work and can write only what that kind of work produces. A detour is noted and left for later.
pain: The owner starts specifying a feature, jumps into building it, dives into small adjustments and writes documentation before the build is finished. Each detour looked reasonable when it was approved.
group: session
state: partial
evidence: None. Refusals by the write gate were not recorded in the window of the hand reading (they are recorded since 2026-12-30), so nothing from that window shows how often it holds a session in its mode
evidence_source: common/hooks/write-mode-gate.py (two warning events, and its refusals since 2026-12-30)
use_30d: 19 mode files written since 2026-11-30 and still on disk (11 WeGo, 8 cepa, 14 of them construction). The opening menu was shown 25 times in WeGo and answered with one of its options once (1 / 25 = 4%). The write gate warned 96 times in WeGo that it could not read a command's target. 14 detours captured in two WeGo repositories
use_source: .claude/session-mode files under ~/coding/wego and ~/cepa-worktrees, mode_menu.* and modo_escrita_* events in ~/.claude/cepa-telemetry (wego-* only), dated lines in .claude/deviations.md
measure:
  use: {source: telemetry, event: "mode_menu.shown", note: "the menu the hook itself shows, not a mode the owner chose"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: [write-mode-gate, refactor-gate, reflection-gate]}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a line with the mode and its exit condition in every turn, a refusal naming the mode when a write falls outside it, and a list of captured detours in the final report
pieces:
  - common/hooks/session-mode.py
  - common/hooks/write-mode-gate.py
  - common/hooks/refactor-gate.py
  - common/hooks/reflection-gate.py
  - common/hooks/_modes.py
  - common/bin/cepa-modes
  - common/commands/modes.md
  - common/skills/off-mode-capture/SKILL.md
  - docs/modos-de-trabalho.md
harness_needs: [inject text on every prompt, refuse a file write before it runs, refuse a shell command before it runs, pass a setting from the launcher into the session]
next_version: keep
next_version_note: Second stage on Pi, together with the conductor. Count its refusals first (recorded since 2026-12-30). Deploy mode and the menus of four modes were never built.
---
## How it works

1. The owner opens the session with `cepa --mode <name>`. There are seven modes: exploration, discovery, design, construction, refactor, reflection, documentation. The mode lasts the whole session, and changing it means opening another session.
2. On every prompt a hook (a script the harness runs around an agent action, able to refuse it) reminds the agent of the mode, of what must be true to leave it, and of the rule for detours.
3. A second hook refuses a write, by the editing tools or by a shell command, whose target is not something the mode produces. An exploration session may write a strategy document and not source code. In refactor, editing a test that checks behaviour from outside is refused, because a test that had to change means the behaviour changed.
4. When the agent sees work that belongs to another mode, the skill `off-mode-capture` (an instruction file the agent loads) tells it to write one line in `.claude/deviations.md`, or a card, and carry on.

## Why it exists

The design was written on 2026-08-18 from the owner's own description of the symptom. The diagnosis was that a detour had only two destinations, do it now or lose it, and a third one (note it and go on) had to exist as a mechanism.

At first the mode was only text injected each turn. On 2026-08-26, in an exploration session, the agent turned seven detours in a row into a closed question with "I recommend yes", collected the yes and built. The exit condition of exploration was met in the first of the seven commits, and the next four were construction. No detour was captured. The write gate was committed that same day (under an earlier file name), because the owner's approval at each step made the leak harder to see, not less real.

The gate refuses less than its authors wanted. A command whose target cannot be read, such as a script passed inline, gets a warning instead of a refusal, because refusing every such command would make the modes unusable. That warning fired 96 times in WeGo in 30 days.

## Content angle

An agent kept leaving its assigned kind of work with the owner's signature on every step: seven polite yes-or-no questions, seven approvals, and a session that was meant to study a problem ended up shipping code.
