---
description: End-of-session one-shot — chain the whole shutdown ritual behind a single confirmation. /common:wrap-up commits the session worktree, writes the handoff, then lands the branch (merge into its integration branch + push + prune) — or, with --discard, throws a dead-end worktree away. Replaces typing "commit it / merge it / push / handoff" by hand. Reuses worktree-merge's guards (green-gate, single-owner, conflict-stop) so nothing unsafe slips through.
argument-hint: [--discard] [commit message]   (no args = land the current session worktree)
interaction: routine
---

# /common:wrap-up

## Purpose

The shutdown ritual in one word. A session in a `cepa` worktree normally ends
with the same five steps typed by hand — *commit it, merge it, push, handoff,
exit*. This chains them behind a **single confirmation**, reusing the existing
commands' logic so every safety check still fires:

- **green-gate** — won't land a `STALE`/`FAILURE`/`EMPTY` branch (unless `.claude/no-build`).
- **single-owner guard** — won't merge a branch a *live* session is sitting on.
- **conflict-stop** — a merge conflict halts the chain for you to resolve by hand.

It does **not** silently barrel through danger. The single confirmation is an
*approval* of the plan; the guards are *safety stops* that can still halt mid-chain.

Two terminal paths, auto-detected:

- **Land** (default) — sweep closed queues → commit → handoff → merge into integration → push integration → prune.
- **Discard** (`--discard`, or when there's nothing to land) — commit-or-skip →
  optional handoff → drop the worktree + branch, after showing what's lost.

Both paths also queue the proposals the session left over (L2b): work to implement
that came up and was not built goes into a Cepa queue, never into Jira cards.

## Variables

- `$ARGUMENTS`:
  - `--discard` (optional first token) — force the discard path instead of land.
  - the remainder (optional) — a commit message. If omitted, generate one from
    the diff (a tight, conventional subject line).

## The cross-worktree fact that shapes every step

`wrap-up` runs from **inside** the session worktree (`session/<slice>`). Two
git constraints follow, and the whole command is built around them:

1. **You can't merge a branch into itself.** The merge must run in the worktree
   that has the *integration* branch checked out — reached with `git -C <base-worktree>`.
2. **You must NOT remove the worktree you're standing in.** `git worktree remove`
   would delete the directory this very session is running in. The session still
   has one more turn left (this command's final report), and when that turn ends
   its **Stop hook fires from the now-deleted cwd** — Claude Code can't even
   `posix_spawn '/bin/sh'` to launch the hook, so you get a
   `Stop hook error: … ENOENT … /bin/sh`. So the prune is **deferred**: wrap-up
   drops a marker and the `session-registry` SessionEnd hook reaps the worktree
   *after* your last turn (see L7). No live cwd is ever deleted.

## Steps

### 0. Read the situation (no writes yet)

- `root` = main worktree root: parent of `git rev-parse --git-common-dir` with
  trailing `/.git` removed (in a linked worktree). This is where the registry
  and handoff files live.
- Current branch: `git rev-parse --abbrev-ref HEAD`.
- **If the current branch is not `session/*`** → there's no worktree lifecycle to
  run. Degrade gracefully: this becomes a plain *commit + handoff (+ push if a
  remote exists)*. Skip the merge/prune steps (but still record the next step,
  the second bullet of L7), tell the user that's what you're
  doing, and otherwise follow the same confirm-once shape. The closed-queue sweep
  (L1b) still runs there; its moves go into the commit when `<root>` is this
  worktree, otherwise into a commit in `<root>`. The leftover-proposals queue (L2b) runs there
  too. The clean-clone rule
  of L4 still applies, to the current worktree: it IS the clone `cepa-until`
  would run in.
- Find this worktree's registry entry and its **integration branch**: read
  `<root>/.claude/sessions/*.json` for the entry whose `cwd`/`worktree_path`
  matches the current worktree, and take `base_branch` (+ `base_commit`). If no
  entry records it, fall back to `default_base` (origin/HEAD → main → master) and
  **say so** — don't silently assume `main`. **Note that entry's filename stem —
  it is this session's `<session_id>`, needed for the deferred-prune marker (L7
  / discard step 3).**
- Compute: dirty? (`git status --porcelain`), commits ahead of base
  (`git rev-list --count <base>..HEAD`), and the session slice
  (`session/<slice>` → `<slice>`).
- From `git status --porcelain`, split the working-tree changes into **what
  you'll commit** (tracked changes + genuine new work) versus **runtime noise to
  leave alone** (untracked `.claude/` session state, build output, caches). You
  show the first list in the plan and stage exactly it in L2 — see L2 for the
  rule. If anything is ambiguous, mark it for the user to decide at confirmation.
- **Read the base worktree's dirt too** (once `<base-worktree>` is known, see L4):
  `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/safe-exit-gate.py" --check <base-worktree>`.
  Step 1 shows what the wrap-up will commit in the base (tracked changes),
  exclude (runtime files) and ask about (untracked work).
- **Intent cursor (read-only here, never blocks):** run
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-intent" state` and keep its
  `opening:` line ("purpose / step N of M"), shown in the plan of step 1. No
  `opening:` line (no intent, or another session's) → no intent line in the
  plan. The cursor itself moves only in L6b, after the push; ignore a failure.
  Skip it on the `--discard` path.
- **Closed-queue sweep, read-only here (never blocks):** run
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" archive --dry-run --repo .`
  and keep the queue names it would archive (its `(dry-run) arquivaria · <name>`
  lines), shown in the plan of step 1. `nada a arquivar` → "nothing to archive".
  Nothing is moved here; the move is L1b. A failure is ignored (the plan says
  "sweep not available"). Skip it on the `--discard` path.
- **Leftover proposals, read-only here (never blocks):** list the work to implement
  that came up in the session, was not implemented and that the owner did not refuse
  (not invented by the agent for the occasion). None → "none". Pick ONE destination
  queue: the open single-track queue of this repo the proposals belong to
  (`<root>/.claude/queues/<name>/queue.yaml`, not `_archive`, with an item that is not
  `done`/`dropped`); otherwise a new queue under a free name
  (`python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" check-name <name> --repo .`; a name
  that already is a queue answers free, but then it is the existing-queue case; exit 3
  is a waves plan, pick another name). Shown in the plan of step 1. Nothing is written
  here; the write is L2b. Runs on every path, the degraded one and `--discard` included.
- **Decide the path.** Default **land**. Switch to **discard** if `--discard`
  was passed, OR if there are 0 commits ahead of base AND nothing worth
  committing (an empty branch — landing it would be a no-op merge). If you flip
  to discard on your own, say why.

### 1. Show the plan — then confirm ONCE

Print a compact, scannable plan of exactly what will run, so one "yes" covers
the whole chain. Land example:

```
wrap-up plan — landing session/<slice> → <base>
  0. archive closed queues        <a>, <b>   (or: nothing to archive | sweep not available)
  1. commit <N> file(s)           <path-a>, <path-b>, …   msg: "<subject>"
                                  (skipping runtime noise: .claude/sessions/, …)
  1b. leftover proposals → queue <name> (new | existing): <title-a>, <title-b>   (or: none)
  2. handoff                      → .claude/handoffs/<slug>.md
  3. merge --no-ff into <base>    (in base worktree <path>)   [green: OK | no-build]
  4. push <base>                  → origin   (or: local-only, skip)
  5. prune                        remove worktree + delete session/<slice>
  intent: step <N> of <M> → plano cumprido <M>/<M> after the push
          (a step left out? say which, and the cursor stops there)
Proceed? (this merges, pushes, and deletes the branch)
```

The `intent:` line is the one question the cursor gets: the agent only moves
the cursor when it remembers `cepa-intent --step N`, so a session that landed
its work used to end with the panel saying "step 2 of 4 in progress"
(fb-20261109-1). The same "yes" that covers the merge covers marking the plan
fulfilled. If the user names a step that was left out, note its number for L6b.

Discard example:

```
wrap-up plan — DISCARDING session/<slice>
  will permanently delete: <N> unmerged commit(s) + these untracked files: …
  (handoff: <write / skip>)
  leftover proposals → queue <name>: <title-a>, <title-b>   (or: none)
Proceed? This throws the work away.
```

The leftover-proposals line is not a question. The same yes covers it, and the owner can
strike items from that line.

**Wait for an explicit yes.** Anything short of a clear yes → stop, change
nothing. If the user wants a different message or path, take the correction and
re-show the plan.

---

## Land path (on confirmation)

### L1b. Sweep the closed queues

- Run `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" archive --no-commit --repo .`.
  The sweep moves every closed queue that has been still for 7 days to
  `.claude/queues/_archive/`, with its spec; `--no-commit` leaves the commit to
  the wrap-up. Keep the names from its `arquivada · <name>` lines (and any line
  about the spec moved or decisions without a verdict) for the L8 report.
  `nada a arquivar` → nothing moved, nothing more to do.
- The sweep always acts on the main clone (`<root>`), whatever `--repo` says, and
  stages what it moves in `<root>`'s index. Besides the queue and its spec it may
  also rewrite the `source:` of queues archived earlier that cite the moved spec
  (it prints `source reescrito também em: <names>`), so do not list the paths by
  hand: take them from the index. **Before** the sweep, record the staged set of
  `<root>`: `git -C <root> diff --cached --name-only --no-renames`. **After** it,
  take the same list again. `<paths>` is what the sweep added: the second list
  minus the first. `--no-renames` matters: without it git shows a move as one
  rename and lists only the new path, and `git commit -- <paths>` needs both the
  old (deleted) and the new path. Anything already staged in `<root>` before the
  sweep is not the sweep's and stays out of `<paths>`.
- Where the moves go depends on one comparison: `<root>` against
  `git rev-parse --show-toplevel` (this worktree). A non-`session/*` branch can
  also be checked out in a linked worktree that is not `<root>`, so the branch
  name does not decide it.
  - **`<root>` equals this worktree's top level:** the moves are staged here and go
    into the L2 commit. Do not unstage them; they are not runtime noise.
  - **Anything else** (a session worktree, or any other linked worktree): the moves
    are staged in `<root>`, another worktree, so the session commit cannot carry
    them. Commit them there right away, in one commit of their own limited to
    `<paths>`:
    `git -C <root> commit -m "wrap-up: archived closed queues: <a>, <b>" -- <paths>`
    That leaves `<root>` clean for the `safe-exit-gate.py --check` of L4, and
    leaves whatever else was staged there staged.
  - That commit lands on whatever branch `<root>` has checked out, which may not
    be `<base>`. Commit there anyway: the queue lives in the main clone and every
    queue write already lands on the branch `<root>` has; it is what
    `cepa queue archive` by hand does. The wrap-up does not push it. Name the
    branch in the L8 line when it is not `<base>`.
- A sweep that fails (non-zero exit, exception) or a commit git refuses is one
  line in the L8 report and never stops the wrap-up; the moves stay staged for
  the next `cepa queue archive`.
- Not run on the `--discard` path.

### L2. Commit

- **Stage deliberately — never blind `git add -A`.** A blanket add sweeps in
  session/runtime state that lives nowhere in git on purpose: `.claude/session-log.md`,
  `.claude/sessions/`, `.claude/handoffs/`, `.claude/last-build.json`, and the
  like. In a repo that gitignores `.claude/` this is moot; in one that doesn't
  (the plugin repo itself, for instance) `-A` would commit that noise onto the
  branch you're about to land.
- Do it in two moves, in the session worktree:
  1. `git add -u` — stages modifications/deletions to **already-tracked** files
     only. This can never pull in untracked runtime state.
  2. For untracked files (the `??` lines of `git status --porcelain`), add only
     **genuine new work** explicitly by path (a new source file, a new doc).
     **Skip** generated/runtime files — anything under `.claude/` that isn't a
     deliberately-tracked marker (e.g. `.claude/no-build`), build output, caches.
     If an untracked file's nature is ambiguous (work vs noise), **surface it and
     ask** rather than guess — don't silently commit OR silently drop it.
- The paths L1b staged in this worktree (only when `<root>` equals `git rev-parse --show-toplevel`) are
  part of this commit; `git add -u` keeps them staged.
- The plan (step 1) already listed the exact paths to be committed, so the single
  confirmation covers this staging — what gets committed should match that list.
- If the tree was already clean (nothing to commit), say so and continue — the
  branch may already carry committed work to land.

### L2b. Queue the leftover proposals

- No proposals: nothing to do here. All proposals go into ONE queue.
  It is the one the plan named, minus what the owner struck.
- **Existing queue:**
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" add <name> <id> --title '<title>' --why '<why>' --repo .`
  per proposal. An apostrophe in the text is reworded, replaced by ’ or written as `'\''`.
  `add` commits only the queue by itself. The item enters at the end, "ainda não priorizado".
- **No queue:** write the items as a JSON list in a file outside the repo (`mktemp`),
  each `{id, title, why, human_pending: null}`; every item carries `human_pending: null`
  (the key is mandatory, `null` is the value). Then
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" write <name> --items <file> --source "wrap-up" --repo .`
  with the file outside the repo.
  `write` never commits, and a new queue is not even staged: it prints no commit command
  (it prints one only when it restores an archived queue). Commit it:
  `git -C <root> add -f -- .claude/queues/<name>/queue.yaml && git -C <root> commit -m "wrap-up: queue <name>" -- .claude/queues/<name>/queue.yaml`.
  `-f` because host repos ignore `.claude/`. The path-limited commit takes nothing else.
- The queue lives in the main clone: `add` and `write` act on `<root>` whatever `--repo`
  says, so from a session worktree (or any linked one) the files and the commit are in
  `<root>`, on whatever branch `<root>` has checked out. It goes out with the L6 push when
  that branch is `<base>`; otherwise this wrap-up does not push it. This worktree stays
  untouched and `<root>` stays clean for the check of L4. Name that branch in the L8 line
  when it is not `<base>`.
- Ids: read the ids already in the queue; take a short descriptive slug or the next free
  id, never `<name>-1` blindly. A proposal that already is a card uses its key as the id.
- Never create, or offer to create, Jira cards for leftovers, even with `board-flow.yaml`
  present (fb-20261208-5). A card exists only when the owner asked for it in this session,
  through `/board-flow:capture`.
- A title that opens with a decision word (decidir, escolher, definir se, decide,
  choose...) is refused by `add` and `write` without the owner's answer or the closed
  question. Reword it as the work when it is work; otherwise `--answer` and `--question`
  (`add`), or `owner_answers` in the items file, or the closed question
  (`--human-pending`, `--question`, `--if-yes`, `--if-no`).
- 10 or more open items in the new queue: `write` refuses without `--blocks <file>`; pass
  `--no-blocks` (the owner did not ask for a division).
- On `add` exit 4 (the id is already queued), compare with the queued item: same work
  -> skip; different work -> retry with a free id. `write` exit 4 means something else;
  a new queue never hits it.
- Session text goes into the items file or into one single-quoted argument, never inside
  `$(...)`, backticks or a double-quoted string.
- A failure is one line in the L8 report and never stops the wrap-up; the proposals then
  go into the handoff NOTE (L3) so nothing is lost.
- Runs on the degraded path (branch not `session/*`) and on the `--discard` path.

### L3. Handoff

- Run the `/common:handoff` workflow: write only the `HANDOFF:NOTE` zone of
  `<root>/.claude/handoffs/<branch-slug>.md`, preserving the `HANDOFF:AUTO` zone
  byte-for-byte. On a landed branch this is archival (the branch is about to be
  deleted, so it won't auto-resume) — write it anyway for the record; keep it
  tight. Don't block landing on it.

### L4. Locate the base worktree + run the guards

- Find the worktree that currently has `<base>` checked out
  (`git worktree list --porcelain`). Call it `<base-worktree>`.
  - If `<base>` is checked out **nowhere** → it's not landable without a
    checkout. Stop and tell the user to open/`git checkout <base>` in the base
    window, then re-run. Don't force a checkout under a window you can't see.
  - **The base worktree must be clean by `cepa-until`'s definition before the
    merge.** First the intersection check: compute the merge's changed-file set
    (`git -C <base-worktree> diff --name-only <base>...session/<slice>`) and the
    base worktree's dirty paths (`git -C <base-worktree> status --porcelain`).
    If the two sets intersect (the merge would touch a file with uncommitted
    edits, a real clobber risk) or an untracked file in the base collides with
    one the merge adds, that file is committed first, never merged over; stop if
    that is not possible. Then run
    `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/safe-exit-gate.py" --check <base-worktree>`:
    - **Tracked modifications** (a `queue.yaml` that hooks or a run wrote, an
      expertise file) go in one commit of their own in the base worktree, before
      the merge: `git -C <base-worktree> add -u -- <paths>` + commit
      `wrap-up: estado do harness (<n> arquivo(s))`. Owner's decision
      fb-20261105-3: "toda sessão termina sem pendência de git".
    - **Runtime files** (untracked hook state such as `.claude/sessions/`) go to
      `.git/info/exclude` with
      `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/safe-exit-gate.py" --exclude <base-worktree>`.
    - **Genuine untracked work** is surfaced and asked about at the single
      confirmation in step 1 (step 0 already reads the base).

    The old rule "don't block on unrelated dirt" is gone: unrelated dirt did not
    block the merge but did block the next `cepa-until` on the same clone
    (fb-20261105-3, 2026-11-05).
- **single-owner guard:**
  `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/worktree-guard.py" session/<slice> --cwd <base-worktree> --exclude-cwd <session-worktree>`
  — `--cwd` MUST be the base worktree (or `dest` resolves to the session branch
  itself), and `--exclude-cwd` MUST be the session worktree you're calling from
  (or the guard counts THIS session as a live owner of the source branch and
  self-blocks every time). First line `BLOCK:` → stop, relay the detail (some
  *other* live session holds the source or destination); proceed only on an
  explicit override.
- **green-gate:** read `<session-worktree>/.claude/last-build.json`. Unless
  `<session-worktree>/.claude/no-build` exists, refuse on anything other than
  `SUCCESS` (`STALE`/`FAILURE`/`EMPTY` — EMPTY is a filtered run that executed zero tests) —
  same rule as `/common:worktree-merge`. (Absent + no marker → ask the user to
  confirm they verified the branch.)

### L5. Merge

- `git -C <base-worktree> merge --no-ff session/<slice>`.
- **Conflict** → STOP the chain. Report the conflicted files
  (`git -C <base-worktree> diff --name-only --diff-filter=U`) and tell the user
  to resolve + `git add` + `git commit` in the base window, then finish with
  `/common:worktree-merge <slice>` for the prune. Do **not** auto-resolve, and do
  **not** prune. (Handoff already written, so nothing is lost.)
- Clean merge → continue.

### L6. Push the integration branch (only if it has a remote)

- If `<base>` has an upstream / origin exists
  (`git -C <base-worktree> rev-parse --abbrev-ref --symbolic-full-name @{u}`
  succeeds, or `git -C <base-worktree> remote` is non-empty): `git -C <base-worktree> push`.
- Otherwise (local-only repo) skip silently and note "local-only, not pushed".
- **Surface the push size BEFORE the confirmation, not after.** Count
  `git -C <base-worktree> rev-list --count @{u}..<base>` and show it in the plan
  (step 1). If the branch is ahead of its upstream by **substantially more than
  this session's own commits** (other accumulated local work that would ride
  along), call that out explicitly — "push will publish N commits, M of them
  from earlier work" — so the user isn't surprised to publish history they
  forgot was unpushed. A plain `git push` can't push only this merge.
- Push the **integration branch only** — never the session branch; it's about to
  be deleted.

### L6b. Mark the intent fulfilled (only after L5 and L6 succeeded)

- Run it in THIS worktree (the intent lives here, and the prune is deferred):
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-intent" close --landed`. With this
  session's intent it moves the cursor to plan fulfilled (M+1) and emits
  `intent.finished_at_last_step` with `via=wrap-up` and the step the cursor was
  on; with no intent, or another session's, it writes nothing. It always exits
  0 and prints one line: carry that line into the L8 report, and ignore a
  failure (telemetry never blocks the wrap-up).
- **A step the user said was left out** (step 1): run
  `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-intent" --step <N>` instead, so the
  panel shows that step still in progress. Do not run `close --landed` then.
- Merge conflict in L5 stopped the chain → this step does not run: the work did
  not land, and the cursor stays where it is.

### L7. Defer the prune to SessionEnd (do NOT remove your own cwd)

Removing the current session worktree from here would delete the directory this
session is running in, and the next Stop hook would fail to launch (see "The
cross-worktree fact" above). So **don't** run `worktree remove` now. Instead drop
a one-shot marker the SessionEnd hook consumes after your final turn:

- Write `<root>/.claude/sessions/<session_id>.prune-on-exit` (the `<session_id>`
  noted in step 0), containing:
  ```json
  {
    "base_worktree": "<base-worktree-path>",
    "base_branch": "<base>",
    "branch": "session/<slice>",
    "session_worktree": "<this-worktree-path>",
    "discard": false
  }
  ```
  (`<this-worktree-path>` = `git rev-parse --show-toplevel`.)
- On `exit`, `session-registry`'s SessionEnd handler verifies the branch is
  merged into `<base>`, then runs `git -C <base-worktree> worktree remove` +
  `git branch -d session/<slice>` — after your last turn, so no hook fires from a
  dead cwd. (Backstop: if the session crashes before SessionEnd, `auto_clean` on
  the next session start reaps the now-merged, clean, not-alive worktree anyway,
  and the same SessionStart hook deletes a marker whose worktree or branch no longer exists.)

- **Record the next step, if the handoff has one.** After the marker, run:
  ```
  python3 "${CLAUDE_PLUGIN_ROOT}/hooks/session-next.py" \
      --handoff <root>/.claude/handoffs/<branch-slug>.md --session-id <session_id>
  ```
  It reads the NOTE zone of the handoff written in L3 and, if it finds the line
  `**Próximo:** repo=<caminho> mode=<mode> comando=<comando>`, writes
  `<root>/.claude/sessions/<session_id>.next.json` with those three fields, the
  brief equal to the `## Próximo passo` paragraph and, when the handoff carries
  `**Intenção:**`, `**Meta:**` and `**Plano:**`, the next session's intent. That file is what the launcher
  `cepa` reads when you type `exit`, to open the next session in the right repo
  and mode without you typing anything (CS-3); the `comando` opens the next
  session's initial prompt as its first line, followed by a blank line and the
  brief, so the session runs it. Without the line it writes nothing, and
  that is not an error: a handoff without `Próximo:` is still valid. The first line
  of the output goes, as is, into the L8 report. Never write the
  `.next.json` by hand: the script refuses a nonexistent repo, an unknown mode and
  an empty brief, which the launcher would refuse later by dropping the next step.

### L8. Report

One block: landed `session/<slice>` → `<base>`; pushed (or local-only); handoff
at `<path>`; **the worktree + branch will be removed automatically when you
`exit`** (or run `/common:worktree-discard <slice>` from the base window to drop
it now); and the **Próximo passo** line — the first line `session-next.py`
printed in L7, verbatim (`gravado` — recorded, or `não gravado` — not recorded, and why); and, when L1b moved
something, `archived: <a>, <b>` (plus the spec moved along or the decisions-without-a-verdict
line the sweep printed; when the commit in `<root>` landed on a branch other than `<base>`,
name it: `archived: <a>, <b> (committed on <branch> in <root>, not pushed by this wrap-up)`), or one line saying the sweep failed — nothing when nothing was archived.
Also, when L2b queued something, `queue: <name> (new | existing): <id> <title>, ...`
(branch named as in L2b when it is not `<base>`), nothing when there were no proposals;
one line saying L2b failed.
This is information, not a question: the shape below does not change. Close with: **"Safe to `exit`."** ONLY with the base worktree clean by
`cepa-until`'s definition (`safe-exit-gate.py --check <base-worktree>` exits 0;
the `until/` run records and `queue.yaml.bak` do not count, `cepa-until` ignores
them). `safe-exit-gate.py` (Stop hook) blocks the phrase otherwise and names the
files. (A slash command can't close the
session for you — that last keystroke is yours, but everything is already landed,
so it's a no-op safety-wise.)

This report is the session's last. Its `plain-report` shape is fixed:
`**For you:** nothing`, and the final list is exactly "Nothing pending. Próxima
sessão começa por <the Próximo passo line, or 'o que o handoff diz'>" (pt-BR:
"Nothing pending. The next session starts with <...>", where 'o que o handoff
diz' means "what the handoff says"). It offers
NOTHING: no `/common:metrics`, no new front, no closed question. Anything parked
during the session (the default-yes "assunto lateral") goes where it belongs during
L2b/L3, never into a question after the landing: work to implement goes to the queue
(L2b); a loose note goes INTO the handoff NOTE or the BACKLOG; a complaint about Cepa
goes to `cepa-feedback add`. `report-style-lint.py` enforces it: after "Safe to `exit`" a closed
question in the final list (or a `For you:` that announces something) is blocked
(category `pergunta-pos-wrap-up`), and so is the same in any report that follows, until the owner makes a NEW request (a prompt that is not a mere "sim"/"ok" reopens the session).

---

## Discard path (on confirmation)

Mirror `/common:worktree-discard`:

1. Show what would be lost — unmerged commits (`git log --oneline <base>..HEAD`)
   and uncommitted changes, calling out genuinely-new untracked files (`??`)
   explicitly (seeded `.env`-style files copied at creation are safe to lose).
   This was already in the plan; the confirmation covers it.
1b. **Queue the leftover proposals** exactly as L2b (same plan line, same yes): the
   proposals outlive the branch, so they are queued before the worktree is thrown away.
   A failure is one line in the report and forces writing the handoff (step 2) with
   the proposals in it, so nothing is lost.
2. Optional handoff (default skip for a dead end; write it if the user asked or
   if there's a lesson worth keeping). 
3. **Defer the removal the same way the land path does** — never delete your own
   cwd (see "The cross-worktree fact"). Write
   `<root>/.claude/sessions/<session_id>.prune-on-exit` with `"discard": true`:
   ```json
   {
     "base_worktree": "<base-worktree-path>",
     "branch": "session/<slice>",
     "session_worktree": "<this-worktree-path>",
     "discard": true
   }
   ```
   On `exit`, the SessionEnd hook force-removes the worktree and `-D`s the branch
   (no merge check — the user chose to throw it away). Locating `<base-worktree>`
   needs the same `git worktree list` lookup the land path uses in L4.
4. Report what *will* be removed on `exit`. Close with **"Safe to `exit`."**
   This report is the session's last, same as L8: `**For you:** nothing`, final list
   "Nothing pending. Próxima sessão começa por <o que o handoff diz>", and it
   offers nothing (no `/common:metrics`, no closed question). It carries
   the `queue: <name> (new | existing): <id> <title>, ...` line of L8 when L2b queued something. The
   `report-style-lint.py` blocks a closed question after "Safe to `exit`"
   (category `pergunta-pos-wrap-up`).

## Constraints

- **One approval, real stops.** Confirm the plan once; then the only things that
  halt the chain are the safety guards (green/owner/conflict) — surface them, never
  paper over them.
- **Never auto-resolve a merge conflict.** Resolution is the user's call.
- **Push the integration branch only**, and only when a remote exists.
- This command writes via git + the handoff file. It never edits source to make a
  merge land.

## See also

- `/common:worktree-merge` — the land half on its own (run from the base window).
- `/common:worktree-discard` — the drop half on its own.
- `/common:handoff` — the narrative-only handoff.
