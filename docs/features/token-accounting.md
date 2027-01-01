---
id: token-accounting
name: Token accounting (`cepa tokens`)
promise: After a session ends, you can see how many tokens it spent and which agent spent them.
pain: Ideas for cutting cost are judged by guess, because nobody knows whether the spend is in reading files, in the main session or in the helpers it starts.
group: session
state: works
evidence: It produced the number behind an open decision of the next version. The team of leads and workers takes 41% of the tokens (14% coordination + 27% reviewers = 41%), so the team is to be measured against a two-agent setup before it is ported
evidence_source: docs/spec/bancada-de-medicao.md (section Problema) and docs/next-major-version.md, section 5.3
use_30d: 691 session records in WeGo repositories and their worktrees and 545 in cepa, 2026-11-30 to 2026-12-30, written automatically at session end
use_source: token_usage events in ~/.claude/cepa-telemetry (field por_agente holds the split by agent), repository names starting with wego- counted apart from cepa
measure:
  use: {source: telemetry, event: token_usage, note: "written automatically at session end, not a call of cepa tokens"}
  benefit: {not_measured: "no record of a decision the numbers changed"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a table per agent in the terminal when cepa tokens is typed, and one token_usage line per session in the event record
pieces:
  - common/bin/cepa-tokens
  - common/hooks/session-registry.py (starts cepa-tokens in the background when a session ends)
  - common/commands/metrics.md (explains how to read and backfill the numbers)
harness_needs: [session transcript on disk with token counts per response, know which agent produced each response, run a script at session end]
next_version: keep
next_version_note: First group for Pi. It reads Claude Code's transcript format, so the reader must be rewritten for each harness.
---
## How it works

1. Claude Code keeps a transcript of every session on disk, with one file per helper agent. Each model response in it carries four counts: new input, text written to the cache, text read from the cache, and output.
2. `cepa tokens` reads those files and counts each response once. The same response appears on several lines, and the first lines of a helper carry partial counts, so adding every line would inflate the total.
3. It prints the totals by agent and the size in characters of what each tool returned, which shows what filled the conversation.
4. When a session ends, a hook (a script the harness runs around an agent action) starts the same script in the background and it writes one summary line to the event record.

## Why it exists

On 2026-09-12 the owner evaluated Portal, a tool from Spotify that sends the reading of large files to a cheaper model and promises about 90% savings on those reads. The question that decided whether to copy the idea was "does reading weigh on Cepa's spend?". The event record could not answer: it held 0 events with token counts. The only cost written down anywhere was of a different kind, about 600k tokens for one run of the advisors panel, which is many agents in parallel and not large files. The script was written to replace the guess with a number.

## Content angle

Before copying someone's trick for saving tokens, find out where your own tokens go. Here the answer was not "reading big files", it was "the team".
