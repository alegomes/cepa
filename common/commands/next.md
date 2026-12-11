---
description: Answers "and now, what do I do?" at any moment: reads the `single-track` queue (.claude/queues/<name>/queue.yaml) and names ONE next step with the why recorded at prioritisation. Tells apart the two kinds of next that blur in silence: a pending human action (validate by hand, approve a PR, rotate a secret) and the next item. Needs no Jira: with board-flow.yaml present it reconciles against the live board; without it, answers from the queue and says the statuses are self-reported. Read-only by default; --sync records the reconciliation.
argument-hint: [--queue NAME] [--offline] [--sync]
interaction: routine
---

# /common:next

## Purpose

Answer the literal question — *what do I do next?* — at any moment, not only
when a card happens to close.

`/common:queue` writes the order down (from a spec, from a `/board-flow:triage`
classification, or dictated by hand) and `execute`/`fix`/`prove` point
forward when a card ends. Neither helps in the middle of a long session, which
is where the thread actually dissolves: three rounds of proof gate, four cards
opened, two scope decisions, and the original objective is buried under the
trail of how you got here. `/common:recap` reconstructs what **was done**;
nothing reconstructs what is **left to do**.

Two different questions hide inside "what next", and they compete in silence:

- **What is pending on ME** — validate a fix by hand, approve a PR, rotate a
  secret, cut a release. Nobody else can do it, and it accumulates invisibly.
- **What is the next item** — the next unblocked item of the plan.

This command separates them, then names **one** recommended step.

**A tracker is optional.** The plan is a file, not a board projection: an item's
`id` is a card key *or* an anchor in whatever source the work comes from
(`"P9 do BACKLOG"`, an ADR, an issue number). Where a tracker exists and
`board-flow` is installed, this command reconciles against it; where it doesn't
— a repo whose demands live in `BACKLOG.md`, like this one — it answers from the
plan and says plainly that the statuses are self-reported.

## Variables

- `--queue NOME` — plan to read, i.e. `<queues>/NOME/queue.yaml` (`<queues>`
  defined in step 1 — always the main clone's, never the current worktree's).
  `--plan` is still accepted.
- `--offline` — skip the tracker round-trip even when one is configured. Use for
  an instant answer or with no network. Say in the report that the answer wasn't
  reconciled.
- `--sync` — write the reconciliation back into the plan (step 4). Without it
  the command is 100% read-only and only *reports* the divergences.

## Workflow

### 1. Locate the plan

**`<queues>` = `<main-root>/.claude/queues`**, where `<main-root>` is the
parent of `git rev-parse --git-common-dir` with the trailing `/.git` removed —
inside a linked worktree that is the MAIN clone, not this tree; anywhere else it
equals `git rev-parse --show-toplevel`. Never resolve the plan against the
current directory: the plan is repo state, and a session worktree's own
`.claude/` starts empty in any repo whose `.gitignore` covers `.claude/`
(rationale in `docs/execution-plan.md`, "Where the file lives").

In order, first hit wins:

1. `--queue NOME` → `<queues>/NOME/queue.yaml`, else (queue not migrated yet)
   the legacy `<main-root>/.claude/programs/NOME/plan.yaml`.
2. Exactly one `<queues>/*/queue.yaml` (or legacy
   `<main-root>/.claude/programs/*/plan.yaml`; the new layout wins when a name
   exists in both) with `mode: single-track` → that one,
   whatever its folder is called. This is the normal case: one queue per repo
   (owner decision 2026-09-25, "Um papel por fonte" in the BACKLOG). A repo with
   `board-flow.yaml` whose only queue is `wego-todo-agosto/` resolves here — the
   project key in the board-flow config plays no part.
3. More than one → list them (folder name, `source:` line, item counts by
   status) and ask which; don't pick for the user. **Never pick
   `<queues>/<project_key>/queue.yaml` automatically because `board-flow.yaml`
   names that key.** A project key names a project, not a slice of work:
   `WEGO/` and `WEGO-in-progress/` (wego-acesso-backend, 2026-08-18) are two
   slices of one project, and a key-based rule picks one of them silently,
   every time. The folder name is a **work slice** (`wego-todo-agosto`,
   `wego-review-followups`); naming the only queue after the project key is
   fine, and is what `/common:queue <project_key> --from-jira` does — but the
   name is a label, not a lookup key.

