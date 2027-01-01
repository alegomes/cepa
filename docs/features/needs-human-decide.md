---
id: needs-human-decide
name: Review column as closed questions (`/board-flow:decide`)
promise: The pile of cards waiting for a person becomes a short list of yes or no questions, grouped by reason, each with a recommendation.
pain: The label "needs human" covers very different situations. To learn what is being asked, the owner opens card after card and decodes the proof levels by hand.
group: verification
state: works
evidence: In the pilot of 2026-08-03 over 33 real proof files, 16 were not a decision for anyone (16 / 33 = 48%). The machine had failed to run the proof. Nothing measures the owner's time before and after
evidence_source: docs/needs-human-motivos.md
use_30d: none. The command was not typed in a WeGo repository or in cepa from 2026-11-30 to 2026-12-30. The 23 waivers written in that period in WeGo repositories came by other routes (the queue's answer command or the session itself)
use_source: prompt events with cmd board-flow:decide in ~/.claude/cepa-telemetry (0 found)
measure:
  use: {source: telemetry, event: prompt, where: {cmd: "board-flow:decide"}}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a numbered list of questions in the terminal, answered in one line such as "1 yes, 2 no", then cards moved and waivers recorded
pieces:
  - board-flow/commands/decide.md
  - board-flow/bin/classify_needs_human.py
  - board-flow/bin/waivers.py
  - docs/needs-human-motivos.md
  - common/bin/cepa-autonomy (answers whether an action is "do and report" or "always ask")
  - board-flow/bin/cepa-autonomy (shortcut to the one above)
harness_needs: [run a command file as a slash command, read and move cards on the tracker, ask the owner and wait for the answer]
next_version: keep
next_version_note: Destination confirmed by the owner on 2026-12-30. It belongs to the Jira plugin (Second for Pi) and had no use in 30 days. The seven reasons are the part worth carrying, whatever asks the questions.
---
## How it works

1. The command reads the cards in the review column and, for each, the proof file the reviewer left. It runs no proof and no build.
2. A script (`classify_needs_human.py`) sorts each file into one of seven fixed reasons, read from the fields of the file and never from the card's description. A file that fits none stops the command with the card named.
3. "The proof never got to run" is nobody's decision. Those cards are re-run and leave the list without a question.
4. The rest is grouped by reason, in order of risk, and the owner gets one question per group with a recommendation. An accepted gap is recorded as a waiver (a signed file that stops the same question from coming back).

## Why it exists

After proofs run in batch, what remains in review is the needs-human pile, and it was a list of card keys. The pilot of 2026-08-03 read 33 proof files from two client repositories. Sixteen were a machine problem (Docker not up, a missing coverage tool, a lost base commit). The largest group that was a real decision, 11 of 33, was "the test cannot see this change". Two of the seven reasons did not exist in the design and came from that pilot.

## Content angle

Half of what was waiting for a human decision was not a decision at all. It was a machine that had not started, wearing the same label as a real judgement call.
