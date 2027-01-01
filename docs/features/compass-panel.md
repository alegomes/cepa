---
id: compass-panel
name: Compass side panel
promise: A panel beside the chat always answers "what are we doing, where are we, what is running", without asking the agent.
pain: In a long session the purpose, the plan and the state of the queues scroll away, and the owner has to interrupt the agent to ask where things stand.
group: session
state: works
evidence: None. No record of how often the panel is open or read
evidence_source: no source. The plugin is enabled in the owner's settings (compass@cepa in ~/.claude/settings.json), which shows it is installed, not that it helps
use_30d: not measured
use_source: Nothing is recorded. It would need an event when the panel opens. The git log shows 4 commits touching compass/ since 2026-11-30
measure:
  use: {not_measured: "opening the panel records nothing"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a 48-column pane titled Compass at the side of Claude Code, and a sound when an unattended run ends or stops at the usage limit
pieces:
  - compass/hooks/register.tsx
  - compass/hooks/epics.ts
  - compass/hooks/queues.ts
  - compass/hooks/intent.ts
  - compass/hooks/mode.ts
  - compass/hooks/build.ts
  - compass/hooks/until.ts
  - compass/hooks/gate.ts
  - compass/sons/fim.wav
  - compass/.claude-plugin/plugin.json
harness_needs: [draw a pane beside the conversation, read files on a timer, play a sound]
next_version: keep
next_version_note: Stays on Claude Code only (docs/pi-migration.md, section 6 and gap 22). Not ported to Pi.
---
## How it works

1. The panel is a plugin written for Claude Code's own interface extensions. It only reads files Cepa already writes in the repository.
2. It shows levels, from the widest to the narrowest: the Epics (large pieces of work split into cycles) with the queue state of each cycle, the repository's queues as a table with one column per state, the session's purpose with its plan and current step, then the session mode, its exit condition, the build state with its age and the count of recorded detours.
3. The last level follows the most recent unattended run: current item, time spent, tally, and how it ended. A sound plays when the run ends or stops at the usage limit.
4. When one of three guards (the build gate, the acceptance gate, the worktree guard) refuses an action, the panel says why in one plain sentence.

## Why it exists

No recorded incident. It was added on 2026-10-19 as a panel with two cards, the queue table and the session's purpose with plan and step, and gained the mode, the build and the run in three more commits the same day. The stated purpose is orientation: the plugin's description calls it Cepa's "orientation panel in levels". It reads the same files as the commands that answer "where am I", so it adds a view and no new state.

## Content angle

The agent knows the plan. The human forgot it forty minutes ago. A side panel that only reads the files the agent already writes closes that gap at no cost in tokens.
