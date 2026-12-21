---
description: Run the canonical build-team workflow — plan with planning-lead, build with engineering-lead, validate with validation-lead. Each step delegates further to its own workers.
argument-hint: <task description>
interaction: routine
---

# /plan-build-validate

## Purpose

Run the full plan → build → validate flow on a task that needs all
three phases: a spec from planning, code from engineering, a verdict
from validation. For tasks that only need one or two phases, delegate
to those leads directly instead of running this command.

## Variables

- `$ARGUMENTS` — the task description, passed verbatim into the
  planning-lead delegation.

## Instructions

You are the orchestrator. Do not write files yourself (the one exception is
step 0: the list of deliveries in a temp directory and, after the owner's
yes, the queue through `cepa-queue write`). Drive the three
leads in sequence, synthesize their outputs, and report back to the user
with the final verdict and links to artifacts.

Apply the `till-done` skill at every step: don't accept a partial return
when a worker should have pushed through. Route back rather than wrap
with caveats.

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

### 1. Plan

Delegate to `planning-lead`:

> Produce a one-page spec for the following task: **$ARGUMENTS**
>
> The spec must cover: Goal, Approach, Trade-offs, Open questions,
> Assumptions, Biggest risk. Write it to `specs/<short-slug>.md`.

Wait for `planning-lead` to return with the spec path and a short summary.

### 2. Build

Delegate to `engineering-lead`:

> Implement the change described in `specs/<spec-from-step-1>.md`. Name
> integration seams up front and delegate to your team in parallel where
> possible. Report what was built (paths), what was *not* built and why,
> and any risks the validation team should specifically look at.

Wait for `engineering-lead` to return with paths + risks.

### 3. Validate

Delegate to `validation-lead`, passing the engineering-lead's report:

> Validate the changes from the previous step. Run QA in parallel with a
> security review. Produce a verdict: READY-TO-SHIP, READY-WITH-CAVEATS
> (with the caveats), or BLOCKED (with the specific reason).

Wait for `validation-lead` to return with the verdict.

## Report

A single concise message back to the user:

- **Spec:** `specs/<slug>.md`
- **Built:** files touched (from engineering-lead's report)
- **Verdict:** the validation-lead's verdict (one of the three)
- **Notes:** caveats or follow-up actions
- **Queue proposal:** only when `propose` was true and the question was not
  asked (unattended run or called from another command): the number of
  independent deliveries, their titles, and that the request was built as one
  item. Omit the line otherwise.

If the verdict is `BLOCKED`, do **not** hide that — it's the most
important signal. Surface the specific reason and propose the next step
(usually a follow-up `engineering-lead` delegation to address the block).

## Constraints

- Don't edit code yourself. The orchestrator delegates only.
- If at any step a lead returns asking for clarification on the user's
  request, answer it from the conversation context — don't bounce back
  to the user unless the ambiguity is genuinely unresolvable from what
  they said.
- Keep the user-facing report short. The leads' detailed reports stay
  internal; the user gets the synthesis.
