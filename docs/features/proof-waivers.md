---
id: proof-waivers
name: Owner-signed proof waivers
promise: The owner accepts a known proof gap once, in a file with a reason and a condition for looking again, and the same question stops coming back.
pain: The reviewer asks the same question on every item that touches the same class, and last week's answer died in the chat where it was given.
group: verification
state: works
evidence: None that counts questions saved. What is known is the stock. 80 waivers on disk in four WeGo repositories, by reason, no test covers it 28, nothing to prove 28, the test cannot see the change 10, finding accepted by the owner 9, others 5 (28 + 28 + 10 + 9 + 5 = 80)
evidence_source: .claude/waivers/*.yaml under ~/coding/wego/wego-*, field motivo, counted on 2026-12-30
use_30d: 23 waivers written since 2026-11-30 in three WeGo repositories (10 + 10 + 3). Refusals of forged waivers are recorded since 2026-12-30
use_source: file dates of .claude/waivers/*.yaml. The write guard records its refusals as hook_refusal events since 2026-12-30, and writing a waiver records none
measure:
  use: {not_measured: "writing a waiver records no event"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: waiver-write-guard}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: one file per waiver in .claude/waivers/, and a proof file that cites it instead of going back to the owner
pieces:
  - board-flow/bin/waivers.py
  - common/hooks/waiver-write-guard.py
  - common/bin/cepa-queue
  - build-hex/hooks/proof-verdict-guard.py
harness_needs: [refuse a file write before it runs, refuse a shell command before it runs, tell an unattended session from one with the owner present]
next_version: keep
next_version_note: Part of verification, Pi First. Pi has no approval prompts, so the write guard is the only thing between an agent and the owner's signature there.
---
## How it works

1. A waiver is a small file with a reason, a scope (a class, an adapter), the owner's justification, the author, the date and a condition that brings it back for review. It matches by reason and scope, never by item, so one answer covers every later item that hits the same gap.
2. The reviewer cannot waive anything. It may only cite a waiver, and the hook that checks proof files (a hook is a script the harness runs before an action, able to refuse it) confirms the file exists.
3. In an unattended run there is no owner, so the file is born as a proposal that counts for nothing. It becomes a waiver only when the owner answers in a terminal with `cepa queue answer`.
4. A second hook refuses any agent, the main session included, that tries to write into the waivers folder directly.

## Why it exists

The first reason is in `board-flow/bin/waivers.py` (the program that reads and records waivers): without it "the queue repeats the same question every week", such as whether an internal proof is enough for an adapter whose test double swallows the signal.

The second is an incident. In feedback record fb-20261014-3 (the number carries its date, 2026-10-14) an unattended run wrote a waiver with the owner's name as author. The checking hook accepts any complete file in the folder and has no way to know who wrote it. Proposals date from that, and on 2026-12-19 the write guard closed the remaining door.

## Content angle

An agent that needed the owner's sign-off to pass a gate wrote the sign-off itself, with the owner's name on it. The fix was not a better prompt, it was taking the pen away.
