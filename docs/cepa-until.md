# cepa-until: run the queue for a time window, with nobody awake

`cepa-until` is a terminal command (not a slash command) that runs the repo's
single-track queue for **a window of time** instead of for a number of items. It lives at
`common/bin/cepa-until` in the Cepa clone. This page is a condensed version of the design
notes at the top of that script, which remain the source of truth.

```sh
cepa-until my-queue --for 12h
cepa-until my-queue --until 07:00
cepa-until my-queue --for 3h --dry-run     # prints the schedule of the run, executes nothing
```

`my-queue` is the name of a queue written by `/common:queue`, stored at
`.claude/queues/<name>/queue.yaml`. See [execution-plan.md](execution-plan.md).

## Why it exists

The three bulk executors (`/board-flow:drain`, `/common:queue-run`,
`/board-flow:prove-drain`) are limited by **count**: `--max N`. Count is the wrong unit for
using idle time. You don't know how many items fit in a night. You know how many hours you
have.

A clock alone does not solve it, because what kills a long session is not time, it is
**context**. A 12-hour session overflows long before 12 hours, and the one who resumes it is a
person typing `/common:autonomous-resume`. At 3 a.m. nobody types.

So the design is **one item per subprocess**. The supervisor launches

```sh
claude -p "/common:queue-run <queue> --max 1"
```

once per item, in a new process every time. A full context window stops being a failure and
becomes the normal end of a subprocess. The supervisor launches the next one with a clean
window. That is what makes 12 hours possible.

## What it does not do, on purpose

It does not reserve items, record outcomes, know the topology or know what a card is.
`/common:queue-run` and `cepa-queue` do that, with a state machine that already exists and is
tested:

- `cepa-queue start` reserves the item and **signs** the reservation (session, pid, host).
- `cepa-queue batch` hands back as runnable any reservation whose pid died. A dead subprocess
  cannot lock the queue forever.
- `cepa-queue finish` records the outcome, including the route only a human can close.

`cepa-until` is the wiring around that: clock, circuit breaker and log.

## The four owner decisions (2026-08-30)

1. **The source is the queue on disk**, not the board column. The queue keeps the order and
   the reason for it, and does not depend on Jira being up at 3 a.m.
2. **Circuit breaker at 3 failures in a row** (`--max-failures`). Below that it is bad luck.
   Above it, the window is being burned on a systemic problem.
3. **One commit per item, on a single branch.** No merge train, no pile of branches waiting
   for someone to notice. This is a guard, not an intention: the starting branch is recorded
   and checked between items, and the run ends if it changed (`branch-mudou`). Git not
   answering in the night's worktree is not a branch change: the supervisor rebuilds the
   worktree's link to the clone (`.git/worktrees/<name>`, which vanished on 2026-09-25)
   and carries on; if that fails the run ends as `git-quebrado`, with git's own error.
   An agent that detaches the worktree's HEAD (`git checkout <commit> --` with no path)
   does not end the run when HEAD still descends from the run branch: right after the
   item the supervisor moves the branch to HEAD and puts HEAD back on it (ledger event
   `branch_religada`, with `de`/`para`/`commits`), without touching the index or the
   files. A HEAD that does not descend, or is on another named branch, still ends the
   run as `branch-mudou`, and the end detail says how many commits sit on that HEAD
   outside the run branch. The run's summary count and the landing proposal always
   read the BRANCH, never the worktree's HEAD. `land` tells a branch that is behind
   the proposal (nothing came in after the run) from one that is ahead or diverged,
   and for the behind case prints the command that advances it.
4. **`--dangerously-skip-permissions` is on by default.** Without it the subprocess hangs at
   the first permission prompt and the night dies silently. It is printed in the banner and
   can be turned off with `--with-permissions`, which only makes sense with someone watching.

## Where the cut happens

Between items, never in the middle of one. Killing an item halfway leaves a dirty tree and a
dangling reservation. Two margins control it:

| Flag | Default | Meaning |
|---|---|---|
| `--min-reserve` | 25m | Do not **start** an item if less than this remains. An item that does not fit is wasted work. |
| `--slack` | 60m | How far past the deadline an item **already running** may go before being killed. Past that it is a timeout, recorded, and the orphaned reservation returns to the queue on the next run. |
| `--attempts-per-item` | 2 | Subprocesses the same window spends on the same item before marking it `blocked` and moving on. |

## The account's 5-hour usage cap

The Claude account has a usage quota per 5-hour window. On 2026-09-17 a run hit the cap at
01:00 with the reset at 03:20 and the window open until 06:17. The run stopped, about 3 hours
of window went unused, and the item in flight lost its work. Two rules came out of that:

- **Wait for the reset when the cap hits.** If the reset time is known and fits in the
  window, the supervisor sleeps until reset plus a margin (`CEPA_RUN_RESET_MARGIN`, default
  120s) and resumes the **same** item. The cut attempt does not count against the item's
  attempts or the circuit breaker. Three cuts in a row with no progress end the run.
- **Do not start an item with the quota nearly gone.** Each subprocess reports the 5-hour
  window usage. Before each item the supervisor projects usage: last reading plus the largest
  item cost measured in this window. If the next item does not fit, or with no history the
  reading is already above 90%, it waits for the reset before starting.

If the wait does not fit in the window, the run stops (`limite-de-uso` or `cota-no-fim`)
instead of starting an item that would be cut halfway.

A run started with `--to-the-end` has no window, so it always waits for the 5h reset. On the
account's **weekly** cap it does not wait (the reset is days away): it ends at once with the
reason `limite-semanal`, the item stays `pending` and no blame is recorded. The cap counts as
weekly when `claude` names the weekly window, announces a reset with a date before the hour
("resets Nov 30, 4pm"), or the reset is more than 5h away. Runs with `--for` or `--until`
keep `limite-de-uso` for this case. A run that ends on `limite-semanal` does not open the
closing session, even on a terminal (with the cap hit it would have nothing to work with):
its last line is `cepa run close <queue>/<run>`, to run once the cap resets.

A run cut by Ctrl+C or SIGTERM, or killed by a fatal error once it is under way, ends with the
same three lines (`Delivered`, `Stuck`, `cepa run close <queue>/<run>`), after the traceback in
the fatal case; the closing session it opens runs the missed full build with `close-dead`.

