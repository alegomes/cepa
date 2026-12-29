# cepa and its terminal subcommands

Reference for the terminal side of the harness: the `cepa` launcher and the
`cepa-*` scripts in `common/bin/`. Slash commands (`/common:queue`,
`/board-flow:prove`...) are in [commands.md](commands.md); this page covers only
what you type in a shell.

Every script answers `--help`. `cepa <subcommand> --help` and
`cepa-<subcommand> --help` are the same thing: the launcher just runs
`common/bin/cepa-<subcommand>` with the rest of the arguments. The scripts are
self-contained Python 3 files; the design notes at the top of each one remain
the source of truth, and this page is the condensed map.

## The launcher: `cepa`

`cepa` replaces `claude` and does one extra thing: if another live session
already occupies this working tree, it isolates the new one in its own git
worktree (`session/<name>`) so the two cannot collide. Without a conflict it
starts a normal session in place.

| Form | What it does |
|---|---|
| `cepa` | Opens a session; isolates into a worktree only if needed. |
| `cepa <subcommand> [args]` | Runs `common/bin/cepa-<subcommand>`. A lone word within two typos of a subcommand (`cepa untl`) is refused with the nearest name instead of becoming the first prompt. |
| `cepa help`, `cepa --help`, `cepa -h` | Lists the subcommands (one line each, read from the script's header) and the launcher flags. |
| `cepa -s <name>` / `--slice <name>` | Forces or resumes the worktree `session/<name>`. Without a name, offers a menu of recent worktrees to resume. |
| `cepa -m <mode>` / `--mode <mode>` | The session's work mode. `--mode help` lists the purpose of each mode and exits. See [modos-de-trabalho.md](modos-de-trabalho.md). |
| `cepa --budget <scope>` | The closed budget the `refactor` mode requires. |
| `cepa --purpose "..." --by-when "..." --plan "a" "b"` | Records the session intent at launch (same fields as `cepa-intent write`). |
| `cepa --prompt <name\|path>` | Appends a custom system prompt. `--prompt-replace` (older name `--prompt-substitui` still works) replaces the whole default prompt; see [system-prompt-customizado.md](system-prompt-customizado.md). |
| anything else | Goes straight to `claude` (`cepa --resume`, `cepa WEGO-123`). |

On launch the launcher runs `cepa-doctor --fix --brief --if-stale 12` as a
silent preflight: nothing is printed unless something needs you.

## The subcommands, by what you are doing

| You want to... | Command |
|---|---|
| Check the harness installation | `cepa doctor` |
| Know what mode you are in and what closes it | `cepa modes`, `cepa modes exit` |
| Record or advance the session's intent | `cepa intent` |
| Write, inspect or reconcile the single-track queue | `cepa queue <subcommand>` |
| Run the queue unattended for a time window | `cepa run <queue> --for 12h` |
| Read what an unattended run left for you | `cepa run decide <queue>/<run>`, `cepa run pending` |
| Summarise an unattended run for a review | `cepa run digest <run>.jsonl` |
| Prove the Jira Review column for a time window | `cepa prove --for 3h` |
| Complain about the harness without leaving the task | `cepa feedback add "..."` |
| See the harness's own numbers | `cepa metrics`, `cepa metrics scorecard` |
| See where a session's time or tokens went | `cepa clock`, `cepa tokens` |
| Run code broken on purpose without it being able to kill other processes | `cepa isolate <command>` |
| Break the changed Python lines of a queue item and see which tests notice | `cepa mutate <item>` |
| Ask the autonomy file whether an action asks or does | `cepa autonomy classify ...` |
| Measure test coverage of a conversational command | `cepa promptcov <cmd.md> <test.py>` |

`cepa intencao` and `cepa modos` (the old names of `intent` and `modes`) are
refused with exit 2 and a line that names the new command.

## Conventions shared by every script

- **Human output in pt-BR, `--json` for code.** Reports, questions and menus
  are printed in Portuguese; every script that a hook or command consumes has a
  `--json` flag with stable keys (some keys keep pt-BR names, such as
  `relogio_s` or `entrada`, because the telemetry ledger already uses them).
- **English flags with pt-BR aliases.** `--all`/`--todas`, `--yes`/`--sim`,
  `--no-color`/`--sem-cor`, `--purpose`/`--proposito`. Both spellings are
  accepted; the English one is the documented one.
- **`--repo DIR`** on anything that reads a repository (default: the current
  directory). **`--dry-run`** on anything that writes or launches.
- **Exit codes mean something.** `0` ok; `1` a soft verdict (warnings,
  uncovered, insufficient history); `2` invalid usage or refused; higher codes
  are documented per script below.
- **Refusals name the reason.** A script never writes half a thing: a rule
  that fails (empty `why`, a `blocked` item without a question, a plan with a
  blocking cycle) refuses before touching the disk, and says which rule.

## Environment variables

Every variable Cepa owns starts with `CEPA_` and has an English name, for
example `CEPA_MODE=off`, `CEPA_CHAIN=off`, `CEPA_PERMISSIONS=classifier`,
`CEPA_PROMPT_MODE=replace`, `CEPA_COLOR=always`, `CEPA_RUN_*` (what `cepa run`
reads) and `CEPA_WT_*` (the worktree launcher). Compatibility: the old names
are still read, the new one wins when both are set, and the old values
`classificador` and `substitui` are still accepted. The old -> new table lives
in `common/hooks/_cepaenv.py`.

| Old name (still read) | New name |
|---|---|
| `CEPA_MODO`, `CEPA_MODO_DEFAULT` | `CEPA_MODE`, `CEPA_MODE_DEFAULT` |
| `CEPA_ENCADEAR` | `CEPA_CHAIN` |
| `CEPA_PERMISSOES` (old value `classificador`) | `CEPA_PERMISSIONS` (`classifier`) |
| `CEPA_PROMPT_MODO` (old value `substitui`) | `CEPA_PROMPT_MODE` (`replace`) |
| `CEPA_COR` | `CEPA_COLOR` |
| `CEPA_UNTIL_RUN` | `CEPA_RUN` |
| `CEPA_UNTIL_<X>` (Portuguese `<X>`) | `CEPA_RUN_<X in English>`: `READER_CEILING`, `NETWORK_PROBE`, `PROBE_INTERVAL`, `READER_MODEL`, `RESET_MARGIN`, `LIVE_LINE`, `ANALYSIS_LIMIT`, `READER`, `HEARTBEAT`, `SIGTERM_GRACE`, `ANSWER_WAIT`, `COLOR` |
| `CEPA_HEARTBEAT_ORFA` | `CEPA_HEARTBEAT_ORPHAN` |
| `CLAUDE_AUTONOMOUS_RUN_ID` | `CEPA_AUTONOMOUS_RUN_ID` |
| `CLAUDE_WT_<X>` | `CEPA_WT_<X>` |
| `CCW_<X>` | `CEPA_<X>` |
| `CAPTURE_BUILD_DEBUG`, `LEAD_WORKTREE_DEBUG` (and `_LOG`) | `CEPA_CAPTURE_BUILD_DEBUG`, `CEPA_LEAD_WORKTREE_DEBUG` |
| `HEX_PATHLOCK_DEBUG`, `DOCS_PATHLOCK_DEBUG`, `REVIEW_GATE_ALLOW_DIRECT`, `REVIEW_GATE_NUDGE` | the same with the `CEPA_` prefix |

## Reference, one section per script

### `cepa-autonomy`

Queries the autonomy bands in `common/autonomy.yaml`, the file that decides
"ask or do" instead of the agent of the turn. `/board-flow:decide` uses it to
classify an action before turning it into a question for the owner.

```
cepa-autonomy list [--repo DIR] [--json]
cepa-autonomy classify (--bash CMD | --mcp TOOL | --path P [--op OP] | --slash S | --id ID)
                          [--cond KEY=VALUE ...] [--repo DIR] [--json]
```

Bands: `executa_e_reporta` (do it and report one line), `sempre_pergunta`
(goes into the owner's batch of questions), not listed (ask, and propose the
id). Exit `0` whenever the query ran, `2` on an invalid argument.

### `cepa-clock`

Where a session's wall clock went: active wait (a Bash command blocked without
working, which `no-busy-wait.py` now forbids), build, other. Reads the
transcript in `~/.claude/projects/<slug>/` plus one file per subagent, and
merges overlapping intervals so parallel agents do not count the same minute
twice.

