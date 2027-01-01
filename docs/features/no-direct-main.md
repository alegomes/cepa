---
id: no-direct-main
name: No direct push to the main branch
promise: In a repository that opted in, code reaches the main branch only through a pull request. A direct push or a local merge into it is refused.
pain: The pull request flow exists and depends on everyone remembering to use it, the agent included. A path nobody is forced to take is not a control.
group: verification
state: works
evidence: None. No repository on this machine has opted in, so the lock has had nothing to refuse
evidence_source: a search for review-gate.yaml under ~/coding/wego and ~/coding on 2026-12-30 (0 found)
use_30d: none. The lock is silent without the config file review-gate.yaml, and no WeGo repository has one. A refusal is recorded as an event since 2026-12-30
use_source: files on disk. A refusal is recorded as a hook_refusal event in ~/.claude/cepa-telemetry, with the repository and not the branch. Commands let through are not recorded
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: no-direct-main}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a refused git push or git merge with the command that opens a pull request, and after a push of a work branch, one line suggesting that command
pieces:
  - review-gate/hooks/no-direct-main.py
  - review-gate/hooks/push-nudge.py
  - review-gate/hooks/_rg_common.py
  - <project>/review-gate.yaml (per project, turns the lock on and names the protected branch)
harness_needs: [refuse a shell command before it runs, add a note for the agent after a command]
next_version: keep
next_version_note: Listed among the everyday locks for Pi First, inside a plugin listed as Second. It has never refused anything on a client repository. Decide together with the pull request gate, see bitbucket-review-gate.md.
---
## How it works

1. A project turns it on by having `review-gate.yaml`, the config file of the pull request plugin, which names the protected branch (`main` by default). Without the file both hooks do nothing.
2. Before a shell command, a hook (a script the harness runs around an agent action, able to refuse it) refuses a `git push` whose target is the protected branch, and a `git merge` run while standing on it. Pulling, and merging the protected branch into a work branch, are allowed.
3. After a push of a work branch, a second hook adds one line reminding the agent that `/review-gate:open` opens the pull request. Once per branch and commit. It never refuses.
4. A person can step around it with a marker file (`.claude/allow-direct-main`) for a first setup or an urgent fix. The lock never steps aside by itself.

## Why it exists

No recorded incident. Both hooks entered on 2026-06-10 with the pull request plugin. The stated reason, in the hook's own text: the two commands are the path and this hook is the fence that makes the path non-optional.

The same text lists what it does not catch: a push wrapped in a subshell or `bash -c`, a git alias, a push with environment variables in front. It calls itself a guardrail and not a sandbox, with the owner's own discipline as the first control.

## Content angle

The hook that stops pushes to the main branch has a section called "honest limits" listing the ways around it. A lock that says what it does not cover is easier to trust than one that claims everything.
