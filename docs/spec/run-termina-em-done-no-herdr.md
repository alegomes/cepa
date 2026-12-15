# Especificação: an unattended `cepa run` that finishes shows as "Done" in the Herdr desktop app

**Status:** ready-to-build
**Aberta em:** 2026-12-11    **Fechada em:** 2026-12-11
**Fontes lidas:** docs/spec/pergunta-do-cepa-aparece-no-herdr.md, docs/spec/land-reporta-ao-herdr.md, docs/spec/_archive/herdr-agent-status.md, common/bin/cepa-run (`herdr_release`, `main`, `_hc_write`, `herdr_blocked`), ~/.config/herdr-app/AGENTS.md (Agents, "done = finished while the user wasn't looking"), ~/.config/herdr-app/mods/agents/main.js (`RANK`, `SECTION`), .claude/queues/blocos-de-fila/until/2026-12-10-1944.jsonl, common/bin/cepa-run (final summary, "Pending for you" and "Run now:", around line 6257)

## Como chegamos aqui
"Colocar o agente no Herdr em "Done" quando uma sessão não atendida de cepa run finalizar." (owner, 2026-12-11, opening `/common:spec`)

## Problema
When an unattended `cepa run` finishes in a terminal of the Herdr desktop app, its row leaves the Agents panel: the terminal goes back to the Spaces list as a plain shell, so the owner cannot tell from the panel that the run ended, nor whether something waits for them. Seen on 2026-12-11 with the run `dados-para-faturamento/2026-12-11-0644` in `wego-digitacao-backend` (owner's screenshot): the run had ended with 1 decision and 2 tasks for the owner, and no row showed it.

## Escopo
### Entra
- An armed `cepa run` (the main run, `--all` included) that ends in a terminal of the Herdr desktop app stays open after its final summary, holding its last status in the Agents panel until the owner presses Enter, with no time limit.
- The last status follows the final summary: "Done" when it has nothing for the owner ("Pending for you: nothing" and "Run now: nothing"); "Needs you" when it has anything (an owner decision, a task from the analysis, a stuck item, the failure breaker, a run branch waiting to land).
### Não entra
- Changing the Herdr desktop app, herdr-core or the Agents mod: the app's own rules stay (a status lives while its program is in the foreground; Done turns Idle when the owner looks).
- `cepa run decide`, `land`, `close-dead` and `pending`: they already report, and they are run with the owner at the keyboard.
- The `claude -p` children of a run and the interactive Claude Code session (spec `pergunta-do-cepa-aparece-no-herdr`).
- A run stopped by a signal (SIGTERM, the owner's Ctrl+C): it exits as today, because a stop must not wait for a key.

## Estado e migração
Nada in files: no record, queue or spec format changes. Behavior change on the screen: in a Herdr desktop terminal, the armed run no longer gives the shell back by itself; it ends with one line asking for Enter. Outside such a terminal (piped stdout, no `HC_TERMINAL_ID`, stdin not a terminal) it exits as today.

## Critérios de sucesso

In every criterion "the terminal" is a pseudo-terminal with `HC_TERMINAL_ID` set (how a Herdr desktop terminal looks to the program), and "status" is the last OSC 7501 sequence written to it; CS-6 uses a real Herdr terminal read with `hc get <terminal> --json` (field `status`).

### CS-1: A run that ends with nothing for the owner stays open in Done until Enter
**Surface:** cli
**Red test:** `cepa run q` in the terminal, with one item the fake `claude` delivers green and an analysis with nothing pending, prints the final summary with "Run now: nothing", and 3 s later the process is still alive with status `state=done:app=cepa-until` and title `q: finished` as the last ones written; writing a newline to the terminal ends it with exit code 0 within 1 s. Today the process has already exited when the summary is printed.

### CS-2: A run that ends with something for the owner stays open in "Needs you" until Enter
**Surface:** cli
**Red test:** the CS-1 run in four variants: (a) an analysis that leaves 1 decision for the owner (the screenshot case); (b) one item the fake `claude` marks `blocked`; (c) three red items with `--max-failures 3`; (d) a run without `--auto-land` whose branch waits to land. In each, 3 s after the summary the process is alive and the last status is `state=blocked:kind=question:app=cepa-until`, with the title `q: finished, waiting for you` and the `msg` holding the command of the "Run now:" line. Today (a), (b), (c) and (d) write `state=done` and exit.

### CS-3: The hold line says what it waits for
**Surface:** cli
**Red test:** in CS-1 and CS-2, the last line printed before the wait is `Press Enter to close; the Herdr panel keeps this run until then.` Today there is no such line.

### CS-4: Enter gives back the run's own exit code
**Surface:** cli
**Red test:** in each CS-1 and CS-2 variant, the exit code after Enter is the same as the code of the same run with stdout piped (no hold). Ctrl+D (end of input) during the wait ends it the same way. Today the hold does not exist, so the test fails on the wait.

### CS-5: Where nobody is looking at a Herdr terminal, or the run was stopped, there is no hold
**Surface:** cli
**Red test:** the CS-1 run exits right after the summary, without the hold line, in each of: stdout piped; a pseudo-terminal without `HC_TERMINAL_ID`; stdin not a terminal; SIGTERM sent mid-item (last status `state=blocked` with `run stopped by SIGTERM`, as today); SIGINT sent mid-item (last status `state=clear`, as today). Green today; goes red if the hold ignores one of these rules.

### CS-6: In the real Herdr desktop app, the finished run stays in the Agents panel
**Surface:** cli
**Red test:** a run of a one-item queue, started in a terminal opened with `hc run --bg zsh`, ends; `hc get <terminal> --json` reads `status.state` = `done` (or `blocked` for a CS-2 ending) 10 s after the summary, and `null` after `hc keys <terminal> enter`. Today it reads `null` about 1 s after the summary (measured 2026-12-11 with a program that writes `done` and exits).

## Perguntas em aberto
- [x] Where was the row of the last unattended run when it ended? — In no agent section: the terminal went back to the Spaces list (owner, 2026-12-11, screenshot of `dados-para-faturamento/2026-12-11-0644`).
- [x] If the owner is looking at the run's tab when it ends, the app turns Done into Idle at once: accept that rule as it is? — Yes, it stays out of this spec (owner, 2026-12-11).
- [x] Which ending becomes Done? — Done only when nothing waits for the owner; an ending with something for the owner goes to "Needs you" (owner, 2026-12-11).
- [x] Keep the status by holding `cepa run` open after the summary until the owner presses Enter? — Yes (owner, 2026-12-11), instead of asking herdr-core to keep the status after the exit.
- [x] A time limit on that wait? — No limit (owner, 2026-12-11).
- [x] What counts as "something for the owner"? — Everything on the summary's "Pending for you" line: decisions, tasks from the analysis, stuck items, the failure breaker (owner, 2026-12-11).

## Decided without asking
- "Something for the owner" is read from the same values that print the final summary: "Needs you" when the "Pending for you" line is not "nothing" or the "Run now:" line names a command; Done otherwise. The panel and the summary cannot disagree. Vete aqui se discordar.
- The "Needs you" title is `<queue>: finished, waiting for you` and its `msg` is the "Run now:" command, so the row says what to run. An unanswered question keeps today's `<queue>: finished, questions wait for you`. Vete aqui se discordar.
- The hold only happens when stdin and stdout are both a terminal and `HC_TERMINAL_ID` is set: a run started by a script or piped exits as today. Vete aqui se discordar.
- A run that dies on an exception (status `run died (...)`) also holds, because "Needs you" is the only way the owner learns of it from the panel; a signal never holds. Vete aqui se discordar.
- Ctrl+C or Ctrl+D during the wait ends it at once, with the run's own exit code. Vete aqui se discordar.
- After Enter the run writes nothing more: herdr-core drops the status when the program exits. Vete aqui se discordar.

## What already exists (read 2026-12-11)
- `main()` in `common/bin/cepa-run` calls `herdr_release(done=True)` on every armed run that returns: it writes OSC 7501 `state=done:app=cepa-until` and the title `<queue>: finished`; with an unanswered question, `state=blocked:kind=question` and `<queue>: finished, questions wait for you`; on SIGTERM or an exception, `state=blocked`; on Ctrl+C, `state=clear`.
- The Herdr desktop app turns `done` into `idle` as soon as the owner looks at the terminal (AGENTS.md: "`done` = finished while the user wasn't looking (it becomes `idle` once they look)").

## Read again 2026-12-14 (while building CS-1)
- A live run no longer prints the "Pending for you:" and "Run now:" lines the criteria quote: `closing_block`, the only function that writes them in `common/bin/cepa-run`, has no caller. The run ends with the lines of `closing_lines` ("Delivered", "Stuck: N item(s)", the closing session line), then the closing session, then `herdr_release`. The CS-1 test anchors on "Stuck: 0 item(s)". CS-2 (the `msg` holding the "Run now:" command) and the first item of "Decided without asking" need another source for "something for the owner" and for the command.
- The hold built for CS-1 waits on every armed run that returned, whatever its status; a run stopped by a signal or dead on an exception does not wait.

## Built for CS-2 (2026-12-14)
- The `msg` of the "Needs you" status is `cepa run close <queue>/<run>`, the command the last line of the live summary prints ("Closing session: ..."), in every ending. It replaces "the command of the Run now: line" in CS-2 and in the second item of "Decided without asking": that line is no longer printed, and the panel and the screen name the same command.
- "Something for the owner" replaces the first item of "Decided without asking". It is read after `--auto-land` and the closing session, and is any of: a decision or a task counted by the analysis; an owner question left open in the queue; the run branch still to land; an item the run touched and neither delivered nor dropped (stuck, red, a task only the owner does, no progress, cut by the quota or the network). If that cannot be read, the run ends in "Needs you".
- On a terminal the end of the run asks each stuck item at the keyboard before the summary. An answer of "later" (Enter) keeps the item open and the run ends in `finished, waiting for you`; no answer within the wait ends in `finished, questions wait for you`, as before. CS-6 meets the same questions.

## Built for CS-6 (2026-12-15)
- The check is `python3 tests/real_herdr_done_hold.py`. It opens two throwaway terminals in the real app (one ending in Done, one in "Needs you"), one after the other, and removes them. It is outside the `test_*.py` pattern on purpose: `tests/run-all.sh` must not open terminals in the owner's app, nor print `ok` for a file that ran nothing. Run it by hand after a herdr-core update (R2).
- Measured on herdr-core 0.1.23: 10 s after the summary `status` reads `done` (title `q: finished`) or `blocked` with `kind=question` and the closing command in `msg`; after Enter it reads `null`. With the hold disabled it reads `null` at 10 s.

## Measured 2026-12-11 (throwaway terminals `hc run --bg zsh`, children of t33, killed after)
- A program that writes `state=done` and exits: `hc get` read `done` for about 1 s, then `status: null` once the shell was back in the foreground. This is the cause: `herdr_release` writes `done` in `main()`'s `finally`, right before `cepa run` exits, and herdr-core drops a terminal's status when its program ends.
- A detached process that writes `state=done` to the same tty 1 s after the program exited: `status` stayed `null` (read every second for 12 s). Once the shell is back, herdr-core ignores OSC 7501, so the trick of `pergunta-do-cepa-aparece-no-herdr` (write after the fact from a detached process) does not work here.
- A program that writes `state=done` and then waits for a key: `hc get` read `done` 6 s later; after the key, `null`. The status lives as long as the program that wrote it stays in the foreground.

## Riscos e o que ficou de fora desta especificação
- R1: a run started by an agent with `hc run --bg` in a Herdr terminal now waits for Enter forever. That is the intended effect (the sub-agent row stays in Done or "Needs you"), but whoever launched it must send `hc keys <terminal> enter` or `hc kill` to free the terminal.
- R2: the measures above ran on herdr-core 0.1.2x on 2026-12-11. If herdr-core starts keeping the status after the program exits, the hold becomes unnecessary; CS-6 is what shows it.
- The Agents panel itself cannot be read by the agent: verification goes through `hc get <terminal> --json`, not through the drawn panel.