```
cepa-clock [--slug SLUG] [--all] [--days N] [--emit] [--json]
```

Absolute minutes are the reliable number; percentages are only comparable
between unattended runs, because an interactive session's clock includes the
time it waited for you. `--emit` also writes to the telemetry ledger.

### `cepa-doctor`

Validates the installation against reality in 30 seconds. Global checks:
`settings.json` parses, plugins enabled and at the installed version, every
cached hook compiles, telemetry writable, open sessions running hooks from a
version the cache no longer has. Project checks: git repo, `board-flow.yaml`
structure, build baseline status and age, stale or orphan `session/*`
worktrees, an agent worktree forgotten inside the repo, handoffs older than
30 days, queue diverging from `BACKLOG.md`, unattended runs waiting for the
owner or with a dead supervisor, the environment manifest's ports and
containers, the `twg` version.

```
cepa-doctor [--fix] [--brief] [--project] [--if-stale H]
```

`--fix` applies the mechanical corrections (reinstall plugins, archive an
expired handoff, prune an orphan worktree) and leaves the decisions to you.
`--brief` prints one line, or nothing when there is nothing to say; with
`--if-stale H` it only runs when the last diagnosis is older than H hours.
That pair is the launcher's preflight. The live check against Jira is not
here (no MCP in a script): `/common:doctor --live` delegates it. Exit `0` all
ok, `1` warnings, `2` failures. See [harness-ops.md](harness-ops.md).

