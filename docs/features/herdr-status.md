---
id: herdr-status
name: Session status in the Herdr app
promise: When a session stops because it asked you something, the list of sessions shows "Needs you" and not "Done".
pain: A session that ended its turn with questions looks the same as one that simply finished, so it waits for hours without the owner noticing.
group: session
state: works
evidence: None measured. What is known is the case that created it on 2026-12-11 and three behaviours of Claude Code measured live on 2026-12-11, 12 and 13 that the hook had to work around
evidence_source: common/hooks/herdr-needs-you.py (opening text) and docs/spec/pergunta-do-cepa-aparece-no-herdr.md
use_30d: not measured
use_source: Nothing is recorded. It would need one event each time the hook marks a session as waiting, and one each time a run reports its status
measure:
  use: {not_measured: "nothing is recorded"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the Agents panel of the Herdr desktop app, where the session appears under "Needs you" with the first question as its message, and a run shows its current item as the terminal title
pieces:
  - common/hooks/herdr-needs-you.py
  - common/bin/cepa-run (the unattended runner reports its own status and current item)
  - docs/spec/pergunta-do-cepa-aparece-no-herdr.md
harness_needs: [run a script when the agent ends a turn, read the last message of the turn, write to the terminal the session runs in]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. The owner works from this panel every day. The signal is a terminal escape sequence, so only the end-of-turn trigger changes per harness.
---
## How it works

1. Herdr is the desktop app the owner uses to keep many terminals open, one per session. It reads each terminal's status (working, done, blocked) from a short invisible sequence the program writes to the terminal.
2. When a turn ends, a hook (a script the harness runs at that moment) reads the last message. A pending question is a "Decisions and next steps" section with at least one numbered item, or a last line that ends in a question mark.
3. Claude Code writes its own "done" after the hook runs and would erase the mark. So the hook starts a small watcher that waits up to 5 seconds for that "done" and then writes "blocked" with the question.
4. An unattended run does the same on its own behalf: it reports "working" with the current item, and how the run ended.

The hook stays silent outside Herdr, inside a run, and for helper agents.

## Why it exists

On 2026-12-11 an interactive session ended its report with a list of numbered questions. The Agents panel showed "Done", like a session that had simply finished, and the owner did not notice it was waiting.

Three later measurements shaped it. On 2026-12-12: a prompt sent while the hook is still running makes Claude Code skip the "done" between two turns, so an old watcher could mark an already answered question. Each turn now leaves a token and a watcher gives up when the token is no longer its own. On 2026-12-13: a turn that leaves a background shell running never gets a "done", so the question stayed under "Working". And when that shell ends, Claude Code opens a turn by itself and a question already shown would vanish, so the hook now looks back through the transcript for a question nobody answered.

## Content angle

"Done" and "waiting for you" look identical in a terminal. With ten agents open, that difference is most of your day.
