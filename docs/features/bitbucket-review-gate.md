---
id: bitbucket-review-gate
name: Pull request gate (Bitbucket)
promise: A branch becomes a reviewed pull request by command, and is merged only after the proof passes. The agent that wrote the code cannot approve or merge it.
pain: The agent that wrote the change pushes it to the main branch itself, or opens a pull request and approves it in the next line.
group: integrations
state: partial
evidence: None. It has not been used enough to show anything
evidence_source: no measurement exists
use_30d: none of its four commands was typed in a WeGo repository in 30 days (0 of 448 typed commands), and no repository under ~/coding/wego has the config file review-gate.yaml. The Bitbucket agent appears in 3 sessions, in 3 repositories
use_source: prompt events and token_usage events (agent review-gate:bitbucket-expert) in ~/.claude/cepa-telemetry, repositories named wego-* only, 2026-11-30 to 2026-12-30, and a search for review-gate.yaml on disk
measure:
  use: {source: telemetry, agent: "review-gate:bitbucket-expert"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the pull request appearing in Bitbucket with a title and description written from the diff, and a refusal when another agent tries to approve or merge
pieces:
  - review-gate/commands/configure.md
  - review-gate/commands/review.md
  - review-gate/commands/open.md
  - review-gate/commands/merge.md
  - review-gate/agents/bitbucket-expert.md
  - review-gate/bin/open-pr.sh
  - review-gate/bin/merge-pr.sh
  - review-gate/bin/_bb-common.sh
  - review-gate/review-gate.yaml.template
  - common/hooks/bitbucket-decision-lock.py
harness_needs: [run a command file as a slash command, start a subagent, know which agent is calling, refuse a shell command before it runs, run a shell script with stored credentials]
next_version: keep
next_version_note: Second for Pi in the migration table. With no use in 30 days and no client repository configured, moving it to later is worth a decision.
---
## How it works

1. `/review-gate:open` runs a cleanliness review on the branch's diff (style, simplification, obvious bugs), writes the title and description from the diff, and asks one agent, `bitbucket-expert`, to open the pull request. That agent calls two scripts shipped with the plugin and never writes its own API call.
2. `/review-gate:merge` runs the proof gate on the same change (see `proof-gate.md`). Only a PROVEN verdict allows the merge, and by default it still stops there and waits for the owner's yes.
3. A hook (a script the harness runs before an action, able to refuse it) watches shell commands. Reading a pull request is free. Approving, merging, declining or requesting changes passes only for `bitbucket-expert` or the owner's own session.

Two more hooks, one refusing a direct push to the main branch and one suggesting a pull request after a push, belong to the same plugin and are described in a separate sheet.

Why partial: only Bitbucket is supported, and `merge` cannot find the open pull request for the current branch by itself (the command file says the helper for that "is not bundled in v1"), so the owner must give the number.

## Why it exists

The plugin was created on 2026-06-10. No recorded incident: the stated reason is that the decision about a pull request should not be taken by whoever wrote the code.

The lock on decisions has a dated cause. Until August 2026 the separation held by obscurity: the only road to Bitbucket was the two bundled scripts, and one agent knew about them. Then Atlassian's command line tool arrived, already logged in, with "approve" and "merge" one line away. The hook's own text counts 18 of the 50 agents in the repository with shell access, including the ones that write code. A second hole lasted until 2026-09-24: a built-in agent with no plugin prefix was treated as the owner's session, so it could approve and merge.

## Content angle

Review by a second party held only because the writing agents did not know how to reach the merge button. A vendor's new command line tool taught all of them in one release.