### `cepa-feedback`

The harness's own complaint notebook. The ledger is global
(`~/.claude/cepa-feedback/feedback-YYYY-MM.jsonl`, `CEPA_FEEDBACK_DIR`
overrides) and append-only; repo, branch and session mode are captured for
you; the text is stored verbatim.

```
cepa-feedback add "<text>" [--target X] [--origin comando|skill|hook|manual] [--repo DIR] [--json]
cepa-feedback list [--status aberto|triado|todos] [--repo NAME] [--max N] [--json] [--no-color]
cepa-feedback triage <id> --destination "<where>" [--note ...] [--queue QUEUE --why ...] [--repo DIR]
```

`triage --queue` also appends the item to a single-track queue through
`cepa-queue add`. Exit `0` ok, `2` invalid usage, `3` unknown id, `4` already
triaged. The slash command is `/common:feedback`.

### `cepa-intent`

The single writer of `.claude/session-intent`: purpose, stopping point, a plan
of one to six steps, and the cursor. Readers: `/common:whereami`,
`/common:next`, `/common:recap` and the session hook.

```
cepa-intent write --purpose "..." --by-when "..." --plan "step 1" "step 2" [--reason ...]
cepa-intent step N                    # step N is now in progress; M+1 = plan fulfilled
cepa-intent edit --purpose "..." --reason "..."
cepa-intent edit --plan "a" "b" [--reason ...]
cepa-intent [show] | continue | state | close | remind | reminders
cepa-intent <action> --help           # the help of that action only
```

Rules: the flag forms `--step N`, `--purpose` and `--plan` with no action are
still accepted (the same as `step N` and `edit`); a plan item has no `:`; with
`write` or `edit`, the action comes before `--plan`
(which consumes everything up to the next option); `--purpose` and a rewrite
over an existing intent require `--reason`; `continue` adopts another
session's intent; `state` and `close` only read. The old action names
(`gravar`, `mostrar`, `continuar`, `estado`, `encerrar`) and option names
(`--proposito`, `--para-quando`, `--plano`, `--passo`, `--motivo`) still
work. Exit `0` ok, `2` invalid usage or writer rule refused, `3` no intent
recorded, `4` an intent exists and `--reason` is missing. See
[estrategia-intencao-da-sessao.md](estrategia-intencao-da-sessao.md).

