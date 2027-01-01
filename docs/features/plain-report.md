---
id: plain-report
name: Plain report
promise: Every report of work done opens with the result in plain words, says what is waiting for the owner, and ends with closed questions that each carry a recommendation.
pain: The owner had to read each report more than once. Internal jargon, the mechanism before the result, and a decision buried somewhere in the middle.
group: session
state: works
evidence: Reports out of format fell from 247 of 501 (49%) in the month when the check only warned, up to 2026-08-25, to 296 of 1,163 (25%) in the last 30 days in WeGo, with the check sending the report back. The rules changed between the two counts, and on 2026-12-23 the owner said he had been answering yes without following the questions
evidence_source: header of common/hooks/report-style-lint.py, report_style events in ~/.claude/cepa-telemetry (wego-* only), docs/strategy-is-cepa-worth-it.md section 2.5
use_30d: 1,163 reports measured in the WeGo repositories, 296 with at least one fault, 281 sent back for a rewrite. In cepa, 577 measured and 152 with a fault (26%). The most common faults in WeGo were code without a caption (66), passive voice (65) and abstract wording (46)
use_source: report_style events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30
measure:
  use: {source: telemetry, event: report_style}
  benefit: {source: telemetry, event: report_style, where: {bloqueou: true}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the shape of every final report (opening, "For you", technical detail, numbered decisions), and the agent rewriting a report before the owner sees it
pieces:
  - common/skills/plain-report/SKILL.md
  - common/hooks/report-style-lint.py
harness_needs: [stop the agent from finishing, read the agent's final message, know whether the turn wrote files or committed, inject text into the next turn]
next_version: keep
next_version_note: First stage on Pi (reports). The hook reads the harness's own session record, so it needs the translation listed as gap 7. The question format is part of the review of questions in phase 2.
---
## How it works

1. The skill `plain-report` (an instruction file the agent loads) sets the format: an opening of at most three sentences with no jargon, a line saying how many decisions and steps wait for the owner, the technical detail, and last a numbered list where each item is a question answerable with yes or no, with a recommendation and its reason in one line.
2. When the agent finishes a turn, a hook (a script the harness runs around an agent action, able to refuse it) checks whether the turn wrote a file or made a commit. If it did not, the reply is conversation and is left alone.
3. If it did, the hook measures the last message against the format. On a fault it refuses the end of the turn and lists the faults, and the agent rewrites the report.
4. It refuses once per turn. A second faulty version passes and the warning is carried into the next turn, so the session is never trapped.

## Why it exists

On 2026-08-03 the owner said the writing was confusing, that the internal jargon created friction, and that he usually had to read something more than once to understand it. The rule already existed in his personal instructions and was being applied only to isolated findings.

For the first month the hook only measured and warned. That gave 247 reports out of format in 501 (49%), so on 2026-08-25 it began to refuse.

Later rules each came from one rejected report. On 2026-10-14 a report said the owner had to "close the two human routes" and its closing list said nothing was pending. He asked what, after all, he had to do, step by step. Since then an item addressed to the owner must carry a command or a file.

What the numbers do not show is whether the reports are understood. The check measures form.

## Content angle

A clear writing rule that keeps being broken does not need more wording, it needs a meter. Warning alone left half the reports out of format, and refusing to let the agent finish cut that to a quarter.
