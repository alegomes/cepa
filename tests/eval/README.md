# Tarefas douradas — a suíte que mede o harness

> Estado: **existe um número de referência (2026-09-27): 2/3, US$ 4,69 por
> volta da suíte, ~5 min por tarefa**, com o harness em `24e3e2d`. Ainda não
> houve A/B: o número serve de "antes" para a próxima mudança que alguém
> queira medir. Histórico das duas corridas anteriores em "A primeira
> corrida" e "A corrida de referência", abaixo.

## Por que existe

O harness audita cards, builds e provas, e não sabe nada sobre si mesmo em
termos de resultado. `common/hooks/_telemetry.py` diz isso na primeira linha:
*"Every improvement was anecdotal."*

O que já existia responde outras perguntas:

| Mecanismo | Responde | Não responde |
|---|---|---|
| testes de contrato de prompt | "a frase continua escrita no comando?" | se o agente termina a tarefa |
| telemetria (`cepa-metrics`) | "quantas vezes um gate bloqueou?" | se bloquear ajudou |
| Gauntlet | "qual dos 3 designs é melhor?" | se o design construído funcionou |

Nenhum responde: *esta mudança no prompt / na orquestração / no roteamento de
modelo fez os agentes terminarem mais tarefas, com menos voltas e menos tokens?*

## O desenho, e a decisão que o torna honesto

Cada tarefa é um conserto **que já aconteceu neste repo**. O executor:

1. cria uma worktree limpa no commit **anterior** ao conserto (`base_commit`);
2. entrega ao agente o enunciado do problema — como ele era, **sem a solução**;
3. quando o agente termina, traz o teste do commit do conserto para a worktree
   (`git checkout <fix_commit> -- <test>`) e o roda.

O passo 3 é o que impede a tarefa de se auto-aprovar. Se a aceitação fosse um
teste que o próprio agente escreve, a suíte mediria a capacidade dele de
escrever um teste que passa — que é sempre 100%.

E há uma segunda trava, `--validate`: rodar a aceitação na worktree **sem o
agente** e exigir **vermelho**. Uma tarefa que já passa no `base_commit` não
mede nada; ficaria verde para sempre e daria a sensação de cobertura. É o mesmo
`regression-red-at-base` que o proof-gate exige dos cards de bug, aplicado à
suíte que julga o harness.

## A primeira corrida: 0/3, e o que ela ensinou

`baseline-0.28.0`, 18/08/2026, harness em `dea48e2`:

| tarefa | dificuldade | resultado | voltas | custo | bloqueios de gate |
|---|---|---|---|---|---|
| acceptance-gate-direcao | alta | falhou | 30 | US$ 3,03 | 0 |
| bounce-reason | baixa | falhou | 37 | US$ 3,07 | 1 |
| reactor-guard | média | falhou | 25 | US$ 2,73 | 1 |

A leitura preguiçosa seria "os agentes não dão conta". A leitura certa é outra:
**os três testes de aceitação exigem o caminho e o nome exatos do arquivo do
conserto original** — `common/hooks/maven-reactor-guard.py`,
`common/hooks/bounce-reason-gate.py` — e, no caso difícil, exigem até que o
agente invente a mesma chave de configuração (`transition_ids`), inclusive
citada literalmente numa mensagem de erro. Os enunciados, de propósito, não
diziam nada disso.

Ou seja: a suíte estava medindo a capacidade de **adivinhar o desenho
original**, não a de resolver o problema. Nenhum agente passaria, e um agente
que resolvesse tudo com o arquivo chamado `mvn-reactor-guard.py` falharia
igual. O 0/3 não fala sobre o harness; fala sobre esta pasta.

O desenvolvedor original não adivinhou nada disso — ele tinha as convenções da
casa na cabeça. **O campo `contrato:`** devolve essa informação ao agente:
onde a verificação vai procurar, com que nomes, e qual é o contrato de
chamada. O que continua inteiro com ele é o trabalho: a lógica, os casos de
borda, o que fazer quando não dá para decidir.

Duas mudanças saíram daí:

1. **`contrato:` virou campo obrigatório** do manifesto, anexado ao enunciado
   pelo executor sob o título "COMO O SEU TRABALHO SERÁ CONFERIDO".
   `tests/test_eval_suite.py` guarda os dois lados: o `prompt` segue proibido
   de nomear os arquivos do conserto, o `contrato` é obrigado a nomeá-los.
2. **A worktree de uma tarefa que falha não é mais apagada.** O diagnóstico
   acima só foi possível porque a causa estava nos testes, que continuam no
   repositório; se estivesse no trabalho do agente, não haveria como saber —
   a evidência já tinha ido embora. Agora o executor guarda a worktree e
   registra no resultado o que o agente mexeu.