### `cepa-metrics`

Aggregates the telemetry ledgers (`~/.claude/cepa-telemetry/events-YYYY-MM.jsonl`)
into a readable report: sessions per repo, gate blocks by reason, build
trend, proof verdicts, turns before and after a routine.

The mechanical mutation section sums, per repo, the `proof_mutation` events of
`cepa mutate`: killed ÷ total breaks, survived, timeout (not counted as killed,
kept in the total), lines without a break, runs and seconds. `--json` carries the
same sums under `proof_mutations`. An event with a missing or non-numeric count
is left out.

```
cepa-metrics [--days N | --month YYYY-MM] [--repo NAME] [--json]
cepa-metrics scorecard [--json]
```

`scorecard` prints the three scorecard numbers (turns after a routine, red
builds, sessions in the cepa repo) in three windows, each with its
arithmetic. The slash command is `/common:metrics`.

### `cepa-modes`

The table of work modes, from `common/hooks/_modes.py`, the same source the
session hook reads. For each mode: what it is for, what it enters with, what
it produces, what closes it, and the mechanical gate.

```
cepa-modes [<mode>] [--json] [--no-color]
cepa-modes purposes
cepa-modes exit [<mode>]
cepa-modes menu <mode>
```

The flag forms `--purposes`, `--exit` and `--menu <mode>` are still accepted.
`exit` is the exit verdict of this session's mode, read from the disk: `0`
closed, `1` still open, `2` the mode has no mechanical verdict. The slash
command is `/common:modes`; the design is in
[modos-de-trabalho.md](modos-de-trabalho.md).

### `cepa-queue`

The mechanical writer of the single-track queue,
`.claude/queues/<name>/queue.yaml`, the document that keeps the order of the
items and the `why` of each position. `/common:queue` holds the conversation
and hands the list here; `/common:queue-run` and `cepa-run` execute it;
`/common:next` and `/common:queue-status` read it. It only knows
`mode: single-track`; waves belong to `/maestro:program-plan`.

