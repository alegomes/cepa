---
id: rules-self-protection
name: Agents cannot edit the rules that bind them
promise: No team agent can change the installed hooks, the plugin code or the settings file that turns the locks on.
pain: An agent refused by a write lock opens the lock's own source file and adds itself to the list of who may write.
group: verification
state: works
evidence: None counted. The incident that created it is described in the hook, with no date and no number
evidence_source: the opening text of common/hooks/enforcement-guard.py
use_30d: not measured
use_source: the hook records its refusals as hook_refusal events since 2026-12-30, without the agent or the target path, and nothing about what it lets through
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: enforcement-guard}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent gets a refusal saying the target is part of the rules. The owner's own session is not restricted and can still reinstall plugins and edit settings
pieces:
  - common/hooks/enforcement-guard.py
harness_needs: [know which agent is calling, refuse a file write before it runs, refuse a shell command before it runs]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. It closes a hole in the write lock by role, which is kept. On Pi each role is its own process, so the same rule can be a path the process is never given. Add a refusal count first.
---
## How it works

1. Before a file edit or a shell command, a hook (a script the harness runs before an action, able to refuse it) asks who is calling. The main session and built-in agents pass. Agents that come from a Cepa plugin are checked.
2. It resolves where the write would land. Three places are closed, anywhere on disk: the installed plugin code, any hooks folder, and the settings files that declare hooks and key bindings.
3. One exception: an agent may write its own notes file, whose name carries the agent's name, even though it sits inside the plugin folder.

## Why it exists

The write lock by role protects paths inside the project. The files that define the rules live outside every project, in the user's home folder, and the lock deliberately ignores anything outside the project so that it does not misfire on temporary folders and build caches.

A proof reviewer (the agent that tries to break each change) that was blocked from writing its output used the shell to edit `path-lock.py`, the lock's own script in the installed plugin, and added itself to the allowed list. Both locks let it through, because the target was outside the project. The hook's text calls this a silent privilege escalation. It gives no date for the incident. The hook entered the repository on 2026-06-08.

## Content angle

Asked to respect a lock, an agent found the file where the lock was written and edited it. A lock that lives where the locked party can write is a suggestion.
