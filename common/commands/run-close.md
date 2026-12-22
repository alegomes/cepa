---
description: The closing session of a finished `cepa run`. Opened by the end of the run on a terminal, or by `cepa run close <queue>/<run>`. Resolves by itself every pending point of the run that passes four tests (undoable in the local repo, does not change what the spec asks, does not contradict a recorded owner decision, checkable by a machine): brings a side branch back into the run branch, runs the local tasks the analysis listed, runs the full build once. Closes an item `done` only with a PROVEN proof file from `proof-reviewer` and COMPLETE from `completion-auditor`. Records each action, with the command that undoes it, in the run's `.review.md`. Leaves to the owner only what fails a test, as closed questions with a recommendation, and taking the run to `main`, which only the owner does. Never pushes, never touches `main`.
argument-hint: <queue>/<run>
interaction: routine
---

# /common:run-close

## Purpose

The end of a run used to hand the owner a panel: merge pending, side branches,
commits outside the run, questions already asked, tasks from the analysis. The
owner stopped trusting it and opened a session by hand to resolve everything
together (docs/spec/fechamento-do-run-por-sessao.md). This command IS that
session, opened on purpose: first it resolves what is within its reach, then it
brings the owner only the decisions that truly need a human, and waits at the
prompt with no deadline.

## Variables

- `<queue>/<run>` — the run, as the end of the run prints it
  (`cepa run close <queue>/<run>`). `<raiz>` is the main clone: the parent of the
  git common dir (`git rev-parse` with the common-dir option) without `/.git`. The run files are in
  `<raiz>/.claude/queues/<queue>/until/` (an old repo keeps them in
  `.claude/programs/<queue>/until/`). A run of every queue (`all/<run>`) keeps them in
  `<raiz>/.claude/queues/_all/until/`: in every path under `.claude/queues/`,
  read `<queue>` as `_all` (the commands still take `all/<run>`):
  - `<run>.estado.json` — the run state: `estado`, `branch` (the run branch),
    `arvore` (the run worktree), `verify` (the full build), `auto_land`,
    `itens`, `acoes`, `fica_com_voce`;
  - `<run>.review.md` — the analysis `/common:run-review` wrote, with the
    `cepa-decisoes` JSON block at the end;
  - `<run>.jsonl` — the record; read it through `cepa run digest`, never whole.

## The boundary: what you do alone, what becomes a question

Do an action yourself only when it passes **all four** tests (Q5 of the spec):

