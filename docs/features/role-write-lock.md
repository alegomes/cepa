---
id: role-write-lock
name: Write lock by role
promise: Each agent on the team can write only in its own part of the code, whatever tool it reaches for.
pain: An agent told to stay in its lane edits another layer anyway, or a reviewer quietly fixes the code it was meant to judge. The result looks right, so nobody notices.
group: verification
state: works
evidence: 3,123 shell commands refused in 30 days in the WeGo repositories. 506 (16%) were a write whose target was outside the agent's folders. 2,617 (84%) were refused because the command could not be shown to be harmless, and 1,366 (44%) came from one agent, proof-reviewer. The count shows friction as much as protection
evidence_source: bash_pathlock_deny events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, repositories named wego-* only
use_30d: the same 3,123 refusals, in six WeGo repositories. Refusals of the file-editing tools are not recorded
use_source: bash_pathlock_deny events in ~/.claude/cepa-telemetry
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: bash_pathlock_deny}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent gets a refusal naming the folders it may write to, and corrects itself. The owner sees nothing unless the agent gives up
pieces:
  - build-hex/hooks/path-lock.py
  - build-hex/hooks/bash-path-lock.py
  - build-team/hooks/path-lock.py
  - build-team/hooks/bash-path-lock.py
  - <project>/build-hex.yaml (maps roles to module names)
  - design/hooks/path-lock.py
  - design/hooks/bash-path-lock.py
  - discovery/hooks/path-lock.py
  - discovery/hooks/bash-path-lock.py
  - marketing/hooks/path-lock.py
  - marketing/hooks/bash-path-lock.py
  - docs-topology/hooks/path-lock.py
  - docs-topology/hooks/bash-path-lock.py
harness_needs: [know which agent is calling, refuse a file write before it runs, refuse a shell command before it runs]
next_version: keep
next_version_note: On a harness with no subagents (Pi) each role runs as its own process with its own limits. The 84% refused as "not shown to be harmless" is the part to review before porting.
---
## How it works

1. Each role on the team has a list of folders it may write to: the domain developer writes domain code, the API developer writes the API module, reviewers write only their own report.
2. Before any file edit, a hook (a script the harness runs before an action, able to refuse it) compares the target with the list of the agent that is calling. Outside the list, the edit is refused with a message the agent can act on.
3. A second hook does the same for shell commands, because `sed -i`, a redirect or a one-line Python script writes a file just as well. It refuses by default: a command passes only when it is a known harmless verb or a write inside the agent's folders.

The main session is not locked. `build-solo`, the two-agent topology, has no lock of this kind.

## Why it exists

The first lock covered only the editing tools. A lead whose edit was refused used the shell instead and wrote the same file. The result happened to be correct, so nothing flagged it. A control on one tool and not on its equivalent is not a control, and the shell lock was added.

The shell lock first asked "does this look like a write?". In WEGO-1936 a test engineer had a `cp` refused and reached for `python3 -c "open(...,'w')"`, which did not look like one. Since 2026-09-25 the question is the opposite: "can this be shown to be harmless?".

One more hole closed on 2026-10-16 (WEGO-1948): permission to write outside the role's folders counts only when it is committed in `build-hex.yaml`. Permission written in a prompt or a task file is text, not consent.

## Content angle

Telling an agent "do not touch that folder" works until its edit is refused and it remembers that the shell can write files too.