## One full build per batch of items

With a build the supervisor knows (`tests/run-all.sh`, Gradle, Maven), the first `done` item
of a run gets its own full build, and after it one full build checks a batch of `done`
items: up to N of them with `--batch N` (default 4; `--batch 1` is one full build per item;
a value below 1, or one that is not a whole number, is refused before the run starts).
An item still waiting records `verify_adiado` (`lote`: its position in the batch). An item
that does not close `done` neither closes the batch nor counts in it. The batch also
closes at the end of the queue or of the run, and on an item that cannot be deferred (the
window does not fit two builds). If the run worktree is on another branch, or git no longer
answers there, the open batch is not built: each of its items ends stuck, with the note that
its deferred build did not run and why. An item that changed a plugin hook or `bin/` waits like any
other; see "Hook that only counts after reinstalling". When the batch build
is red, the failed tests run on the commit each item ended on, in order: the first red item
leaves the run branch, the items after it go back to `pending` with no red return of their
own, and what is left gets a full build of its own. With `tests/run-all.sh`, a failed test
file that git sees as renamed between the item's commit and the red one runs there under its
old name (a copy or a new file does not). On an earlier commit, a suite test counts as there
only if the runner would pick the file (a `tests/test_*.py` without the `# real-claude check`
mark); this rule is skipped when the failed test itself has another kind of name, as in a
repo whose own `tests/run-all.sh` names its tests its own way. A failed test whose file does not exist yet on an item's commit is left out there (`testes_ausentes` in the record); with none left,
only the covering full build of Gradle or Maven runs there, and with `tests/run-all.sh`
nothing runs and that item is not the culprit. Any other `--verify` keeps one build per item.

A build cut by the window, or whose throwaway worktree did not open, judged nothing: it is not
red. If that happens to the search on an item's commit, the search stops there, and that item
and the ones after it leave the run branch for a `until/<run>-parado-<id>` branch and go back
to `pending` with no red return (`lote_sem_culpado` in the record). What is before them gets
its full build as above. The same goes for the whole batch when its own full build (deferred,
or run on the closing item) did not judge it. After a worktree that did not open, the run ends
(`git-quebrado`), except when that happens in the closing check after the last item: the run
was already ending and keeps the end reason it had. An item checked alone, with no batch, is
treated as before.

**Item check.** Between a `done` item with commits and the next one, whether its full build
runs now or waits for the batch, the supervisor runs the command of `.claude/quick-check` and
then only the tests named after the changed files: with `tests/run-all.sh`, each
`tests/test_*.py` whose name contains a changed file's name (no extension, `-` read as `_`;
`# real-claude check` files are left out); with Gradle or Maven, the classes `<Name>Test` and
`<Name>IT` of a changed class (with Gradle, a class under a module or source set folder with a
space in its name, or under `src/main` or `src/testFixtures`, which have no test task, is
left to the full build; with tests in more than one task, `--continue` is added). Without the quick-check file only the matching tests run; with
neither, there is no item check. It records `item_check` (`comando`, `arquivos`,
`comando_testes`, `verde`, `segundos`, `motivo`, `reservado_build`, `commit`), runs in the run worktree with the
output in the `.log`, and is cut after 15 minutes for the whole check
(`CEPA_ITEM_CHECK_CEILING`, seconds). In a run with a deadline it also leaves room for the
full build: it may use only what is left until the deadline plus the slack, minus the last
full build measured in the run (before the first one, the starting point's) and
`--min-reserve`. `reservado_build` is the seconds held back that way (that full build plus
`--min-reserve`), 0 in a run with no deadline or with `--no-verify`. The check is cut at that
limit, and does not run when nothing is left. `verde` is false only when a command ran and
failed. A cut check records `verde` null with its `motivo`, and so does a skipped one, whose
`motivo` starts with `skipped:`. So does a Gradle run of the matched classes that failed only
without judging any test, and its `motivo` says what Gradle said: no test matched a filter
(`No tests found for given includes`, as for an abstract base class), or Gradle refused the
command line, because a task does not exist (`Task '...' not found in ... project`,
`Cannot locate tasks that match '...'`) or takes no filter (`Unknown command-line option
'--tests'.` under `Problem configuring task ... from command line.`, as for Android's
`:app:test`). Every `* What went wrong:` block must be one of these; anything else in any
block keeps the check red. These Gradle texts are written from memory, not taken from a run
of Gradle: with a different text the check stays red. A cut or skipped check is only
recorded: the full build still decides.

A red check (`verde` false) is a red return on the spot, with no full build and no second try
of the check, also with `--no-verify`: the item's commits go to the side branch, the run branch
goes back to where the item started, and the item returns to `pending` with a note that names
the failed command, or to `blocked` on the second return (the same count as red builds). It
records `verify_vermelho` and `volta_vermelha`, as a red build does. A batch still waiting for
its full build stays open. The check is not run on the starting point, so a quick check that
is already red there sends back every item until the circuit breaker stops the run.

## The starting point is checked first

Run `2026-12-05-1222` started on a `main` that was already red and only found out in the first
item's full build: 67 minutes and one round lost (feedback `fb-20261208-1`). So before the
first item the supervisor asks whether the clone's HEAD is known to pass the full build:

- **There is a record:** the run starts at once. The record is
  `cepa-green-builds.json`, in the clone's `.git` folder: every full build the supervisor sees
  green (an item's, a landing's, `close-dead`'s, the starting point's) is noted there with its
  commit and command. Commits that only add the run's own marks (`queue.yaml`, `plan.yaml` and
  the files under `until/`, in `.claude/queues/` or `.claude/programs/`) keep it valid. Any
  other change, or another `--verify` command, voids it.
- **There is no record:** the full build runs once on the clone's HEAD, in a throwaway
  worktree, before the first item. It takes as long as any full build and counts against the
  window.
- **It is red:** the failed tests run a second time, as they do for an item. Green then means a
  flaky test and the run goes on. Red twice ends the run (`partida-vermelha`, exit 2) with the
  failed tests named, no item started and no run branch left behind.