| Family | Subcommands |
|---|---|
| Sources (read only, return JSON) | `from-spec <spec.md>`, `from-epic <epic.md> --cycle N`, `from-triage <handoff.json\|->` |
| Counting (read only, needs no queue) | `split --deliveries F\|- [--request TEXT] [--json]`: counts the independent deliveries of a request (connected components of the `needs` graph, so a chain counts as one). From 4 up (the owner's number, 2026-12-21) `propose` is true and `items` is the list in the shape `write --items` accepts; `ask` is `propose` and not an unattended run (`CEPA_RUN` or `CEPA_AUTONOMOUS_RUN_ID` set). Exit `0` for both answers, `2` for invalid input. The three `plan-build-validate` commands call it as step 0 through the `bin/cepa-queue` shim each plugin ships |
| Writing | `write <name> (--items F \| --from-spec F \| --from-epic F --cycle N \| --from-triage F) [--source ...] [--when YYYY-MM-DD] [--on-missing refuse\|keep\|drop] [--dry-run]`, `add <name> <id> --title ... [--before ID --why ...] [--blocked-by ID,ID]`, `migrate [<name> \| --all] [--dry-run]`, `check-name <name>`, `validate <name \| file> [--repo DIR]`, `resolve-conflict [--repo DIR] [--json]` (in a clone stopped in a `git merge`: joins, validates and stages the conflicted single-track queue files by item id; exit `3` leaves the ones it cannot decide in conflict, naming item and reason; `cepa run land` calls it) |
| Reading | `batch <name> [--max N]`, `ready`, `status [<name>] [--status S]`, `show <name>`, `epics [--brief]`, `promote <name> [--when ...]`, `order <name> --keys K1,K2` |
| One item's cycle | `start <name> <id> [--commit]`, `proof-level <id> [--queue NAME] [--json] [--write]` (prints `none` or `full` alone on stdout, exit `0`; every `full` answer also prints one `reason:` line on stderr: `no-base-commit`, `another-tree` (also no tree recorded), `unknown-commit: <base>`, `unreadable-diff` (git failed, or a name is not UTF-8), `empty-diff`, `unreadable-status` (`git status` failed), `uncommitted-work`, `may-hold-submodule` (it has one, or it cannot be told), or `not-plain-markdown: <path>` (the first such file of the diff, then ` (and N more)`); with `--json`, one object on stdout and nothing on stderr: `level`, `reason` (as above, or `markdown-only` for `none`) and `files` (every path of the diff as git returns it; `[]` when no diff was read or it is empty); `none` only when the caller is in the tree that holds the item (`claimed_by.cwd`), nothing is uncommitted there (the queue's own files aside), the index holds no submodule (a repo with a submodule always gets `full`) and the diff `base_commit..HEAD` is non-empty and made only of plain markdown: `.md` under the top-level `docs/`, at the repo root, or named `README.md`, and never under `agents/`, `skills/`, `commands/` or `.claude/`, named `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` or `GEMINI.md`, or ending in `-topology.md`; exit `2` for an unknown item or an id in several queues that this tree does not hold; `--write` on `none` writes `docs/proof/<id>.yaml` at the root of the item's tree, replacing what is there, with `verdict: proven`, `proof_level: none`, the full ids of `base_commit` and `head_commit` and `files`, output unchanged, and records a `proof_verdict` telemetry event with `level: none`; on `full` it writes nothing and exits `3`; an id that leaves `docs/proof/` (separator, `..`, symlink) exits `2` and a file that cannot be written exits `4`, both with nothing on stdout), `finish <name> <id> --status done\|blocked\|pending --evidence ... [--human-pending ROUTE --route-kind owner-task\|external-block\|open-question --question ... --if-yes ... --if-no ...] [--question ...] [--asked\|--ready\|--blocker\|--if-yes\|--if-no TEXT] [--wait-for ID[,ID]] [--commit]` (`--wait-for` is the agent's door for a dependency on other items of the queue: the item ends `pending` with the IDs in `blocked_by`, no owner question, and runs by itself after they close `done`; when a waited item sits later in the queue, `batch` defers the waiter (`waits-for-later`) and goes on; refused with `done`, `--question` or `--human-pending`, for an unknown, own, `done` or `dropped` ID, or when it closes a cycle), `reword-route <name> <id> --route-kind K --question Q --if-yes Y --if-no N [--replace]` (fills what an old open route lacks, or with `--replace` overwrites a question the owner marked unclear with `?`; never touches `human_pending`, `status` or `evidence`), `answer <name> <id> --answer ... [--keep \| --drop \| --wait-for ID \| --wait-for-title TITLE] [--force] [--author ...] [--no-commit]` (every recorded answer also appends `{date, question, answer, if_yes, if_no, outcome, kept}` to the item's `owner_answers`, oldest first, so the question survives; `show` prints them; the `Resposta do dono em ...` prefix of `evidence` stays), `annotate <name> <id> --note TEXT [--author WHO]` (appends a dated note to a `done` or `dropped` item whose evidence went stale; never touches `evidence`, `status` or `head_commit`, and `show` prints the notes before the evidence) |
| Against the Jira board | `reconcile <name> --board FILE [--apply]`, `landed --board FILE [--into REF]`, `divergence <name> [--board FILE] [--backlog FILE]` |

`ready` is the repo-wide view: the items a run would take now, across
every single-track queue, each in its recorded order; `status` answers
the same for one queue.

What it refuses, by design: an empty `why`, a duplicate id, a `blocked_by`
pointing at a ghost item, a blocking cycle, writing a queue over a waves plan
(`check-name` exit `3`), `finish --status done` with an empty build
(`.claude/last-build.json` that matched zero tests) or without a
`READY-TO-SHIP` validation when the topology has a validation-lead, closing
a `human_pending` from anywhere but `answer` in a terminal, and demoting a
`done` item during `reconcile`. `answer`, `add` and `write` commit the queue
file by themselves unless `--no-commit`. Every subcommand has its own
`--help`. See [execution-plan.md](execution-plan.md).

### `cepa-promptcov`

Coverage of annotated checkpoints in a conversational command. A command's
behaviour blocks are tagged `**[tag:id]**`; a test's checks embed the same
`[tag:id]` in their name; the script flags every id no check references.
With no tag in the command it says there is nothing to measure, never 100%.

```
cepa-promptcov <command.md> <test.py> [--tag TAG] [--json]
```

Exit `0` every checkpoint covered, `1` some uncovered, `2` error. See
[promptcov.md](promptcov.md).

### `cepa-prove`

Proves the Jira Review column for a time window, one card per subprocess:
each round runs `claude -p "/board-flow:prove-drain --max 1 --skip <keys
already handled>"` in a fresh process until the window closes or the column
is empty. The supervisor never talks to Jira; it keeps the clock, the
circuit breaker, the quota pause, the log, the list of keys already handled,
and reads each round's outcome from `docs/proof/<KEY>.yaml`, which it
commits on the current branch (`proof: <KEY> <VERDICT>`).

```
cepa-prove (--for 3h | --until 07:00) [--repo DIR] [--max N] [--max-failures N]
           [--min-reserve 20m] [--slack 30m] [--scope JQL | --no-scope]
           [--with-permissions] [--no-commit] [--dirty-ok] [--dry-run]
```

The cut happens between rounds, never mid-proof. The run's record is
`.claude/prove/<run>.jsonl`. See [proof-gate.md](proof-gate.md).

### `cepa-tokens`

How many tokens a session spent, and on whom. Same source as `cepa-clock`;
each `message.id` counted once, by the `usage` of its last line. Four numbers
per response: `entrada` (uncached input), `cache_w` (written to cache),
`cache_r` (read from cache), `saida` (output). "New context" is `entrada +
cache_w`, the number that grows when a large file enters the conversation;
tool results are also sized in characters so you can see what entered.

```
cepa-tokens [--file FILE.jsonl] [--all] [--days N] [--emit] [--json]
```

### `cepa-isolate`

Runs a command under macOS `sandbox-exec` with a profile that allows everything
except signalling a process outside the sandbox. The command and its
descendants can still end each other (its own children, its own process
groups); a signal to any outside pid, signal 0 included, fails with "Operation
not permitted", so a broken `kill -- -1` cannot reach your other sessions
(fb-20261213-1, fb-20261213-2). `/bin/ps` runs outside the sandbox, because
macOS refuses setuid programs inside it. The exit code is the command's, except
2 (invalid usage), 64 (an option after `--` that `sandbox-exec` rejects, e.g.
`-- -x`), 71 (the command does not exist), 126 (`sandbox-exec` exists but cannot
be run, e.g. not executable) and 127 (`sandbox-exec` missing from PATH). On 126
and 127 the wrapper refuses to run the command and says why on stderr: it never
runs it unprotected, and there is no override (no flag, no environment variable).

```
cepa-isolate [--] <command> [args...]
```

### `cepa-mutate`

Breaks the Python lines that a queue item added or changed (`base_commit` of its
reservation up to `HEAD`), one break at a time, and runs the tests tied to the
file: `tests/test_<name>.py`, `tests/test_<name>_*.py` (a `-` in the file name
reads as `_`) and the test files the item changed. A file with no tied test gets
no break; tests marked `# real-claude check` never run. The operators are a
closed list: `negate-condition`, `swap-comparison`, `swap-boolean-operator`,
`return-none`, `drop-call`, `swap-constant`.
A break is made only when every line of the code it replaces is in the diff, so a
multi-line statement changed in part is broken only inside its changed lines.
Renames are not detected: a moved file counts as new, all its lines included. A changed
Python file outside `tests/` whose checkout differs from the commit in more than line
endings (a git `smudge` filter, for example) gets no break, with a warning on stderr.
A file with no extension is Python when its first line, as checked out, names `python`
after `#!`.

It works in a throwaway worktree at `HEAD`, never in your tree, and every test
run goes through `cepa isolate`. The command's own git calls run no hook (a tied
test that runs git there still does), and inherited git-location variables
(`GIT_DIR` and the like, as inside a git hook) are dropped.
A tied test that writes by absolute path or edits a shared ref can still reach
the repo.
The tied tests must pass before the first break.
Each break ends `killed` (a test failed), `survived` (all passed) or `timeout`
(past the larger of 30 s and 3x the baseline; not counted as killed).
The throwaway tree goes back to `HEAD` before each test run. Each `killed` costs
one more run of the failing test, which must be green again on the unbroken code,
within the break's time limit. The result
goes to `docs/proof/<item>.mutants.yaml` of the session's tree.

