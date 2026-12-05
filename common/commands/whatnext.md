---
description: Answers "I opened the session and don't know what to do" with a numbered menu of next steps, printed by `cepa queue propose` (Epic cycle without a queue, ready spec, recorded goal, dropped items, loose cards, BACKLOG; or the ready queue item). Shows the menu as printed and executes nothing. The owner answers inside the session: `<n>r` runs option n, `<n>d` or `<n>` shows its detail, `0` is "something else".
argument-hint: (none)
interaction: routine
---

# /common:whatnext

## Purpose

The owner opens an interactive session in a repository, has no idea what to do
and `/common:whereami` or `/common:next` has nothing to say (finished queues, no
queue at all, a queue where everything left waits for the owner). This command
is the one deterministic way to ask for the answer: a menu of up to 10 numbered
options, in the order of the sources, built by code, not by your eye.

Design: `docs/spec/proximo-passo-sem-fila.md`. Owner, 2026-11-24: "quanto mais
determinístico, melhor".

## Workflow

### 1. Show the menu

Run `cepa queue propose` and show its menu to the owner exactly as printed.
Never reorder the menu, never renumber it, never hide an option, never add a
recommendation of your own: the order, the numbers, the "(recomendado)" mark and
the reason line of each option come from the program, and rewriting them is the
drift this command exists to prevent.

Showing the menu writes no queue, records no intent and executes nothing. It
answers always, including when a queue has a ready item: the command only
indicates the next step.

### 2. The owner answers, inside the session

- `<n>r` (Run) runs the command that `cepa queue propose --detail <n>` prints,
  and no other, in this same session. If the command is a `cepa run` run, start
  it in the background: it takes hours and the session must not be held.
- `<n>d` (Detail) shows the detail of option n, which is what
  `cepa queue propose --detail <n>` prints: the source file, the full reason, the
  exact command `<n>r` would run and what that command changes.
- `<n>` alone also shows the detail and does not run anything, so a number typed
  by mistake never starts a run of hours.
- `0` asks the owner the question "O que você quer ver funcionando aqui?" with
  up to 3 suggestions drawn from reading the code, and the owner's answer opens
  `/common:spec`.
- `d` without a number shows `cepa queue propose --detail`, the list of what
  waits for the owner and did not become an option.

An answer that is none of these is not an order: ask again, do not guess an
option.

## Constraints

- Nothing is executed before an `<n>r` from the owner: not the menu, not the
  detail, not a suggestion of yours.
- Never writes the queue, the session intent or any file; the queue born from a
  run is written by the command that `<n>r` runs.
- Never edits the output of `cepa queue propose`, and never picks an option for
  the owner.
- Short: this command is read mid-session, when attention is already spent.
