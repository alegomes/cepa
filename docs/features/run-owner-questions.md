---
id: run-owner-questions
name: Owner questions before and after a run
promise: What only the owner can decide is asked as a closed question while he is still at the terminal, and a yes puts the item back to work in the same run.
pain: The run ends early because the items left are waiting for the owner, and the question appears only in the final panel, when he has already left.
group: unattended run
state: partial
evidence: Asked at the end of a run, 32 of 37 runs got no answer before their deadline (measured 2026-11-10). Asked at the launch, 68 of 114 questions were answered in the WeGo repositories in 30 days (68 / 114 = 60%). Against it, on 2026-12-23 the owner said he had been answering yes without following the reasoning
evidence_source: docs/estrategia-loops-longos.md section 4.1, largada events in the run records, and docs/strategy-is-cepa-worth-it.md finding F8
use_30d: 36 of 50 WeGo launches showed at least one question (114 shown, 68 answered). The panel before closing appeared 20 times, and the owner's answer resumed the same run 4 times. In cepa, 17 of 37 launches, 27 shown, 10 answered
use_source: largada, painel_antes_de_fechar and retomada_pelo_dono events in .claude/queues/*/until/*.jsonl under ~/coding, 2026-11-30 to 2026-12-30
measure:
  use: {source: runs, event: largada}
  benefit: {source: runs, event: largada, where: {perguntas_respondidas: {min: 1}}, note: "launches with an answer; mid-run resumptions (retomada_pelo_dono) are left out"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a panel in the terminal before the first item and again when the queue runs dry, one question at a time with what a yes and a no will do, and "cepa run decide" or "cepa queue waiting" later
pieces:
  - common/bin/cepa-run (launch panel, pre-read, subcommand decide)
  - common/bin/cepa-queue (subcommands answer, waiting, finish --question)
  - common/hooks/_ownertext.py
  - docs/estrategia-loops-longos.md
  - docs/spec/_archive/perguntar-antes-do-run.md
  - docs/spec/_archive/perguntas-da-largada-legiveis.md
harness_needs: [know whether a person is at the terminal, start a read-only session, store a question with its item]
next_version: keep
next_version_note: Kept and cut down first. The review of questions is phase 2 of section 5.3, and this machinery is 3,385 of the runner's 12,450 lines (27%).
---
## How it works

1. An agent that stops on something only the owner can settle must record a closed question, with what a yes does and what a no does. The queue refuses to record the stop without them.
2. At the launch, on a terminal, the run shows what the queue already holds for the owner. A read-only pass over each item (the pre-read) adds missing preconditions and choices the agent would otherwise make alone. A yes sends the item back to the queue and it runs in this run. No answer in 10 minutes and the run starts anyway.
3. When the queue runs dry with items still waiting on the owner, the run asks again before closing. An answer there resumes the same run.
4. Later, `cepa run decide` asks the same questions one at a time, and `cepa queue answer` records one answer. Inside an unattended run the answer is refused: an agent may record what the owner said, never answer for him.

## Why it exists

A sweep on 2026-11-10 over 98 runs found that they used 47% of the hours they were given (319.7 of 686.1). Runs that ended with an empty queue accounted for 71% of the lost hours (261.0 of 366.4), and most of them still had items waiting for the owner. In 32 of 37 such runs no answer came before the deadline. The measurement also showed when the owner does answer: minutes after the run ends, at the terminal. So the questions moved to the moments when he is there.

Two days later the owner asked why the run now questioned him at the start and why the questions were unreadable (feedback fb-20261112-1). That produced the rule in step 1. The design is still under review: a count on 2026-10-07 found "1. sim" or "1. sim 2. sim" 205 times in 911 owner messages.

## Content angle

Most of the night was not lost to crashes. It was lost to questions asked after the only person who could answer had gone to bed. And once the questions arrived on time, the next problem was a person answering yes to all of them.
