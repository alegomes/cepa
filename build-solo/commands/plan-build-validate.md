---
description: Run the build-solo workflow on one well-scoped task — pair-dev implements, pair-reviewer reviews, the orchestrator runs the project's full test suite and commits. The flow /common:autonomous-start and /common:queue-run dispatch to when .claude/topology says build-solo.
argument-hint: <task description>
interaction: routine
---

# /build-solo:plan-build-validate

## Purpose

The three verbs of the other topologies, at pair size: the task description
is the plan, `pair-dev` builds, `pair-reviewer` plus the full test suite
validate. There is no planning-lead and no spec file — if the task needs one,
it is the wrong topology (see rule 4 of `build-solo-topology.md`).

This command exists so a repo wired to `build-solo` can run an unattended
queue: `/common:autonomous-start` and `/common:queue-run` dispatch to
`/<topology>:plan-build-validate`, and without it they abort.

## Variables

- `$ARGUMENTS` — the task description, passed verbatim to `pair-dev`.

## Instructions

You are the orchestrator. Do not edit source yourself — route through
`pair-dev`. (Step 0 only writes the list of deliveries in a temp directory
and, after the owner's yes, the queue through `cepa-queue write`.) Apply `till-done` and `scope-discipline`: the task is what
`$ARGUMENTS` says, not what is nearby.

## Workflow

### 0. Count the deliveries (before any delegation)

One item built as one run lets a single stuck delivery hold all the others,
and its final proof covers everything at once. A queue gives each delivery
its own audit and proof. So, before Plan or Build, count what the request
asks for.

1. List the deliveries `$ARGUMENTS` names. An independent delivery is one
   that can be built, proven and closed without the others. Do not split one
   delivery into its layers or files, and do not invent deliveries the
   request does not name. Write the list as JSON in a temp directory
   (`mktemp -d`), never inside the repo: `[{"id": "c1", "title": "..."}]`,
   plus `"needs": ["c1"]` on a delivery that cannot close without another.
2. Run the count (it reads, writes nothing, needs no queue) and keep the
   output as the proposal file:

   ```bash
   python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" split --deliveries <list.json> --request '<short label of the request>' --json > <proposal.json>
   ```

   The label is one line you write yourself, in single quotes, with no quote,
   backtick or `$` in it. Never paste `$ARGUMENTS` or a delivery title into a
   shell line.

3. Read `propose` and `ask` in the output:
   - `propose: false` (fewer than 4 independent deliveries; a chain counts
     as one): go on to step 1 as usual and say nothing about this step.
   - `propose: true` and `ask: true`, and the owner opened this run directly
     (the owner typed the command): ask ONE closed question, in Brazilian
     Portuguese, before any delegation. Number the deliveries, recommend
     yes and say why. Shape:

     ```text
     O pedido tem N entregas independentes. Em vez de construir tudo como
     um item só, proponho uma fila com uma lista só, sem blocos:
     1. ...
     2. ...
     Recomendo sim: se uma entrega travar, as outras seguem, e cada uma
     tem auditoria e prova próprias. Crio a fila <nome> com essas N
     entregas, sem construir nada agora?
     ```

     - Yes (it also confirms the list, do not ask again): choose a name that
       is free (`python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" check-name <name>`
       exits 0 and `.claude/queues/<name>` does not exist), then
       `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" write <name> --items <proposal.json> --source '<short label of the request>' --no-blocks`
       (`--no-blocks` because `write` refuses 10 or more open items without
       a division, and independent deliveries have no meaningful blocks).
       Do NOT build anything here. `write` leaves the queue staged and prints
       the commit command: pass it on. End by pointing the owner to
       `/common:queue-run <name>` and stop.
     - No: go on to step 1 as one item.
   - `propose: true` and `ask: false` (unattended: `CEPA_RUN` or
     `CEPA_AUTONOMOUS_RUN_ID` is set), or this command was called by another
     command (`/common:queue-run`, `/common:autonomous-start`,
     `/common:session`, a drain): never ask and never write the queue. Build
     as one item and put the proposal in the Report as **Queue proposal**, so
     whoever called you carries it.

### 1. Build

Delegate to `pair-dev`:

> Implement: **$ARGUMENTS**
>
> Read 2-3 sibling files first and match their conventions. If the change
> alters behavior, add or update the test that shows it. Report: paths
> touched, the test that covers the change, non-obvious decisions, and what
> the reviewer should look at extra-carefully. If this is bigger than one
> pass, say so and stop.

### 2. Review

Delegate to `pair-reviewer`, passing `pair-dev`'s report. `NEEDS-FIX` goes
back to `pair-dev` once; a second `NEEDS-FIX` is `BLOCKED` with the
disagreement named. `OK-WITH-NOTES` whose notes are fixes goes back too.

Pass the item id (queue item id or card key) too, so `pair-reviewer` writes
`docs/pair-review/<id>.yaml`; commit that file with the change.
`cepa-queue finish --status done` refuses a build-solo item that changed
code without it (verdict `OK` or `OK-WITH-NOTES`).

### 3. Validate

Run the project's full test suite yourself, in the foreground, and read the
result in this same turn. The command is the one the repo names (`CLAUDE.md`,
`README.md`); otherwise the first of `tests/run-all.sh`, `make test`,
`npm test`, `pytest` that exists. A red test that was already red before the
change is named as such, with the evidence (the same test red at the base
commit), never silently accepted.

Inside an unattended run (`CEPA_RUN` set) the full suite belongs to the
supervisor, which runs it after your `finish`: do not run it. Run the repo's
quick check (the line in `.claude/quick-check`, here `tests/run-all.sh
--quick`) plus the tests of what you touched (`tests/run-all.sh --quick
<terms>`), through the runner and not `python3 tests/x.py`, since the runner is
what equals the supervisor's environment. `cepa-queue finish --status done`
reruns the quick check, so allow that call a Bash timeout of 600000.

### 4. Commit

Commit the change on the current branch with a message that says what and
why. No push, no merge — landing is the caller's job.

## Report

- **Built:** paths touched and the commit SHA
- **Review:** `pair-reviewer`'s verdict
- **Tests:** the suite command and its result
- **Verdict:** `READY` or `BLOCKED` (with the specific reason)
- **Queue proposal:** only when `propose` was true and the question was not
  asked (unattended run or called from another command): the number of
  independent deliveries, their titles, and that the request was built as one
  item. Omit the line otherwise.

## Constraints

- Don't edit source in the orchestrator — delegate to `pair-dev`.
- Don't skip the reviewer or the suite to save time.
- A build left running in the background is not a result: wait for it.