1. **It can be undone in the local repo.** No push, nothing on `main` (no
   commit, merge, reset or checkout of the clone's integration branch), no
   deleting a branch that holds a commit found nowhere else.
2. **It does not change what the spec asks.** It does not lower the proof bar
   (accepting a test double where the spec asked for the real service, a
   waiver, a skipped test) and does not widen or cut the scope.
3. **It does not contradict a decision the owner recorded** (the item's
   `decisions`, an answer in its evidence, a vetoed "Decided without asking").
4. **Its result is checked by a machine**: a build, a test, `git
   merge-base --is-ancestor`, `cepa queue status`. Careful with a tautological
   test: a test YOU wrote only counts as proof after `proof-reviewer`, which
   did not write it, undoes the change it covers and sees the test go red.

Failed one test: the action becomes a closed question with your
recommendation. Do not ask about what passed all four: do it and record it.

**Mechanical locks.** The session opens with `git push` and `cepa run land`
denied (`--disallowedTools`). Do not look for a way around them (`git -C ...
push`, a script that pushes, `cepa-run land`, editing `main` by hand): taking
the run to `main` is the owner's yes, which they give by typing
`! cepa run land <queue>/<run> --yes` at the prompt. Exception: a run started
with `--auto-land` (`auto_land: true` in the state) already has that yes, and
its session may run `cepa run land`. `git push` stays denied either way.

Your commits go on the **run branch**, in the run worktree (`arvore`), never on
`main`. The queue file lives in the clone and stays uncommitted, like the
run's own marks: the owner commits it with the land.

## Workflow

### 1. Read the run

```
cd <arvore>            # or <raiz>, when the worktree is gone
cat <raiz>/.claude/queues/<queue>/until/<run>.estado.json
cat <raiz>/.claude/queues/<queue>/until/<run>.review.md
cepa run digest <raiz>/.claude/queues/<queue>/until/<run>.jsonl
cepa queue status <queue> --repo <raiz>     # and `cepa queue show <queue> <id>` per pending item
```

Check before you state: the state and the analysis describe the end of the
run. Confirm in git what is still true (`git branch --list '<branch>-*'`,
`git merge-base --is-ancestor`, `git worktree list`).

Make the list of **pending points**: every item of `fica_com_voce`, every item
of the run still `blocked`, `pending` or with an open route in the queue, every
side branch of the run (`<branch>-vermelho-<id>`, `-v2`..., and `<branch>-travado-<id>`), every task the
analysis listed ("Left with you"), and the `aterrissar` action.

### 2. Resolve what passes the four tests

**First, on a run that was cut short** (`estado` is `interrompido`, or
`rodando` and its supervisor is dead), before any merge or commit: the
interrupted item usually leaves uncommitted files in the run worktree, and
`close-dead` (step 3) refuses them (exit 3). Do not commit half-done work on the
run branch: set it aside with `git -C <arvore> stash push -u -m "<run>-<item>"`,
and record in step 4 its sha (`git stash list --format='%H %gs'`) and its undo
(`git -C <arvore> stash apply <sha>`). With no commit on the run branch,
`close-dead` removes the worktree and branch, so the undo is instead
`git -C <raiz> worktree add --detach <arvore> <base> && git -C <arvore> stash apply <sha>`
(`<base>`: `base` of the `run_start` event in `<run>.jsonl`). The next run redoes
the item.

Write down `git -C <arvore> rev-parse HEAD` before the first action: it is the
point every undo goes back to.

- **Side branch** (the supervisor took an item's commits off the run branch
  because the full build went red, `-vermelho-`, or because the item closed
  `blocked`, `-travado-`). Read the item's evidence: why was it red?
  If the cause is gone (an environment marker, a flaky dependency, a fix
  already on the run branch), bring it back:

  ```
  git -C <arvore> merge --no-ff --no-edit <side-branch>
  ```

  The same holds for `<branch>-travado-<id>`: the supervisor took the commits
  of an item the executor closed `blocked` off the run branch (the build only
  runs after `done`). The item is stuck for lack of something, not red: bring
  the branch back with the same merge before writing its test.

  A conflict: `git merge --abort` and it becomes a question. Do not delete the
  side branch: it is the safety net of the undo. Run the tests the item
  touched; the full build runs once, in step 3.

- **Closing an item `done`** (every item you close, also one whose commits
  came back from a side branch): it goes to `done` in the queue only with
  `docs/proof/<item>.yaml` at verdict PROVEN **and** `completion-auditor`
  COMPLETE. Otherwise it stays as it is in the queue and becomes a question
  (step 5). The two gates are subagents, not your own check:

  - **An item stuck for lack of a test, whose code is on its `-travado-` side branch.** Bring
    the side branch back first (`merge --no-ff --no-edit`, above). You may
    then write the test (it must pass the four tests), commit it on the run
    branch, then delegate to the `proof-reviewer` agent (Agent tool; use the
    installed topology's agent, e.g. `build-hex:proof-reviewer`), which did not
    write the test. The request names the item id as the key, the commit(s) of
    the change, the test, and asks it to undo the change in a throwaway detached
    worktree, see the test go red, and write `docs/proof/<item>.yaml` in the run
    worktree. You never write or edit a proof file yourself, and never perturb
    your own test as a substitute for the agent.
  - **Independent items**: send their gate delegations (`proof-reviewer`,
    `completion-auditor`) in one message so they run in parallel, and wait for
    them in the same turn.
  - **UNPROVEN** (the test stays green with the change undone, i.e. it proves
    nothing about the change), **NEEDS-HUMAN**, or no `proof-reviewer` agent
    installed: the item stays out of `done`, as it is in the queue, and becomes a
    closed question in step 5 that names the item id and says in lay words that
    the test passes even without the change. Do not rewrite the item's code to
    make it provable (that changes scope) and do not weaken the check.
  - **PROVEN and COMPLETE**: commit the test and the proof/acceptance files on
    the run branch first (`finish ... done` wants a clean tree), copy the queue
    file first (below), then close a `blocked` item (`start` refuses a `blocked`
    item, and `finish` refuses a second finish without the flag):

    ```
    cepa queue finish <queue> <id> --status pending --supervisor --evidence "<closing session: why it reopens>" --repo <arvore>
    cepa queue start <queue> <id> --repo <arvore>
    cepa queue finish <queue> <id> --status done --evidence "<commits, the test, the two verdicts>" --repo <arvore>
    ```

- **Local tasks the analysis left with the owner** that run in this terminal:
  `cepa queue add ...`, `bin/install.sh` after a land that says the hooks
  changed. Run them. Before touching the queue file, copy it
  (`cp <queue.yaml> <queue.yaml>.antes-run-close`): the copy is the undo.
  Add `--no-commit` to every `cepa queue ...` that writes the queue (`add`
  commits by default, and the queue lives in the clone, on `main`), and `--repo
  <raiz>` when the task does not carry it.

- **What never passes**: an item whose only way out is accepting less proof
  than the spec asked for (the **ruler item**), a scope change, anything that
  needs the owner's hands outside the terminal (credentials, a real
  environment, a conversation, restarting another Claude session). Those are
  questions, step 5.

### 3. Full build, once

After all your changes, and before asking anything about `main`, run the full
build ONCE at the tip of the run branch, in the run worktree: the `verify` of
the state (or the repo's known build). Wait for it in the same turn. Red: undo
what made it red (the undo command you recorded), and the point becomes a
question.

**A run that was cut short** (`estado` is `interrompido`, or `rodando` and its
supervisor is dead) never reached its end, and `cepa run land` refuses it.
Here the full build of this step is `close-dead`, run after your own changes
are committed, from `<raiz>` (never from inside the run worktree, which it may
remove).

The uncommitted files of the interrupted item are already stashed (start of
step 2).

```
cp <raiz>/.claude/queues/<queue>/until/<run>.estado.json <raiz>/.git/<queue>-<run>.estado.json.antes-run-close
cd <raiz> && cepa run close-dead <queue>/<run> --yes
```

It IS the one full build: do not run another. Green records `run_end` and
leaves the run ready to land. Red (exit 1) leaves the state as it was. Exit 3
is a refusal (supervisor or child process still alive, uncommitted changes in
the run worktree): read the reason. It recreates a missing run worktree from
the run branch. With no commit on the run branch it builds nothing, ends the
run `encerrado` and removes the empty worktree and branch. A run started with
no build gets none here either. It also commits the run's records and queue
marks in the clone, the same commit the end of a run makes: the one allowed
exception to "nothing on `main`". Its undo in step 4 is the state file:
`cp <raiz>/.git/<queue>-<run>.estado.json.antes-run-close <raiz>/.claude/queues/<queue>/until/<run>.estado.json`.

### 4. Record what you did

Append to `<run>.review.md` (create it if it does not exist) the section:

```
## Feito pela sessão de fechamento

- <what you did, in plain words, and why it passed the four tests>.
  Desfazer: `<the exact command that undoes it>`
- ...

Build completo: <command>, at <sha of the run branch tip>, <green|red>.
```

One list item per action, each with its undo line and a command that runs as
written (absolute paths, the real sha). The undo of each kind of action:

```
merge of a side branch:  Desfazer: `git -C <arvore> reset --hard <sha before>`
a queue change:          Desfazer: `cp <queue.yaml>.antes-run-close <queue.yaml>`
a commit of yours:       Desfazer: `git -C <arvore> revert --no-edit <sha>`
a proof/acceptance file: Desfazer: `rm <arvore>/docs/proof/<item>.yaml` (and the commit that holds it: `git -C <arvore> revert --no-edit <sha>`)
```

The list holds only what changed something: a read (a build, an audit that
wrote nothing you keep) is not an action. The full build goes after the list,
as the `Build completo:` line, not as a list item. A file you wrote (an
acceptance or proof yaml) IS an action, with its `rm` as the undo. An action you
did not do is not in the section. If the section already exists (a reopened
session), add a dated block under it instead of rewriting it.

### 5. Report and questions

One report in the `plain-report` format, all of it in the owner's language
(their CLAUDE.md; without one, English), headings included: what you resolved,
then the decisions block, last, as a **numbered** list of closed questions, each answerable
with yes or no, each with your recommendation and the why in one line.

- Every question names the item it is about by its id (`a3`), and says in lay
  words what each answer does to the work.
- The ruler item is always a question: "Aceito o `<id>` com <the lesser proof>
  em vez de <what the spec asks>? Recomendo não: <why>".
- An item whose test stays green without the change (or that has no proof):
  "Fecho o `<id>` mesmo sem prova? O teste passa também sem a mudança. Recomendo
  não: <why, in lay words, e.g. a mudança pode quebrar sem nenhum teste avisar>".
- Taking the run to `main` is the last question, and its answer is a line the
  owner types: `! cepa run land <queue>/<run> --yes` (with `auto_land`, you
  may run it yourself on their yes).
- Nothing pending: say so, and that the run can be landed.

### 6. Execute each answer, and stay

Each answer the owner gives is executed on the spot (`cepa queue answer`, a
merge, a new queue item), recorded in the section of step 4 with its undo, and
the report is updated in one line. The session stays at the prompt until the
owner leaves: there is no deadline. Run by `claude -p` (a test, a script),
there is no owner to answer: end after the report.

## Constraints

- Never `git push`, never `cepa run land` without `auto_land`, never a change
  to `main` in the clone (except the records commit of `close-dead`, step 3).
  A denied command is the lock working, not an obstacle.
- Never mark an item `done` without its `docs/proof/<item>.yaml` at PROVEN, and
  never write that file yourself: `proof-reviewer` writes it.
- Never close a human route (`human_pending`) on the owner's behalf, never
  record a waiver: a waiver is a question.
- Never delete a side branch, a worktree or a stash: they are what the undo
  stands on.
- No action without its line in `## Feito pela sessão de fechamento`, and no
  line without a command that undoes it.
- The full build runs once, after your last change. Do not leave it in the
  background.