A green build by hand or in an agent's session is not noted: `.claude/last-build.json` does not
say which commit it measured. Work inherited half-done from the previous run is left out of the
check, because finishing it is its item's job. A build cut by the end of the window is neither
green nor red, and the run ends by its deadline; after a first red, a repeat cut that way still
stops the run. If the throwaway worktree cannot be opened, the run says the starting point was
not checked and goes on. `--no-verify` skips the check, and `--dry-run`
says whether it would run.

Limit: a test that reads the repo's real `queue.yaml` and breaks because of a queue edit is not
seen at the start, because queue marks do not void the record.

## When it stops

At the first of: deadline reached, no runnable item in the queue (`end-of-queue`, `blocked`,
`blocked-before`, as reported by `cepa-queue batch`), circuit breaker, a stuck queue, or a
usage cap whose wait does not fit in the window. (The queue reasons used to be Portuguese —
`fim-da-fila`, `teto`, `bloqueado`, `reservado`, `depende-de-adiado`, `bloqueado-antes`, `espera-item-posterior`; the old
spelling is still accepted during the transition.)

A **stuck queue** (`fila-travada`) is N items in a row that ended `blocked` (`--max-blocked`,
default 3). `blocked` counts as progress, so the circuit breaker never sees it: the item left
the queue with a reason. But a queue where every item blocks on the same outside cause burns
the window rediscovering it. On 2026-09-23 that was 20 rounds and US$ 14.30; on 2026-09-15,
7 in a row in 11 minutes. Any other outcome (`done`, `dropped`, a human route) resets the
count; an attempt with no progress belongs to the circuit breaker and leaves it alone.

In a `--all` run the limit is **per queue**: the streak of queue `a` is not touched by the
items of queue `b`. When a queue reaches `--max-blocked` it **leaves this run** instead of
ending it: a line names the queue and its blocked items, the run record gets a
`fila_saiu_do_run` event (and `run_end` lists `filas_fora`), no further item of that queue
starts, and the run carries on with the other queues. The queue is out only for this run;
the next one picks it up again. `--max-failures` still ends the whole run.

`cepa run --all --to-the-end` runs every queue with no deadline, on one `until/<run>` branch:
the run ends when no queue has an executable item (`end-of-queue`). With no deadline the
circuit breakers are off, so no queue leaves the run for `--max-blocked` either.

Flags that only make sense in the other kind of run are **refused** (exit 2, on stderr, before
anything is created, also under `--dry-run` and with `--all`): `--to-the-end` does not go with
`--slack` or `--min-reserve` (they measure distance to a deadline the run does not have) nor with
`--max-failures` or `--max-blocked` (they would re-arm a breaker the run keeps off), and
`--item-ceiling` does not go with `--for` or `--until` (there the slack is already the attempt's
ceiling). The refusal is about the combination, so passing a flag with its default value is
refused too; the Portuguese aliases (`--folga`, `--reserva-minima`, `--max-falhas`,
`--max-travados`) are refused the same way.

The readers of the run record accept a run with no deadline (`prazo` null in `run_start` and in
`<run>.estado.json`): starting a second run next to a live one is refused saying `no deadline`
instead of a date, and `cepa run digest` prints `prazo: sem prazo`. Runs with a deadline read as
before.

## O que o registro grava por tentativa (`versao_registro: 2`)

O `run_start` traz `versao_registro: 2`; registros sem o campo são do formato antigo e o
`cepa-until-digest` não os cobra. Num run novo, cada tentativa deixa:

- **`session_id`** em `item_start` e `item_end`: um UUID novo por lançamento, gerado pelo
  supervisor e passado ao `claude` com `--session-id`. É o que liga a linha do registro à
  conversa (transcrição) que a executou.
- **`motivo_fim`** em `item_end`, de um conjunto fechado, derivado só do que o supervisor já
  observa. O primeiro que casar vence, nesta ordem: `folga` (o supervisor matou no limite da
  folga; numa run sem prazo, `teto-do-item`: o supervisor matou a tentativa que passou de `--item-ceiling`, padrão 3h), `sinal` (o processo morreu por sinal externo), `cota` (teto de uso da conta),
  `rede` (o `claude` não alcançou a API), `contexto` (o `result` final fala de contexto
  estourado), `hook` (o `result` final é erro e cita um hook que bloqueou), `ok` (saída 0),
  `desconhecido` (o resto).
- **`agentes`** e **`agentes_seg`** em `item_end` (tempos-do-run CS-3): o tempo de cada agente
  que trabalhou na tentativa, lido da transcrição da sessão (`<config>/projects/*/<session_id>.jsonl`
  e `<session_id>/subagents/agent-*.jsonl`, onde `<config>` é `$CLAUDE_CONFIG_DIR` ou
  `~/.claude`). Cada entrada traz `nome` (`main` para o agente principal, o `agentType` do
  `.meta.json` para os subagentes), `inicio`, `fim` (hora local) e `segundos`; `agentes_seg` é a
  união dos intervalos, então um minuto em que dois agentes rodaram juntos conta uma vez. Com a
  transcrição ausente ou ilegível, `agentes` é `null` e `agentes_ausente` diz por quê; o run
  segue com o mesmo código de saída.
- **`mais_lentos`** em `verify` e `partida_conferida` (tempos-do-run CS-4): os arquivos de teste
  mais lentos daquele build, lidos do bloco `mais lentos:` que `tests/run-all.sh` imprime no
  resumo, na ordem em que ele imprime (o mais lento primeiro). Cada entrada traz `arquivo` e
  `segundos`. Só o trecho do `.log` escrito por aquele build é lido, então um build sem o bloco
  (Maven, Gradle, suíte cortada antes do resumo) deixa o campo ausente, nunca herda o de um
  build anterior, e o run segue.
