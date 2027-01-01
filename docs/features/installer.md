---
id: installer
name: Installer with a way back (`bin/install.sh`)
promise: One script puts the repository's version of Cepa to work on the machine, records what it replaced, and can restore the previous version.
pain: An edit to a hook does nothing until the plugins are reinstalled, and an install that dies halfway leaves the machine running a mix nobody chose.
group: session
state: works
evidence: None measured. What is known is that the last install on this machine ended with status ok on 2026-12-30 and recorded the versions it replaced. No count of rollbacks used
evidence_source: ~/.claude/ops/last-install.json
use_30d: not measured
use_source: Only the most recent install is kept (~/.claude/ops/last-install.json, overwritten each time). It would need one line appended per install or rollback
measure:
  use: {not_measured: "only the last install is kept, and it is not in the ledger"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the list of steps in the terminal ending with the rollback point, the record in ~/.claude/ops/last-install.json, and the doctor's warning when the last install did not finish
pieces:
  - bin/install.sh
  - docs/versionamento.md
  - docs/harness-ops.md
  - ~/.claude/cepa-live/ (the fixed folder the plugins are registered from)
  - ~/.claude/ops/last-install.json (what the last install replaced and how it ended)
harness_needs: [install plugins from a local folder by command, a known place where the harness keeps installed plugins]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. Gap 21 of docs/pi-migration.md asks for a Pi package from the same repository and a doctor that knows both. The Claude Code half stays as it is.
---
## How it works

1. `bin/install.sh` copies the list of plugins and each plugin's folder to a fixed folder in the owner's home, and registers Cepa with Claude Code from that copy, never from the folder the script ran in.
2. With `--clean` it also sets the previous installed copy aside (it is renamed, not deleted) before installing, so an edit made without raising a version number takes effect.
3. It writes a record of the versions before, the target and the result. The doctor (the command that checks the installation) reads that record and warns when an install stopped halfway.
4. `--rollback` restores what the last `--clean` set aside and exits.

Two other scripts in `bin/` (`gen-locks.py`, `gen-vendor.py`) are not part of this feature. They keep copies of shared code identical across plugins and are maintenance tools nobody outside the repository sees.

## Why it exists

The record and the rollback were added on 2026-07-22. The backlog item names the chronic pain as "NOT live until reinstall", and sets a rule: a change to hooks or settings changes the ground the next agent stands on, cannot be seen from inside a session, and so needs a minimum route of current state, target, way back and check.

The fixed folder was added on 2026-11-16. The installer's header gives the reason: run from a temporary copy of the repository made by an unattended run, the registration would otherwise point at a folder that is removed later.

No recorded count of failed installs.

## Content angle

Updating the guards that watch your agents is a deployment. It deserves what any deployment gets: a record of what was live, and a rollback.