This is the same rule `cepa-queue status` / `cepa-queue batch` apply when no name
is given (one queue → that one; several → `há mais de uma fila; diga qual`, i.e. "there is more than one queue; say which"), so
the prose and the tool cannot drift.

**Before declaring absence, look where a lost plan actually is.** A session
running in a worktree that reads only its own `.claude/` will report a plan dead
that is sitting in the main clone — that happened on 2026-08-18 and cost a
triage. Two cheap checks, in this order:

1. `ls <main-root>/.claude/queues/*/queue.yaml <main-root>/.claude/programs/*/plan.yaml`
   (the new layout and the legacy one, which `cepa-queue migrate --all` moves) — the anchoring above already
   points here, so this is a check that the resolution actually ran against
   `<main-root>` and not against the current tree.
2. `ls <main-root>/.claude/rescued/*/queues/*/queue.yaml <main-root>/.claude/rescued/*/programs/*/plan.yaml` — artifacts the
   rescue net carried out of a removed worktree (`_wtlib.rescue_artifacts`; the
   🛟 SessionStart notice announces the folder). A hit here means a plan was
   written inside a worktree that no longer exists.

If a rescued plan turns up, **never copy it over the live one and never treat it
as the newer truth.** Read the `source:` line and the header of both, count
`items` in each, and put both counts in front of the user: a rescued file is
often a partial run (on 2026-08-18 the rescued copy held 14 items and the live
one 47, and overwriting would have been the real loss). Merging is the user's
call, and `/common:next` doesn't do it silently.

**No plan file, but this session has a recorded intent.** Before declaring
absence, run (read-only):

```
python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-intent" state
```

The first line is `state: <empty|normal|fulfilled|other-session>`; the command
classifies, not your eye. `normal` → answer from it: the next step is the
current step of the session plan (passo atual, with its name) and the one after
it; `fulfilled` → the next step is `/common:wrap-up`; `other-session` → show the
question the output carries and wait, don't treat that intent as this session's;
`empty` → carry on below. Say that the answer comes from the session intent, not
from an execution plan (no queue, no reconciliation). Never run this fallback
when a plan was found above: a plan answers first.

**No plan file anywhere, including those two places, and the intent is `empty`.** Don't manufacture an
order — an order nobody chose is worse than an admitted absence, because it reads as a decision. Say there is no
execution plan, then say "rode /common:whatnext" (in pt-BR to the owner) — in one
short sentence, that it is the command that lists the possible next steps,
without running any.

