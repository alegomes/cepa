---
id: completion-audit
name: Completion audit
promise: Each acceptance criterion is tied to a test that exercises it at the surface where it was written, before the item is called ready for review.
pain: The criterion says "POST returns 422". One test covers the rule with mocks, another covers the error mapper, the build is green, and nobody ever sent the POST.
group: verification
state: works
evidence: None that counts items caught. The audit file is overwritten on each pass, so only the last status survives. Of 201 audit files written in 30 days in four WeGo repositories, 194 end complete and 7 incomplete (7 / 201 = 3%)
evidence_source: .claude/acceptance/*.yaml under ~/coding/wego/wego-*, files modified since 2026-11-30
use_30d: the auditor ran in 237 of 691 WeGo sessions that have a token record (237 / 691 = 34%) and left 201 audit files
use_source: token_usage events (por_agente) in ~/.claude/cepa-telemetry, repositories named wego-* only, and the audit files on disk
measure:
  use: {source: telemetry, agent: "common:completion-auditor"}
  benefit: {source: telemetry, event: hook_refusal, where: {hook: acceptance-gate}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: COMPLETE or INCOMPLETE in .claude/acceptance/<item>.yaml with the missing surface named per criterion, and the card refused when it tries to move to review
pieces:
  - common/agents/completion-auditor.md
  - common/hooks/acceptance-gate.py
  - common/skills/acceptance-completeness/SKILL.md
  - docs/acceptance-completeness.md
harness_needs: [independent reviewer, refuse a tracker call before it runs, run the project's tests]
next_version: keep
next_version_note: The auditor becomes a separate process on Pi, like the other reviewers. Whether it finds what the proof gate misses is not measured (3% of client tokens).
---
## How it works

1. After the build and before review, an agent that did not write the change (`completion-auditor`) takes the acceptance criteria, the diff and the tests.
2. For each criterion it names the outermost surface the text mentions (an HTTP endpoint, a command line, a screen, an event) and looks for a test that goes through that surface from end to end. Two tests that each cover half do not count.
3. It writes one file per item with the verdict. A hook (a script the harness runs before an action, able to refuse it) reads that file when the card is about to move to review or to done, and refuses the move while the status is not `complete`. Sending the card back is always allowed.

## Why it exists

Two cards in a row in the client's signature backend, WEGO-1705 and WEGO-1706, on 2026-05-30. Both reached review with each half tested apart and the request itself never exercised. Advice given after the first did not stop the second.

Two corrections came from use. On 2026-07-31 the hook blocked WEGO-1782 from going back to "in progress", the very move an incomplete audit should cause, because it did not know which direction a transition pointed. The project now declares that map once. On 2026-09-25 it started refusing a forward move when the last build was green with zero tests run.

## Content angle

"Both halves are tested" is a fair description of coverage and a false claim of acceptance. The requirement was about the whole request, and nobody had made it.