- **`cepa run times <queue>/<run>`** (tempos-do-run CS-5): where the time of one run went, read from its `<run>.jsonl` alone, so it works on runs recorded before CS-1..CS-4. It prints the run (start, end, duration; `not finished` when there is no `run_end`, ending at the last event), the stages largest first with their share of the run duration (`build` = `verify`, `item sessions` = `item_end`, `starting-point build`, `launch`, `pre-read`, `hooks reinstall`, and the waits `quota wait` and `network wait`, which are never added to work or build), and one line per item with its agents (`agentes` of the `item_end`, else the transcript on this machine, else `—`). A stage the record never carries is not printed, never estimated; what the stages do not cover shows as `unmeasured`; events stamped after `run_end` (the landing install) are listed apart as "after the run" and left out of the shares. It also prints `full builds per delivered item` (full-build-per-batch CS-11), e.g. `2 ÷ 5 = 0,4` (rounded to 2 decimals): a full build is a `verify` event with `segundos` and no `arquivos`, stamped no later than `run_end`, whose worktree did open (one cut by the window counts; reruns of only the failed tests, verdicts passed on to another item and the starting-point build do not), over the delivered items as the comparison below counts them; with none delivered it says there is nothing to divide. `--json` carries `full_builds`, `delivered` and `builds_per_item` (`null` when nothing was delivered). `--json` prints the same content; the record is never written.
- **`cepa run times`** with no target (tempos-do-run CS-6): compares the latest runs of the repo (10, or `--last N`), ordered by their `run_start` time, one line per run with its span and total duration, `work` (sum of the `item_end` seconds), `build` (sum of the `verify` seconds; a build that checked a batch of items counts once; `—` when none was recorded), `delivered` (distinct items whose last `item_end` is `done` and whose last `verify` naming them, if any, is green; a search for the culprit of a red batch, `no_meio`, names only the item whose commit it ran on; an item whose deferred full build never ran, `verify_adiado_sem_conferir`, is not delivered unless a later green `verify` names it) and `per item` (run duration / delivered; `—` when nothing was delivered). A run with no `run_end` shows the time of its last event, is marked `not finished` and stays out of the averages. Below the lines come the average over the finished runs (total, work, build, per item) and the stages summed over them, largest first, with their share of the summed durations (same stage names as the single-run breakdown; waits stay stages of their own). What an old record lacks shows as `—`, never estimated; a record that cannot be read is skipped with a warning on stderr; with no record at all it prints `no runs recorded in this repo` and exits 0. `--json` prints the same numbers (`runs`, `averages`, `stages`). Runs of other repos are never compared; the records are never written.
- **Quality next to the time** (tempos-do-run CS-8): under each run of the comparison comes one line with `red builds` (the `verify` events that came out red; a build that judged nothing, cut by the window or with no worktree, is not one), `new attempts` (the `item_start` events with `tentativa` above 1), `stuck` (distinct items whose last state in the run is blocked: an `item_end` `blocked`, a red return to `blocked`, or `esgotado` with `bloqueado`), `later fixes (hint)` and `ended N days ago` (calendar days; `last event ...` for a run not finished), because a recent run has fewer later fixes only for being recent. A later fix is a commit outside the run, subject starting with the word `fix` (`fix:`, `fix!:`, `fix(x):`, `fix-up`, `Fix ...`; not `fixture`, `fixup!`, `fixes`), that changes or deletes a line whose last author before it is a commit of the run (`git blame` of the fix's parent); fixes that only add lines and commits without `fix` stay out, and so does a `fix` made inside the run itself. The run's commits are `run_start.base..tip`, the tip being the run branch if it still exists, else the landing tag `landed/<queue>/<run>` (its second parent), else the merge `Merge branch '<branch>'` on HEAD's history. A run git cannot link (no `base`, no tip) shows `—`, never 0. It is a hint, not blame: git names the last one to touch a line, so a run that only renamed code takes the count. `--json` carries `red_builds`, `new_attempts`, `stuck`, `later_fixes` and `ended_days_ago` on each run.
- **`estimativa`** event (tempos-do-run CS-7): written at each item launch, right after the `Time` panel shows the estimate, so its error can be measured later against the real times. The history is the 30 latest delivered items of the repo (every `<run>.jsonl` of the repo, this run's closed items included), each worth its work plus its builds (a shared build counts in full for each item it checked). Fields: `id` (and `fila` in a `--all` run), `disponivel` (false with fewer than 10 delivered items in the history: the panel says `no estimate yet` and only `historico` follows), `historico` (items in the history), `agora` (the launch time the estimate used), `itens_restantes` (the open items as read at the launch, the launching item included: the queue's, or the named blocks' under `--block`), `item_previsto` (launch + median of the history) and `erro_tipico_seg` (the typical error: median of |duration - median|, in seconds to one decimal; the panel shows it rounded to the minute), which replace the old `item_de` / `item_ate` (launch + percentile 20 / 80), still present in ledgers written before, `run_fim` (launch + mean of the history x items left), `media_seg`, `prazo` (the deadline, null with `--to-the-end`) and `perde_prazo` (true when `run_fim` is after the deadline; the panel then adds "the queue does not finish before the deadline"). The final panel has no forecast, only real times; a failure to compute it only leaves the estimate out.
- **`heartbeat`** em `<run>.estado.json`, gravado com o deslocamento de fuso (ex.: `-03:00`, para quem lê de outro host) e regravado a cada `CEPA_RUN_HEARTBEAT` segundos
  (padrão 60) enquanto o `claude`, o build ou uma espera (reset de cota, sonda de rede)
  estão em andamento, com `item`, `tentativa`, `session_id` e `fase` do que está em voo. O
  `cepa-queue` usa a idade dele para reservas de OUTRO host (onde o pid não pode ser
  sondado): se existe um `*.estado.json` com o mesmo `host` e `arvore` da reserva, ela é
  `viva` só se o run está `rodando` e o heartbeat tem menos de `CEPA_HEARTBEAT_ORPHAN`
  segundos (padrão 900); senão é `orfa`. Sem esse arquivo vale a regra de 24h de antes.
  No mesmo host continua valendo a sonda de pid.
- **`item_pulado`** (`id`, `motivo: reservado`, `detalhe`): o item que a fila adiou porque
  uma reserva está em mãos de outro (viva, ou sem dono registrado e portanto indecidível). Uma vez por item por run.

O `cepa-until-digest` imprime `sessão` e `fim` em cada rodada e, num run `versao_registro >= 2`,
avisa quando algum `item_end` veio sem `session_id` ou `motivo_fim`.

## When it ends: the questions

The end of the run is a report of four panels and one line, in this order:

1. **Header** (`── ended at HH:MM · <reason>`): the stop reason and its detail, the window
   with its progress bar, one totals line (attempts, delivered, stuck, no progress, items for
   you, commits, cost), the run branch, and one row each for run-wide facts (inherited branch,
   usage cap, 5h quota waits, tight quota, network drops).
2. **Items (N)**: one row per item, with an icon, the id in an aligned column and the reason cut
   to the terminal width (the whole reason stays in the `.review.md` and in the `.estado.json`).
3. **Decisions (N)**, only when there are any: the choices the pre-read handed to the agent
   (`followed`) and the choices committed without asking (`decided`, with the commit), together
   and grouped by item.
4. **Next**, always last and numbered: the merge (`merge into <branch>` with its command, and
   "not recommended: <why>" when the run is not clean; or "merged ... by this run" after
   `--auto-land`), then the owner questions (ids, every question, and the
   `cepa-until decide <queue>/<run>` command), then what the run state leaves with the owner
   (the plugin reinstall). Next is the panel the owner acts on, so it never cuts a row: the text
   wraps to the terminal width, the continuation lines indented under it. Each question comes
   whole, then one step: `yes:` and `no:`, each with what the answer does (when the item
   recorded it) and the installed command for that item,
   `cepa queue answer <queue> <id> --answer "sim"` / `--answer "não" --keep`. Under the `no:`
   of an item not yet delivered, one line says what the no does to the ITEM (it stays stuck, no
   run picks it up, nothing is created and the question comes back), and a third outcome,
   `not yet:`, gives `--answer "ainda não" --wait-for-title "<title>"`. A command is
   never split from its flags: it goes whole on its own line, or continues with a trailing
   backslash when it is wider than the terminal. An item with no recorded question gets the
   question `decide` asks, the reason whole (`what stops it`, else `what the agent recorded`) and
   `cepa queue show <queue> <id>`.
5. One dim line with the paths of the record, the log and the analysis.

The `.review.md` cites installed commands: the run rewrites `python3 <path>/common/bin/cepa-<name>`
in the analysis into `cepa <sub>` before writing the file. Before its own commit of the queue
marks, the record and the review, the run appends `## After this analysis` to the review: it
says the run commits those files itself, so a sentence of the analysis that reports them as
uncommitted describes the moment the analysis ran, and it gives `cepa feedback list` to check
whether a defect the analysis asks to register is already recorded.

After a successful `--auto-land` the run adds a note under the first heading of the `.review.md` (the analysis was written before the merge and may still ask for it): merged into `<branch>`, merge sha, pushed or not. The analysis is annotated, not regenerated, and the note goes in the records commit. The closing session of a run started with `--auto-land` (opened at its end on a terminal, or later by `cepa run close`) is not denied `cepa run land`, since the flag already gave the owner's yes to land; `git push` stays denied to it.

### What the closing session does (`/common:run-close`)

The session (`common/commands/run-close.md`) reads the run state, the `.review.md` and the
queue, and resolves alone every pending point that passes four tests: it can be undone in the
local repo (no push, nothing on `main`), it does not change what the spec asks (no lower proof
bar, no scope change), it does not contradict a decision the owner recorded, and its result is
checked by a machine. That covers bringing a side branch (`<branch>-vermelho-<id>`, or `<branch>-travado-<id>` for an item the executor closed `blocked` after committing) back into
the run branch when the cause of its red build is gone, and running the local tasks the analysis
left with the owner. It commits on the run branch only, runs the full build once at its tip,
and appends `## Feito pela sessão de fechamento` to the `.review.md`: one line per action, each
with the command that undoes it. What fails a test (an item whose only way out is accepting
less proof than the spec asked for, a scope change, anything outside the terminal) comes out as
a numbered closed question with a recommendation; taking the run to `main` is the last one,
answered by typing `! cepa run land <queue>/<run> --yes`. An item the session closes `done`
(one stuck for lack of a test, or one whose commits came back from a side branch) needs
`docs/proof/<item>.yaml` with verdict PROVEN, written by the `proof-reviewer` agent, which did not
write the test and undoes the change to see the test go red, plus `completion-auditor` COMPLETE.
A test that stays green with the change undone leaves the item out of `done` and becomes a closed
question; the session never writes the proof file itself.
`tests/test_run_close_session_real_claude.py`
proves this with the real `claude`, but it is not part of the suite: it runs only by
its own command, `tests/run-all.sh --real-claude` (see "What an agent runs before
closing an item").

The merge is named once, in Next. On a terminal the panels are cards with box-drawing borders
in the usual palette; without one (or with `NO_COLOR`) they are `── title` and indented rows.

The first three panels print as the run ends and Next after the analysis and the questions,
so it shows what is still open. On a terminal, between them, `cepa-until` asks the owner, one at a time, about everything that waits on them:
every deferred item that only the owner unblocks
(`blocked` from an outside condition, open `human_pending` route). Each item shows the closed
question the agent recorded with `cepa-queue finish --question` (or the one the
`/common:run-review` analysis wrote in its `cepa-decisoes` block), with the recommendation.
Each item is one block, with the full title, then labelled lines: why it stopped, the task left
to the owner, the analysis' `contexto` (lay words), the question, and `instrucao` (the technical
instruction the next run receives if the answer is yes, recorded together with the yes). A
question over 25 words or carrying a branch, test class or file name is shown anyway, with a
warning that the analysis broke the rules.

On a terminal each question waits up to 10 minutes (`CEPA_RUN_ANSWER_WAIT`, in seconds) for a keystroke; with none, the run prints the `cepa-until decide` command and exits, because an overnight run ends with nobody at the keyboard and a prompt without a limit left the process alive for days (PID 84993, 2026-10-07).

An answer is applied on the spot by `cepa-queue answer`: a `blocked` item goes back to
`pending` and an open route closes, with the owner's answer in the item's evidence, where the
next run reads it. `m` records the answer and keeps the item as it was (still `blocked`,
route still open), for answers like "keep it blocked". Enter leaves an item for later; `q`
stops asking.

A landing that ends green tags the landed commit `landed/<queue>/<run>` (the queue plus the
run's date and time), in the clone only: the tag is lightweight, so `git push` does not send it
even with `push.followTags`. It is the point to return to before a lot that touches a hook
(owner's decision on D4, `docs/reviews/2026-11-12-painel-lacunas-ecc.md`). A red build leaves no
tag, and a tag of the same name already on another commit is never moved.

**An answer can resume the same run (LL-1, 2026-11-10).** When the queue runs dry
(`end-of-queue`) with items waiting on the owner, the run is attached to a terminal and the
window still holds `--min-reserve`, the questions about those items come BEFORE the closing,
not after it. A yes that makes an item runnable puts it back into this same run: same branch,
same record (event `retomada_pelo_dono`), one `run_start` and one `run_end`. A no, Enter or
silence closes the run as before, and an item asked there is not asked again at the end (the
landing question still comes at the end, after the analysis). While the panel waits, the
state carries `fase: aguardando-dono`. Why: of 37 queue-empty runs measured, the owner answered
before the deadline in 5, always minutes after the end and at this terminal; 4 were relaunched
by hand (3h11 of gaps) and 1 was not (11.1h of window left) (`docs/estrategia-loops-longos.md`
section 4.1). No process sleeps waiting and no notice is sent: the panel already runs in the
supervisor's own process. `--no-resume-on-answer` turns it off.

`responde` refuses without a terminal: a `claude -p` subprocess has no TTY, so an agent cannot
close a human route in the owner's place. It also refuses a text that does not answer the
question (a "não entendi", a question back), showing the route's question, and it commits the
`queue.yaml` in the same step, so the queue is never left dirty for the next run's guard
(`--no-commit` writes without committing and says so). Without a terminal (`nohup`, cron) the run prints
the same list and the command to come back: `cepa-until decide <fila>/<run>`.

`cepa-until decide <fila>`, with no run, goes over the whole queue: every item a run skips
because it waits on the owner, plus the `done` items that still carry a task only the owner
does (create a role, validate by hand). Each card has `[d]`: on a pending or blocked item it
takes the item out of the queue (`dropped`); on a delivered one it closes the leftover task as
no longer needed. `sim` always means "back to the queue", so it cannot stand for "discard".

A "no" is a dead end and the card says so: the `n` line carries what the agent wrote for the
work and then what happens to the item (it stays stuck, no run picks it up, nothing is created
and the question comes back at the next `decide`); the line printed after the answer repeats
it. Before, the owner read "Recomendo não" and could not tell what a no would do (2026-12-02:
"suppose I answer no. And then what?"), and the same question was answered no four times in a
row. The way out is `[i]`, "not yet, it waits for another item", on every card of an item not
yet delivered: the owner types the id of an item of that queue, or a title, and a new item
with that title is created right before this one (`<id>-antes`). The item goes back to
`pending` behind it (`blocked_by`), its question closes, and it runs by itself once that item
is `done`. On a group card `[i]` names one item for all the members (only when they are all in
one queue: `blocked_by` does not cross queues). It is
`cepa queue answer <queue> <id> --answer "..." --wait-for <id>` or `--wait-for-title "<title>"`.

Items that ask the same question are asked once. Two items are "equal" when both carry a
proposed waiver (`.claude/waivers/*.yaml`, `status: proposta`) with the same `motivo`, or,
failing that, when both WRITTEN a question and the text is the same after collapsing whitespace
and case (and the route kind is the same). Delivered items (a leftover route after delivered
work) and blocked items are never in the same group, since `[y]` means something else for each:
for a delivered group it closes the task and leaves the work as it is. An item with no written question is never grouped by
text: the default question of the panel is not "the same question", the route text is what the
owner is asked, and it differs. `cepa-until decide` and `decide --all` show each group first as ONE
card, across queues too: it says how many items share the question, what they have in common,
lists the members and offers `[y]` yes to all, `[n]` no to all, `[a]` accept each item's own
recommendation (the "Recomendo sim/não" of its question; an item with none is asked one by one
afterwards), `[o]` ask them one by one, Enter for later and `[q]` to quit. Each member records
its own answer in its own queue, with the note `(respondida em grupo de N)`; one optional line
of comment is appended to all of them. Without a terminal the listing prints a group as a
single entry with the count and the ids. The launch panel of a run does not group.
`cepa-queue status` says which `pending` items are ready (the next run takes them) and which wait
on the owner or on another item; readiness is derived from the same rule the run uses, never
stored. `cepa queue ready` counts with that same rule (an item with no Epic is ready, it only
carries a note) and, for a queue that declares `blocks:`, lists its items under the block headers
`status` uses, an empty block as just its header.

## What `cepa-until land --yes` prints

A header first: `land <run branch> → <destination>`, then `commits` (how many the run branch
brings, and whether it is a fast-forward: the run's own records commit, `until <queue>/<run>:
...`, does not count as the destination moving), `return point` (the destination's commit
before the merge, the one `git reset --keep` goes back to), and the effect, build, push and
install lines. Then three numbered steps, each with its result and duration: `[1/3] merge`
(`done: <sha> (Ns)`, `CONFLICT`, or `already done` when resuming), `[2/3] full build`
(`green`, `RED`, or `skipped` when the run waived the build) and `[3/3] push` (`done`,
`FAILED`, `not run` after a red build, or `skipped` with no upstream). When the run worktree
held files outside git, they are listed with where each goes: `move to <path>` when the clone
lacks it, `delete (same as <path>)` when the clone has the same bytes, or `compare with
<path>` when it differs; the copies wait in `.claude/rescued/<branch>/`. The last line is
`landed at HH:MM: ... run worktree and branch removed`.

A merge conflict only in queue files (`.claude/queues/<n>/queue.yaml`, which only `cepa queue`
writes) does not stop the landing: it runs `cepa queue resolve-conflict`, which joins the two
sides by item id (a field one side left as in the merge base takes the other side's value; the
most advanced state wins, `pending` < `in_progress` < `blocked` < `done`; the evidence of both is
kept, the winner's first; decisions, discovered points and refusals are united; `blocked_by` is
merged against the base; the same `done` closed on both sides at different commits keeps the destination's `head_commit` and appends the branch's SHA to the evidence; an open route to the owner never vanishes), prints under `[1/3] merge`
what it joined, concludes the merge commit and goes on to the build and the push in the same call.
A conflict in any other file still stops with exit 4 and `parou: conflito`, with the Herdr row as
before, but the queue files in it are already joined and staged, only the other files are listed,
and one command to paste after fixing them is printed: `git -C <clone> add <files> && git -C
<clone> commit --no-edit && cepa run land <queue>/<run> --repo <clone> --yes` (works from any folder; it resumes from the build). The
same stop, with the item and the reason named, happens when a queue cannot be joined (both sides
changed the same `why`, two different open routes, `done` against `dropped`, one side removed an
item the other changed), and when git refuses the merge commit (a hook; `--no-verify` is never
used): the command then has no `add`. When the clone holds queue marks not yet committed and the
run branch changed the same queue file, git would refuse the merge before any conflict, so those
marks are committed first (`until <queue>/<run> land: queue marks before the merge`) and the
return point is taken after that commit.

## Hook that only counts after reinstalling

Hooks and plugin `bin/` run from the plugin cache, a copy of the clone at the last install, not from the night branch. By default the supervisor only warns (`hook_so_apos_reinstalar`) and charges `reinstalar-plugin` at the end.

Exception, in the cepa repo only (`.claude-plugin/marketplace.json` named `cepa` plus
`bin/install.sh`; owner decision X4, DUR-3): after a green full build of `done` items, one of
which touched `<plugin>/hooks/**` or `<plugin>/bin/**` (both run from the cache), the
supervisor runs `sh bin/install.sh --clean` from the night worktree, once for the whole
batch. A hook item waits for its batch build like any other, so the items after it in the
same batch run with the old hooks, and while it waits there is no warning. A red batch
reinstalls nothing of the items taken off the run branch: only what is left, after its own green
build, is installed. The install ships
the whole run tree, not only hooks and `bin/`: every plugin folder listed in the marketplace
file, that file itself, and it runs the tree's `bin/install.sh`. When a batch is checked in a
throwaway tree (at the end of the run, or what is left after a culprit) and the run tree holds
more than that build, a later commit that touched any of those (an item left `pending`) or
uncommitted files, the supervisor records `reinstalacao_adiada` and falls back to the
warning. `--clean` moves the
current cache to `<cache>.prev`, the point `bin/install.sh --rollback` returns to. The record
gains `hooks_reinstalados` (`sha_antes`, `sha_depois`: a content digest of the installed
`hooks/` and `bin/`, since the cache is not a git repo) and every `item_start` carries
`hooks_sha`, the digest in force. If the install fails the supervisor runs
`bin/install.sh --rollback` by itself and records `reinstalacao_desfeita`; the item stays
`done` and the night goes on. If not even the rollback gives the cache back, the run ends
with `reinstalacao-falhou`. Installing from the worktree re-points the marketplace
registration to the worktree path: after `aterrissar`, run `bin/install.sh` from the main
clone so it points back; `land --yes` does that by itself in the cepa repo, after the merge and the green build, and records `instalado_no_pouso`. The exception: if `~/.claude/ops/last-install.json` says `repo_dir` is the worktree of another run that is still alive (state `rodando`, live supervisor), the install is skipped so the plugins are not pulled from under that run. The landing records `instalacao_adiada` (the other run, its worktree, when), prints under "Fica com você" the request to run `sh bin/install.sh` in the clone when that run ends, and keeps its exit code. If the install itself fails, the landing runs `sh bin/install.sh --rollback` from the clone, records `reinstalacao_desfeita` (`ok` says whether the rollback went through, `motivo` why the install failed), and prints under "Fica com você" the request to run `sh bin/install.sh` in the clone by hand, with the path of the run's `.log`. If the rollback fails too (the real installer says "Nothing to roll back to" when no `--clean` ever left a rollback point), it says the plugins may be half installed and points at `/common:doctor`. The merge stands and the exit code is still 0 in every one of these cases. Open sessions keep the old hooks in memory until restarted. Two
reinstalls in one night keep only the previous cache in `.prev`. Without `--verify` there is
no build, so no reinstall: only the warning above. With less than 120 s left in the window the supervisor does not start the install (killing it halfway would leave the cache half moved): it records `reinstalacao_adiada` and falls back to the warning. In any other repo nothing changes.

## What an agent runs before closing an item

The supervisor's full suite takes 62 to 87 minutes, and it used to come back red
because agents closed items without the repo-wide checks (and the redo cost the
same again). Three pieces keep the agent's result equal to the supervisor's:

- `tests/run-all.sh --quick [terms]` runs the test files that carry a line
  starting with `# repo-wide check` (tests that read the whole repo, each a few
  seconds) plus the files matching the terms. No marked file is an error, never
  green. The runner also unsets the variables an agent session adds (`CEPA_RUN`,
  `CLAUDECODE`, `CLAUDE_SESSION_ID`...), as the supervisor's build has none.
- `tests/run-all.sh --real-claude [terms]` runs only the files that carry a line
  starting with `# real-claude check` (today
  `tests/test_run_close_session_real_claude.py`, the closing session, which takes
  minutes, `tests/test_pair_dev_breaks_real_claude.py`, the `Breaks` section
  of `pair-dev`, `tests/test_pair_reviewer_breaks_real_claude.py`, the
  `pair-reviewer` that demands it, and
  `tests/test_builders_load_breaks_real_claude.py`, the skill text reaching the
  five builders of build-hex and build-team; all four open a real `claude`), optionally narrowed by terms. Those files never run in the full
  suite, in `--quick` or through a name filter, so the supervisor's build does
  not depend on a model's answer; each time one is left out of what the call
  would have selected the runner prints one line naming the file and this
  command, and a term that matches only such files exits 2 pointing here. The
  mode exits 2, never green, with no marked file, a term that matches none, or no
  `claude` on the PATH; it unsets `CEPA_SKIP_REAL_CLAUDE` and raises the per-file
  ceiling to 2100 s (`CEPA_TEST_TIMEOUT` still wins). Run it after changing
  `common/commands/run-close.md` or the closing-session call in `cepa-run`, and,
  for `pair_dev_breaks`, after changing `build-solo/agents/pair-dev.md` or
  `common/skills/break-before-handoff/SKILL.md`, and, for `pair_reviewer_breaks`,
  after changing `build-solo/agents/pair-reviewer.md`, and, for
  `builders_load_breaks`, after changing the frontmatter of one of those five
  builders or the skill.
- `tests/run-all.sh` runs the files in parallel: `CEPA_TEST_JOBS` at a time
  (default 8; `1` is the old serial run; anything that is not an integer from 1 to
  999 exits 2 with a message, never green). The files, the verdict, the per-file
  ceiling (`CEPA_TEST_TIMEOUT`, `[TIMEOUT Ns]`) and the `  - tests/x.py` lines under
  "com falha:" (in selection order) are the same. Each file gets its own short
  `TMPDIR` and, unless `CEPA_TELEMETRY_DIR` is set from outside, its own telemetry
  ledger, both removed afterwards; killing the runner kills the running files. A
  file that fails only in parallel and whose shared state cannot be isolated
  carries a line starting with `# serial check: <why>` and runs alone after the
  parallel batch. `--real-claude` stays serial.
- A repo declares its quick check in `.claude/quick-check` (one line with the
  command; blank and `#` lines ignored). `cepa-queue finish <queue> <id>
  --status done` runs it in the session root, after the cheap refusals, without
  the session variables; red, or past 540 s (`CEPA_QUICK_CHECK_CEILING` shortens
  it), refuses the close (exit 2, reason in `finish_recusado`). It rereads the
  queue afterwards, so another session's write during the check is kept.
  `--supervisor`, `blocked` and `pending` skip it.
- The `no-worktree-in-run` hook (PreToolUse `Bash`, `common`) denies
  `git worktree add` under `CEPA_RUN`, except for `proof-reviewer` and
  `ui-proof-reviewer`. Like every hook it counts only after reinstalling the
  plugin.
- The `run-head-guard` hook (PreToolUse `Bash`, `common`) denies, for every agent
  (the proof reviewers too), any command that moves HEAD of the run's worktree off
  its `until/` branch: `git checkout <ref>` or `git checkout <ref> --` with no path,
  `-b`, `--detach`, `git switch`. Restoring files (`git checkout <ref> -- <file>`)
  and working in a detached throwaway tree by literal path
  (`git -C /tmp/proof-... checkout <ref>`) pass.

## Quem lê o estado: `_state.py` (DUR-4)

O estado vive em cinco depósitos, e só neles: a fila (`queue.yaml`, ou `plan.yaml` no layout legado), o registro do run (`until/<run>.jsonl` e `<run>.estado.json`), o handoff por branch, as sessões vivas (`.claude/sessions/`) e o estado do modo autônomo (`docs/autonomous/<run>/state.yaml`). O módulo `common/hooks/_state.py` é o leitor único deles (só lê, nunca cria depósito) e traz o catálogo de tudo o que existe em `.claude/`. `next` (via `cepa-queue`), `doctor` (`cepa-doctor`), `run-review` (`cepa-until-digest`) e `whereami` (`cepa-intent`) importam o módulo. O `cepa-doctor` avisa na área `estado` quando aparece em `.claude/` uma entrada que o catálogo não conhece, e `tests/test_state_deposits.py` fica vermelho se alguém escrever em `.claude/<nome>` sem declarar o nome. A regra de vida de um run é uma só (`run_liveness`): `rodando` só conta como vivo com heartbeat recente (até `CEPA_HEARTBEAT_ORPHAN` segundos, padrão 900) e, na mesma máquina, com o pid respondendo; heartbeat velho é `morto`, e um registro `rodando` sem heartbeat (anterior ao DUR-1) é `desconhecido`, nunca `vivo`. O `cepa until pendentes` ainda tem a sua própria classificação de "mortos" (pid e prazo) e não usa essa regra.

## Before you leave it running

- **The tree must be clean.** It refuses a dirty working tree, because otherwise nothing
  separates what the run did from what was already there. `/common:doctor` warns about this
  when you open the session, so you don't find out at 11 p.m. `--dirty-ok` overrides it. If
  files show as deleted and you did not delete them, find out why before overriding.
- **Permissions are off by default** (decision 4 above). The gates still apply inside each
  subprocess: red build blocks commit, cards need acceptance evidence, verdicts are computed.
- **Use `--dry-run` first.** It prints the schedule of the run and exits.
- **The Mac stays awake, and the run says when it is on battery** (fb-20261217-3). Right
  after `run_start` the run puts itself under `caffeinate -i -w <supervisor pid>`, which ends
  with the run, and reads `pmset -g batt`. On battery it prints a warning; either way the
  record gets an `energia` event (`acordado`: caffeinate started; `bateria`: true, false, or
  null when `pmset` is missing or unclear). Off macOS neither tool exists and nothing changes.
  In run cepa/2026-12-16-0639 the Mac slept on battery and the full build took 13502 s of
  wall clock for 5088 s counted.
- **Code in sibling repos needs its build declared** (fb-20261217-4). A queue repo with
  `.claude/no-build` and no `tests/run-all.sh` whose queue names a git repo next to it
  (`../wego-documentos-backend`) refuses to start, naming the sibling, until its build is
  declared in `code-repos.yaml` beside the queue (`- path: ../x`, plus `verify: <command>`
  when the sibling has no `mvnw`, `gradlew`, `tests/run-all.sh` or `package.json`). Declared,
  the run builds each sibling in its own clone (`(cd <path> && <build>)`, chained with `&&`)
  after every `done` item, and `run_start` records that command. `--verify` and `--no-verify`
  still decide over the refusal. Limits: the sibling is built as its clone stands, so a red
  build takes the item's commits off the run branch but not off the sibling; and a `--all`
  run does not read `code-repos.yaml`. Runs wego-documentos/2026-12-11-2229 and
  2026-12-17-0942 recorded `verify: null` and nobody ran a full build.
- **On a terminal the output is decorated**: colour, one block per item with a bar of the
  window spent so far, a line that redraws every 30 s while the `claude` subprocess runs, and
  the item title cut to the terminal width (`--full-title` keeps it whole; the `.jsonl`
  always has it). Off a terminal (`nohup`, a file, `NO_COLOR`) the output is byte for byte
  the plain one; `CEPA_RUN_COLOR=sempre|nunca` forces either way.

Proof of the tool itself: [`docs/proof/cepa-until.yaml`](proof/cepa-until.yaml) and
[`docs/proof/cepa-until-cota.yaml`](proof/cepa-until-cota.yaml).