Then, as a courtesy, list whatever candidates you can see (the `to_do` cards, or
the source's open items) **as an unordered set**, labelled as such.

### 2. Read the plan

Parse it (schema `common/plan-schema.yaml`). Refuse `mode: parallel-waves`:
that's a maestro program — point at `/maestro:run`, don't try to linearise it.

Collect, in plan order:

- **open human debt** — every item (any status, including `done`) whose
  `human_pending` is a real route rather than the explicit null;
- **maestro waves waiting to land** — run
  `python3 maestro/bin/maestro-programs . --aguardando-merge` (it reads the same
  main-clone root). Each line it prints is a program whose slices finished
  (`DONE`) and nobody merged. That is human debt too: the merge train only runs
  while the `/maestro:run` session is alive, and when it dies the branches sit
  there with nothing on disk saying so (WEGO-paralelo wave 1, 2026-08-24: five
  ready branches, merged by hand hours later). List each line verbatim under
  "Pendente com você" (pending with you) — "5 slices terminadas esperando merge"
  (5 finished slices waiting for merge) — with
  `/maestro:resume <programa>` as the route. Empty output means nothing waits;
- **`cepa-until` runs waiting to land** — run
  `python3 common/bin/cepa-until pending --repo .` (same main-clone root).
  Each line is a night whose branch `until/<run>` is waiting for the owner: the
  run never touches the main branch, and nothing else on disk says it waits.
  A line that starts with `closed:` is the opposite: a night this same call
  just closed (`landed` or `discarded`), printed only once. Report each
  `closed:` line verbatim in a short block of its own, "Fechado agora" (closed
  just now), right before "Pendente com você", and never under "Pendente com
  você": nothing in it waits for the owner. List every other line verbatim
  under "Pendente com você", with the `cepa-until land <fila>/<run>` it prints
  as the route (without `--yes` it only shows the plan). No `closed:` line
  means no "Fechado agora" block; empty output means no run waits;
- **the candidate** — the first `pending` item whose `blocked_by` contains no
  unfinished item;
- **the candidate's block** — when the queue declares `blocks:` and the
  candidate has a `block:`, run
  `python3 common/bin/cepa-queue batch <nome> --max 1 --json --repo .` and read
  `batch[0].block` and `batch[0].block_progress` (`id`, `name`, `done`,
  `total`), but only when `batch[0].id` is the candidate's id. When it
  differs (an orphan `in_progress` item returned as runnable, the candidate
  deferred because it is live-reserved) or `batch` is empty, omit the block
  line: that block belongs to another item. Never count by eye: the dropped items stay out of `total`, and that
  rule lives in the command. `block: null` (or no `block_progress`) means no
  block to show. This command only SHOWS the block: it never filters the queue
  by it and never chooses the candidate by it (CS-11 of
  `docs/spec/blocos-de-fila.md`);
- **blocked items ahead of the candidate** — each with what blocks it, so a
  stalled top-of-queue is visible instead of silently skipped.

### 3. Reconcile against the tracker (only if one is wired; skip if `--offline`)

**The plan is a hypothesis, not a contract.** It records what was true when it
was written; the tracker is what is true now.

**No tracker wired** (no `board-flow.yaml`, or `board-flow` not installed): skip
this step and **say so in the report** — the statuses are self-reported by the
plan, nobody verified them. That is a weaker answer than a reconciled one, and
the user is entitled to know which of the two they got. Do not substitute a
guess: git history proves a commit exists, never that an item is *done*, and
inferring `done` from a commit message is exactly the false confidence the
`done`-confidence ladder exists to prevent.

With a tracker, delegate the read to `atlassian-expert` — the only agent that
talks to Jira — and ask for it as a file, not as prose:

> Command: next
>
> Read the current status of these Jira issues: `<keys in the plan>`. Also list
> the keys currently in `<defaults.status_map.to_do>` for project
> `<project_key>`. Return JSON: `{"cards": [{"key": ..., "status": "<the
> literal Jira status name>"}], "missing": ["<keys Jira reports as
> nonexistent>"]}`. Do not transition anything.

Then hand it to the comparator — **do not compare by eye**:

```
python3 common/bin/cepa-queue reconcile <nome> --board <arquivo.json> --repo .
```

The rule below is what that command implements. It lives in code (and has
tests) so that the batch runner — `/common:queue-run`, which reconciles before
mounting a batch — uses the same rule instead of a second, drifting copy of it.
Read its output; don't re-derive it:

| Plan says | Board says | Reading |
|---|---|---|
| `pending` | done | someone finished it elsewhere → mark `done`, and **ask what its human validation route was** — that debt is otherwise lost |
| `pending` | in progress | a live session may be on it → warn before you start it too |
| `done` | in progress / to do / Won't Do / gone | **stays `done`** (rule R3: status never demotes a `done` item — the old demotion reopened 11 finished cards in wego-acesso-backend) → it comes back as a warning; name it, and reopening it is the user's call, through `/common:queue` |
| item present | card gone / Won't Do | → `dropped`, with the reason |
| — | in `to_do`, absent from plan | the plan is stale or was truncated by `--max` → **name these cards**; never fold them in silently as if they'd been prioritised |

Divergences change the answer, so reconcile **before** choosing the candidate,
not after.

### 4. Sync (only with `--sync`)

Write the reconciled statuses back to the plan by re-running the same command
with `--apply` — never by editing the YAML by hand, which bypasses every
refusal it makes:

```
python3 common/bin/cepa-queue reconcile <nome> --board <arquivo.json> --apply --repo .
```

It merges, never overwrites: `why` and `human_pending` survive on every item,
`dropped` items keep their reason, and each write leaves a `reconciled` stamp
saying the status came from the board rather than from work done here.
Cards found on the board but absent from the plan are **not** appended — they
were never given a position or a rationale, and inventing one here would forge
exactly the decision this whole mechanism exists to preserve. Say they're
missing and that `/common:queue <key> --from-jira` is what places them — `/board-flow:triage` classifies them and gives them a position, and the writer records it.

**Closing human debt.** `reconcile` never touches `human_pending` — closing one
is the user's, and this command's, alone. A `human_pending` is cleared by
`cepa-queue answer <nome> <id> --answer "<what the user saw>"`. Without a
terminal it needs `--from-chat "<the user's words, as typed>"`: when the user
answered in the chat, record it yourself with that quote (the CLI checks it is
in one of their prompts of this session, from the last 24h) instead of handing
them a command to run. In an unattended run the flag is refused; leave the
question for `cepa-until decide`. Either way, **only the user clears it** — they are the only one who knows whether they
actually ran the route. Ask, one item at a time, naming the route verbatim
("did you open /admin/devolucoes and confirm the refusal?"). Never infer it from
a green test, a card status, or the passage of time: a list that closes itself
is decoration, and the debt goes back to being invisible — which is the exact
failure this field exists to prevent.

Without `--sync`, report the divergences and offer it.

### 5. Answer

Name **one** recommended next step, and say why it and not the other.

Default precedence, to be overridden with a stated reason:

1. **An item the board says bounced back** (a `reconcile` warning citing R3:
   `done` here, reopened there) — work already paid for that is sliding
   backwards outranks work not yet started. Recommend the user reopen it
   through `/common:queue`; the reconcile never does it for them.
2. **Human debt that blocks the queue** — a route that must pass before the next
   card is meaningful (e.g. the next card builds on the one awaiting validation).
   A maestro wave waiting to land counts here: finished work that isn't in the
   integration branch is invisible to everything built after it.
3. **The candidate card.**
4. **Non-blocking human debt** — real, but it can ride along; list it, don't lead
   with it.

If everything is `done` and no human debt is open, say the plan is finished and
close with the sentence "rode /common:whatnext" (to the owner, in pt-BR). Do
not manufacture a next step from an empty plan.

## Report

Plain language first, protocol second — apply `conversational-response`'s
"translate jargon at the human boundary". Short; this command is read in the
middle of a session, when attention is already spent.

The rendered report is in Brazilian Portuguese (pt-BR), with the section labels
"Próximo passo", "porque", "Fechado agora", "Pendente com você", "Fila depois dele" and
"Bloqueado"; the template below is shown in English:

```
Next step: WEGO-1240 — "Add the human validation route"
  because: depends on the hook stabilized in 1958, which closed yesterday
  block: C · third · 1/5          (only when the candidate has a block)

Closed just now (only when `cepa-until pending` printed a `closed:` line):
  closed: queue WEGO · run 2026-11-30-2210: landed

Pending with you (2):
  • WEGO-1958 — open /admin/devolucoes and confirm that a comment without a
    reason is refused. Fails if it saves.
  • WEGO-1235 — nothing to validate by hand (internal substrate)

Queue after it: WEGO-1237 (bigger, last)
Blocked: none
⚠ 2 cards in To Do outside the queue: WEGO-1962, WEGO-1963 — no position and
  no why. /common:queue WEGO --from-jira is what places them (via triage).
```

Without a tracker the shape is the same, minus the divergence block, plus one
honest line about what wasn't checked:

```
Next step: P12 — "queue producer without a tracker"
  because: without it, a repo like this one only gets a queue if someone asks by hand

Pending with you (1):
  • P9 — run bin/install.sh --clean and restart; nothing is live until then

Queue after it: P14 (depends on usage, not on code)
Blocked: none
ℹ No tracker in this repo — the statuses above are the queue's, self-reported.
  Nobody checked them.
```

Rules for the report:

- **The block line is a display, not a filter.** Under "Próximo passo" the
  report adds `bloco: C · <nome> · 1/5` (id, name, done/total from
  `block_progress`) and omits the line when the candidate has no block.
- **Exactly one recommendation**, with its `why` from the plan — never a menu of
  equally-weighted options. A list of possibilities is the very state the user is
  stuck in when they run this.
- **Human debt is listed even when empty** — "nothing to validate by hand" is an
  answer; silence is the ambiguity that started all this.
- **Divergences are stated, never absorbed.** If the plan and the board disagree,
  the report says so before it says what to do.
- **Say which kind of answer this is.** Reconciled against a tracker, or read
  from a plan nobody verified — under `--offline` or with no tracker wired, that
  line is not optional.

## Constraints

- **Read-only unless `--sync`.** No tracker write ever — this command reports,
  it doesn't transition. `atlassian-expert`, when used at all, is read-only.
- **A tracker is optional; a plan is not.** With no `board-flow.yaml` the command
  still works from the plan file — it just says the statuses are self-reported.
- **Never invents an order.** Absent a plan, or for items outside it, the honest
  answer is "these have no position yet" plus the way to give them one.
- **Doesn't execute anything.** It names the next step; `/board-flow:execute`,
  `/fix` and `/drain` do the work where a tracker exists.
- **Refuses a parallel-waves plan** — that's `/maestro:run`'s document.