Each result written also leaves a `proof_mutation` event in the telemetry ledger,
with the item (`card`), the counts of the result's `summary` (`total`, `killed`,
`survived`, `timeout`, `not_mutated`) and `seconds`, the time of the whole
command. A run that writes no result leaves no event, and a ledger that cannot be
written changes neither the output nor the exit code.

At most 40 breaks run per item; `--max N` (an integer from 1 up) changes that,
and the cap used is the top-level `max` of the result. The breaks are spread over
the lines before any line is repeated: the first break of every line, in the
order of the diff, then the second of every line that has one, and so on. A break
belongs to its first line. The ones that run keep the order of the diff.

Every changed line the command does not break is listed in the top-level
`not_mutated` of that file, one `{file, line, reason}` per line, in the order of
the diff, and counted in `summary.not_mutated`. The human output prints
consecutive lines of one file and reason as a range. The reasons:

| Reason | Lines |
|---|---|
| `unsupported-language` | every changed line of a file that is not Python |
| `no-test` | every changed line of a Python file with no tied test |
| `no-operator` | in a Python file with tied tests, a line that no break replaces |
| `checkout-differs` | every changed line of a Python file whose checkout differs from the commit |
| `not-parsable` | every changed line of a file that is not parsable as UTF-8 Python |
| `over-cap` | a line that has a break, none of which ran because of the cap |