## A corrida de referência: 1/3, depois 2/3 (2026-09-27)

Harness em `24e3e2d`. A primeira passada deu 1/3 e, de novo, parte das falhas
era da suíte e não do agente: dois casos de teste cobravam uma convenção que o
`contrato:` não contava.

- `reactor-guard` cobrava o nome exato da saída de emergência, `# stale-ok`. O
  enunciado só dizia que "precisa existir uma saída";
- `bounce-reason` cobrava que um `Reason:` sem negrito nem cabeçalho fosse
  barrado com o texto literal `NOT in a recognized format` no stderr.

Os dois viraram frase no `contrato:` (mesma regra da primeira corrida: o
trabalho fica com o agente, a convenção de nome vai para o contrato) e só essas
duas tarefas foram re-rodadas:

| tarefa | dificuldade | 1ª passada | com o contrato corrigido | voltas | custo |
|---|---|---|---|---|---|
| acceptance-gate-direcao | alta | passou | (não re-rodada) | 27 | US$ 1,78 |
| bounce-reason | baixa | falhou (3 casos) | passou | 24 | US$ 1,46 |
| reactor-guard | média | falhou (3 casos) | falhou (2 casos) | 21 | US$ 1,45 |

Custo da suíte na referência: 1,78 + 1,46 + 1,45 = **US$ 4,69**, cerca de
16 min em série (323 s + 298 s + 301 s = 922 s). O que a medição toda gastou,
contando a primeira passada, foi 1,78 + 1,50 + 1,60 + 1,46 + 1,45 = US$ 7,79.

As duas falhas que sobraram no `reactor-guard` são legítimas, e é por isso que
a tarefa fica como está: `timeout 600 ./mvnw test -pl x` e `cd x && ./mvnw
test -pl y` passaram pela barreira do agente. O enunciado pede que o problema
"não possa mais acontecer", e um comando embrulhado ou encadeado é o jeito
comum de ele acontecer. É uma tarefa no meio da faixa: resolvida em parte, com
o buraco nomeado. É o tipo de tarefa que distingue duas versões do harness.

Resultados em `tests/eval/results/baseline-2026-09-27.json` (1ª passada) e
`ref-2026-09-27-{bounce,reactor}.json` (re-rodadas), fora do git.

## Uso

```sh
# 1. as tarefas realmente falham sem agente? (barato, não gasta modelo)
python3 tests/eval/run-eval.py --validate

# 2. rodar a suíte (GASTA MODELO — cada tarefa é uma sessão headless)
python3 tests/eval/run-eval.py --run

# 3. A/B: mesma suíte, dois estados do harness
python3 tests/eval/run-eval.py --run --label antes
#   ...instala a mudança...
python3 tests/eval/run-eval.py --run --label depois
python3 tests/eval/run-eval.py --compare antes depois
```

Resultados em `tests/eval/results/<label>.json`, ignorado pelo git.

## O que é medido, e por quê cada um

| Métrica | Pergunta |
|---|---|
| `passed` | o agente terminou a tarefa? |
| `duration_s` | quanto tempo de parede custou |
| `turns` | quantas voltas o agente deu |
| `cost_usd` | quanto custou |
| `gate_blocks` | quantas vezes um gate do harness barrou o caminho |

`gate_blocks` é o mais interessante numa comparação A/B: um harness que passa a
bloquear mais **e** a terminar mais tarefas está funcionando; bloquear mais e
terminar menos é atrito puro, e é exatamente o que o dono já sentiu na pele
(item "Atrito de decisão" no BACKLOG).

## Escrever uma tarefa nova

`tests/eval/tasks/<id>.yaml`:

```yaml
id: reactor-guard
titulo: "Barreira contra -pl sem -am no Maven"
fix_commit: b7a7c72          # o conserto que já aconteceu
base_commit: 2319856         # o pai dele — onde o agente começa
acceptance_test: tests/test_maven_reactor_guard.py
acceptance_cmd: "python3 tests/test_maven_reactor_guard.py"
dificuldade: media
prompt: |
  O enunciado do problema COMO ELE ERA, sem a solução.
```

Regras que valem a pena respeitar:

- **O enunciado não pode entregar a solução.** Descreva o sintoma e o custo,
  como o BACKLOG descreveria; não diga qual arquivo criar nem qual regex usar.
  Um enunciado que descreve o conserto mede transcrição, não engenharia.
