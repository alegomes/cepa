---
id: editorial-lint
name: Editorial check for content
promise: Posts and product texts in Portuguese are checked against the owner's style rules as they are written.
pain: The same style rules (no em dash, no corporate social-network tone, no generic hashtags) were taught again in every session, and a whole stock of posts was corrected by hand.
group: session
state: frozen
evidence: None
evidence_source: no measurement exists
use_30d: none. The check is off unless a project has the file .claude/editorial-lint, and no project under ~/coding has it
use_source: a search for .claude/editorial-lint one and two levels under ~/coding on 2026-12-30. The hook records no event
measure:
  use: {not_measured: "the hook records no event"}
  benefit: {not_measured: "the hook records no event"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a warning to the agent right after it writes a content file, followed by the agent's correction
pieces:
  - common/hooks/editorial-lint.py
harness_needs: [run a script after a file write, hand a warning back to the agent]
next_version: cut
next_version_note: Decided by the owner on 2026-12-30. No project has turned it on, and the work it serves (marketing content) is in the "Later" row of the Pi table.
---
## How it works

1. A project turns it on by listing its content files (for example `posts/**/*.md`) in `.claude/editorial-lint`. Source code is never checked.
2. After the agent writes one of those files, a hook (a script the harness runs around an agent action, able to refuse it) looks for three things: an em dash, phrases typical of machine-written or corporate text in Portuguese, and hashtags too generic for the niche.
3. The write is not undone. The agent receives the list and fixes the text in its next step.

## Why it exists

The hook was committed on 2026-07-11. An audit that month found the same em dash correction made twice and a manual rework of a whole stock of posts. The rule was clear and kept being broken, which in this project is the signal to build a check instead of writing the rule again.

## Content angle

Everyone can spot text written by a machine from three tics. A small check on those tics, run on every save, does more than a page of style guide.