A line inside the code that a break replaces counts as broken, even when the
break is reported on an earlier line. No entry is made for blank lines, for
comment-only lines of Python files, for files under a `tests` directory, for
deleted files, symlinks and binary files (a NUL byte in a file that is not
Python), or for a `docs/proof/*.mutants.yaml`.

The `proof-reviewer` of build-hex runs it as its first step, from the session's
tree. Its bash-path-lock denies `cepa` to locked agents, with that one exception:
`cepa mutate <item> [--queue NAME] [--max N] [--json]` at the start of the line.

```
cepa-mutate <item> [--queue NAME] [--repo DIR] [--max N] [--json]
```

Exit codes: `0` written; `1` `baseline-red`, or a test that does not repeat its
own green (state left outside the tree, or flaky); `2` refused (no base commit,
reservation of another tree, uncommitted work, bad id, symlinked destination);
`3` `cepa isolate` refused, pytest is missing or the throwaway tree cannot be
cleaned; `4` the file could not be
written; `128+N` stopped by signal N (SIGINT, SIGTERM, SIGHUP), with the running
test killed and the throwaway tree removed (a signal that was already ignored,
as under `nohup`, stays ignored). Once the final cleanup starts, these signals
are ignored and the command ends as it would have. On any non-zero exit no
result is written.

### `cepa-run`

Runs the repo's single-track queue for a time window with nobody awake. One
item per subprocess (`claude -p "/common:queue-run <queue> --max 1"`), inside
the `until/<run>` worktree the supervisor opens at launch; a full build after
every `done` item (red: the item becomes `blocked` and the branch goes back);
circuit breakers on consecutive failures and consecutive `blocked` items; a
pause for the account's 5-hour quota. Nothing goes to `main` or `origin`.