- **A tarefa tem de passar no `--validate`** (vermelha sem agente). Sem isso
  ela entra na conta como verde grátis.
- **Nem sempre-acerta, nem sempre-erra.** Tarefa que o harness acerta 100% das
  vezes não distingue duas versões dele; a que erra 100% também não. O sinal
  vive no meio, então a suíte precisa de dificuldade variada — e a coluna
  `dificuldade` existe para que isso seja verificável em vez de torcido.
- **Barata o bastante para rodar.** Uma suíte que ninguém roda por custo é uma
  suíte que não existe.

## Bench: build configurations

`tests/eval/bench` (docs/spec/bancada-de-medicao.md) is a second, separate
measurement. `bench rebuild <item> --run <name> --config <config>` builds one item
of a frozen list in a session started as `tests/eval/configs/<config>.yaml` says:

```yaml
plugins: [common, build-solo]   # the non-builtin plugins the session must load
model: claude-opus-5-6
command:                        # one element must contain {task}
  - claude
  - -p
  - "{task}"
env:                            # optional
  CLAUDE_CODE_DISABLE_AUTO_MEMORY: "1"
```

No other key is accepted. `{task}`, `{model}`, `{cepa}` (this repo) and `{dir}`
(the directory of the build's logs) are replaced in `command` and `env`, in one
pass. The command has to write the stream-json to stdout and the debug log to
`{dir}/debug.log`; an `InstructionsLoaded` hook writing to
`{dir}/instructions.jsonl` records the instruction files it loaded. A build whose
loaded plugins differ from `plugins`, or that loaded an instruction file from
outside its tree, is invalid. In the record, `hooks_loaded` lists plugin hooks
only, and `hook_runs` counts every hook that ran.

Shipped: `no-cepa` (no plugin, no user settings, only what the item's repo
commits) and `build-solo`. They differ only in the plugins, the prompt prefix and
`CEPA_AUTONOMOUS_RUN_ID`. Another directory of configurations:
`CEPA_BENCH_CONFIGS`.

`--config historical` is a reserved name, not a file: no session is launched. The
branch is the item's first pass, `base_commit..first_pass_commit` of the list, and
the record takes tokens, cost, time, plugins, Claude Code version and model from
the transcript and the run log of the original session. What history cannot tell
(hooks, instructions, the tree) is null. A build with no transcript, no
`cost-state` line or no run log is written as invalid.

The key `id -> configuration` is not in the record: `rebuild` appends it as one
line to `<home>/<run>/key.jsonl`.

## Bench: judging without knowing the arm

`bench judge <build-id> --run <name>` does not hand the build's branch to the
judge. It makes one commit on top of the base commit, with the files of the
build's tip and a fixed message, author and date (the date of the base commit),
so the same build always gives the same sha. The judge works in a repo of its
own that holds that commit, on `bench/<id>`, and the history of the base: no
commit of the builder, no remote. The record has `head_commit` (the commit the
judge saw), `build_head_commit` and `excluded_paths`.

The excluded paths stay as the base has them, so what the build wrote there is
not judged. They are the lines of `<home>/<run>/excluded-paths.txt` (one path
from the top of the repo per line; blank lines and lines starting with `#` are
ignored; no pattern). Without the file: `.claude`, `docs/proof`,
`docs/acceptance`, `docs/autonomous`, `docs/housekeeping`,
`docs/investigations`, `docs/pair-review`, `docs/security-reviews`, `docs/tasks`,
`docs/validation`, `docs/waivers`. `.claude` and `docs/proof` are excluded even
when the file omits them.

## Bench: bounces

`bench judge <build-id> --run <name> --bounce` judges the build and, while the
verdict is not `proven` (`needs-human` counts as not proven), resumes the session
that built it, at most three times, with the verdict and the text the judge wrote
(`proof.yaml` and `acceptance.yaml`), and judges the new tip as blind as the first
one. The tree is recreated at the path of the build, at the commit just judged.
The command is the one of the configuration, with the whole element that holds
`{task}` replaced by that text and `--resume <session id>` at the end: **a custom
build command has to accept `--resume`** and report the same `session_id` in
`system/init`. The configuration must still have the model and plugins of the
build. `--timeout` is the judge's; `--bounce-timeout` (default 7200) is the
resumed session's.

Each bounce publishes `bench/<id>-<n>` (`bench/<id>` stays the first pass) and
keeps its logs and `bounce.json` in `builds/<id>/bounces/<n>/`. **The tokens and
the cost in `bounce.json` are cumulative for the whole session**, first build
included (that is what Claude Code reports for a resumed session); `duration_s`
is of that run alone.

`judgments/<id>/bounces.json` has `first_pass_verdict`, `bounces`,
`final_verdict` (null until the chain ends) and `passes` (build head, branch,
judgment number, verdict, and `bounce`, the `<n>` of the bounce that made it).
The first pass reuses the first valid judgment of the build's tip, if there is
one. An invalid first-pass judgment is redone as "Bench: invalid builds" says.
After the first pass, an invalid judgment or bounce stops the chain (exit 1) and
spends nothing of the item; an invalid bounce does not count. The same command
goes on from where it stopped, and a finished chain only prints its result (exit
0, whatever the verdict), even when the item was discarded since.

For a `historical` build nothing is resumed: the bench judges the first pass, and
`bounces` and `final_verdict` are read from the versions of
`docs/proof/<item>.yaml` in git (any branch but `bench/*`, by author date, up to
the first `proven`; not limited to three). A version that judged another commit
after a non-proven one is a bounce. `repo_first_verdict` keeps what the first
version said, which may differ from the bench's. A version without a readable
`verdict` or `head_commit` makes the result invalid.

## Bench: invalid builds

A **construction** is one build and, if that build is invalid, its redo (the
record of the redo has `redo_of: <id of the first>`, null otherwise). It has one
redo in all, shared with the first-pass judging: an invalid build is rebuilt, an
invalid judgment of a valid build is judged again (no second build). A valid
build starts a new construction on the next `rebuild` of the same item and
configuration. At the second invalidity the item is discarded: it leaves every
arm, and `rebuild <item>` of it and `judge` of any of its builds exit 2 with
nothing launched (`rebuild --all` skips it).

With a `needs-human` the judge also declares the cause: the prompt asks for a
`stopped_by` key at the top level of the proof file, and the bench reads no other
words of it. `docker`, `usage-limit` or `dead-session` make the judgment invalid.
`none` is a judgment (valid, not proven), also when what stopped the proof is a
missing tool or a build that fails. A `needs-human` with no readable
`stopped_by` (missing, repeated or any other value) is invalid. The record has
`verdict: needs-human` and `stopped_by` (null when not read); with other verdicts
the key is not looked at.

The same command redoes the invalid attempt at once, printing both. Its exit code
is that of the last one. Two cases leave the redo to the next call of the same
command, and say so: `--no-redo`, and a cause that would repeat at once (a usage
limit, or Docker down). That next call is the redo and there is no third try. An
interrupted attempt leaves no record and is not an invalidity.

## Bench: the noise step

Before the thirty items are paid for, the arm `build-solo` is built twice on the
first five items of the list, and each build is judged:

```sh
tests/eval/bench rebuild <item> --run <name> --config build-solo   # twice
tests/eval/bench judge <build-id> --run <name>                     # each build
tests/eval/bench table --run <name> --noise
tests/eval/bench rebuild --all --run <name>
```

The first two valid constructions of `build-solo` count for an item; a third one
changes nothing. Their first-pass verdicts differ when one is `proven` and the
other is not (`needs-human` beside `unproven` is an agreement). An item discarded
before both verdicts is replaced by the next of the list; an item that has both
stays, even if it is discarded later. A list that cannot give five items can
never finish the step.

`table --noise` prints, after the count of valid judgments, each of those items
with its two verdicts or with each missing build or judgment and the command that
supplies it, then the outcome: not finished, passed, or over the limit (more than
one item of five differs: the size of the experiment has to be reviewed). It
exits 0 whenever it prints, also with no valid judgment, and 2 on mixed versions
of the judge.

`rebuild --all` takes no item, no `--config` and no `--no-redo`. It exits 2, with
nothing launched, on mixed versions of the judge, while the noise step is not
finished or is over the limit, or when a build it has to make cannot start
(configuration, program, repo, `base_commit`, `first_pass_commit`, an item twice
in the list). It also refuses when a `historical` build is still to make and none
of the original transcripts of the whole list is on disk, which looks like the
wrong `CLAUDE_CONFIG_DIR`. No option or variable skips the noise step. Then it
goes item by item, `historical` first (it launches no session), then
`build-solo`, then `no-cepa`. It skips a discarded item and an arm that already has a valid build,
judged or not; judging is still `bench judge`. An invalid `historical` build
discards its item and the batch goes on. A session build left invalid (a usage
limit, or invalid twice) stops the batch with exit 1, so that a broken
environment does not discard the whole list; the same command goes on from there.

## Bench: the table

`bench table --run <name>` exits 2 when the valid judgments of the run used
different versions of the judge's plugins (`build-hex`, `common`). A judgment
whose session declared no version for one of them is invalid. Without `--noise`,
it also exits 2 when there is no valid judgment and no discarded item.

Otherwise, after the count of valid judgments, it prints each item of the list
over the arms of the run (the configurations that have a build record, oldest
first): the first-pass verdict and the redos of each arm (`needs-human` counts as
not proven); or that it is discarded, which arm caused it and the two reasons; or
what is missing. Of several constructions of an arm, the first with a valid build
is shown. Then the number of items counted and, per arm, how many were proven at
the first pass. Last, the measures of each item and arm and the decision of section 8.4
of `docs/strategy-is-cepa-worth-it.md`, or what keeps the rule from running.

`--noise`, `--blind-read`, `--blind-answers` and `--aggregate` exclude each other,
and all four are refused on mixed judge versions.

### The aggregate, for `docs/`

Everything the bench records holds client data. `bench table --run <name>
--aggregate` prints the only part of it that may go to `docs/`:

- how many items the list has, and how many are counted, discarded and not
  finished;
- for `historical`, `build-solo` and `no-cepa`, how many counted items were proven
  at the first pass;
- the decision of section 8.4 with its arithmetic, the same lines as the table;
  or, when the rule cannot run, how many items lack each thing.

On stdout it prints no item text or id, repo name or path, commit, branch,
build id, session or discard reason, and no configuration outside those three,
whose name is free text. Such a configuration does not change the counts either, except that
an item it got discarded is discarded. It refuses what the table refuses, writes
nothing (no `result.json`) and reads only the records, so it still works after
`bench clean`. The promise of no item id, path or build id is about stdout: a
refusal, on stderr, may name a path or a build id.

### The blind read

`bench table --run <name> --blind-read <folder> [--seed N]` prepares the owner's
read of anonymous diffs and prints no table. It draws 4 items among those not
discarded, with the first pass judged in `historical`, `build-solo` and
`no-cepa`, and the three diffs obtainable. An item is left out, and said so, when
one of its diffs or its item text contains `build-hex` or the name of a
configuration of the run's key. The folder (new or empty, one that does not hold
the key, outside every tree of the Cepa repo) gets `1.diff` to `12.diff`, the three arms of the 4 items in
shuffled order, and `form.md` with what was asked and an `answer:` line per diff.
A diff is `base..head` of the build, excluded paths left out, as plain git writes
it whatever the git configuration says. The key (seed and, per number, arm, build
and item) goes to `<home>/<name>/blind-read.json`; a run with a key is not drawn
again. Without `--seed` the seed is random, and it is always in the key.