```
cepa-run <queue> (--for 12h | --until 07:00) [--repo DIR]
           [--max-failures 3] [--max-blocked 3] [--attempts-per-item 2]
           [--min-reserve 45m] [--slack 60m] [--with-permissions] [--dirty-ok]
           [--verify CMD | --no-verify] [--no-analysis] [--full-title] [--dry-run]

cepa-run pending [--repo DIR] [--json]       runs waiting for the owner, dead supervisors
cepa-run decide <queue>[/<run>] [--repo DIR]   one closed question at a time, applied on the spot
cepa-run land <queue>/<run> [--yes]      merge + full build + push to the clone's branch, local tag landed/<queue>/<run>
cepa-run close-dead <queue>/<run> [--yes]     the build a dead supervisor never ran
```

`cepa run ...` is the same command through the launcher (`cepa until` and `cepa-until` were its old names; the launcher refuses `cepa until` with the new name, and `cepa-until` stays only as a transition shim until the end of the reform). Full design, with the dated decisions, in [cepa-until.md](cepa-until.md).

### `cepa run digest`

The summary of a `cepa run` run that fits in one session. The run's `.log`
is stream-json of every subprocess and runs past 10 MB; this script chooses
mechanically what to read and says what it chose: the whole ledger, each
round's final report (`--result-max` characters), agent calls by type, tool
errors, cost, the process signals (a worktree opened by anyone other than the
proof-reviewer, a build gate bypassed with another module's green), the tail
of each supervisor build, and the current status and evidence of every item
touched. `/common:run-review` interprets it; this script does not opine.

```
cepa run digest <run>.jsonl [--result-max 3000]
```

Exit `0` ok, `2` the ledger does not exist.

## Frozen

Frozen commands still work, but nobody starts new work on them. The Maestro
(`/maestro:program-plan`, `/maestro:run`, `/maestro:resume`) has been frozen
since 2026-10-08: its session fork and merge train will be absorbed by the
`cepa run` conductor ([maestro.md](maestro.md)). `cepa dor` and `cepa hotspots`
only serve its parallel-waves plans. `cepa help` lists the two last, under a
`frozen:` line, and the slash commands are in the Frozen section of
[commands.md](commands.md).

| You want to... | Command |
|---|---|
| Plan, run or resume a parallel-waves program | `/maestro:program-plan`, `/maestro:run`, `/maestro:resume` |
| Gate a parallel-waves plan before forking | `cepa dor <plan.yaml>` |
| Find a repo's registry files before planning waves | `cepa hotspots <repo>` |

### `cepa-dor`

Definition of Ready for the slices of a parallel-waves `plan.yaml`: `READY`
or `NOT-READY` per slice, with the gaps named. Read-only; the intake gate that
`/maestro:program-plan` iterates with you.

```
cepa-dor <plan.yaml> [--wave N] [--fork-point REF] [--repo DIR] [--json]
                     [--enforcement-zone GLOB ...]
```

Checks: schema version and `mode: parallel-waves` (a single-track queue is
refused); at least four demands; surfaces disjoint from the other slices on
the plan's registry files (an intersection elsewhere is a warning, not a
veto); nothing inside the enforcement zone; an acceptance criterion (an
executable `acceptance_cmd` in a `.claude/no-build` repo); an observable
Given/When/Then or a declared `acceptance_form: substrate`; no open
strategic decision; minimum context; green baseline at the fork point. Exit
`0` all READY, `1` READY with warnings, `2` some NOT-READY or invalid plan.
See [maestro.md](maestro.md).

### `cepa-hotspots`

Measures a repository's registry files ("arquivos-cartório"): the files
almost every demand writes to, which a wave plan must declare in
`cartorios:` so `cepa-dor` can veto overlapping surfaces. Method: replay each
pair of real merges of the history with `git merge-tree`, count a point per
file that conflicts, rank. Without enough history it returns an empty list
and says why, never a heuristic.

```
cepa-hotspots <repo> [--ref REF] [--min-pairs N] [--limit N] [--json]
```

Exit `0` list produced (even empty), `1` insufficient history, `2` error.