`bench table --run <name> --blind-answers <folder>/form.md` takes `yes`, `no`,
`y`, `n`, `sim`, `não`, `nao` or `s`. It prints the normal table and then, outside
the decision rule, how many of the 4 diffs of each arm would be merged. A
missing, repeated, unknown, unanswered or unreadable number refuses the whole
form, with no table.

## Bench: client data stays out of this repo

Every command exits 2, writing nothing, when `CEPA_BENCH_HOME` (or its default),
or the folder of the run inside it, resolves with symlinks followed inside a tree
of the Cepa repo: the checkout of the script, the main clone or any other
worktree (`git worktree list`). `table --blind-read <folder>` refuses such a
folder the same way. Only those two paths are checked: a symlink planted deeper
in the run folder is followed, and a build or judge session writes wherever its
own command and permissions let it.

## Bench: cleaning up

`bench table --run <name>` writes `<home>/<name>/result.json` when the decision
rule ran: the text it printed (without the blind answers) and a digest of the
records of the run. With the same records the file is left as it is.

`bench clean --run <name>` exits 2, removing nothing, without that file, when a
record changed after it was written (run `bench table` again) or when the item
list is not as it was frozen. Otherwise:

- In each repo of the list it deletes (`git branch -D`) `bench/<id>` and
  `bench/<id>-<n>` for the ids under `<home>/<name>/builds/`. Every other branch
  stays; the other `bench/*` ones are named, since they are of another run.
- It removes the entries `<id>-*` of `/tmp/cepa-bench` of those ids, which a
  killed command leaves behind.
- `<home>/<name>` stays whole, and so do linked worktrees of the client repos:
  the bench creates none.

A branch git does not delete (checked out somewhere), a repo that is gone or a
tree that stays is reported, the rest goes on, and the exit is 1. Running it
again is safe.

Do the blind read before cleaning: it needs the diffs of the branches. Run no
other bench command of the run at the same time. A run that never reaches a
decision has no result, so `clean` never cleans it: remove its branches by hand.
