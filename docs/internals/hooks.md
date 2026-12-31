# Hooks reference

Every hook the marketplace ships, what fires it, what it reads, what it
writes, and how to debug it.

## Hook events used

CC supports several hook events. This marketplace uses six:

| Event | Fires | Marketplace usage |
|---|---|---|
| `PreToolUse` | Before a tool call lands. Hook can exit 2 to BLOCK the call. | `path-lock.py` + `bash-path-lock.py` (every topology incl. `marketing`), plus close to 30 `common` hooks gating matchers `Bash`, `Edit\|Write\|MultiEdit\|NotebookEdit`, `Write`, `Task`, `Monitor`, and specific `mcp__...` Jira/Bitbucket tool matchers (see the full list below) |
| `PostToolUse` | After a tool call returns. Hook can observe + write to disk. Cannot block (the call already happened). | `autonomous-checkpoint.py`, `mark-build-stale.py`, `capture-build-result.py`, `session-activity.py`, `loop-budget.py`, `editorial-lint.py` (common); `push-nudge.py` (review-gate) |
| `UserPromptSubmit` | When the user submits a prompt. Hook can observe; can inject system reminders. | `session-log.py`, `session-subject.py`, `session-mode.py`, `session-routine-guard.py`, `report-style-lint.py`, `feedback-nudge.py` (common) |
| `SessionStart` | Session boot. Hook can inject context. | `session-registry.py` (common) — registry hygiene + transparent handoff resume |
| `SessionEnd` | Session teardown. | `session-registry.py` (common) — WIP-autosave + deregister |
| `Stop` | After the main agent finishes a turn. | `session-checkpoint.py`, `report-style-lint.py`, `no-background-build.py`, `validation-owed-gate.py`, `herdr-needs-you.py` (common) |

`Monitor` (a CC tool name, used to poll a `run_in_background` job) is a
**matcher**, not a separate event; it shows up as a `PreToolUse` matcher on
`no-background-build.py`, which also matches `Bash`. Listed here because the
matcher table above used to omit it entirely.

## Hook payload anatomy

CC pipes a JSON payload to the hook's stdin. The shape varies by event;
common keys we rely on:

```json
{
  "tool_name": "Edit",
  "tool_input": {
    "file_path": "/abs/path/to/file.java",
    "old_string": "...",
    "new_string": "..."
  },
  "tool_response": {                     // PostToolUse only
    "content": "...",
    "is_error": false,
    "exit_code": 0
  },
  "agent_type": "build-hex:domain-dev",  // Subagent caller, plugin-namespaced.
                                             // Empty string when called from main session.
                                             // BUILT-IN CC AGENTS (statusline-setup,
                                             // Explore, Plan, general-purpose) arrive
                                             // with bare name, NO colon prefix.
  "cwd": "/abs/path/to/project",
  "session_id": "...",
  "hook_event_name": "PreToolUse"
}
```

`agent_type` resolution rules (see [`path-lock.md`](path-lock.md) for
the full design):

| Form | Source | Path-lock treatment |
|---|---|---|
| `<plugin>:<agent>` matching `PLUGIN_NAME` | Our subagent | Check `ALLOWED_WRITES` |
| `<plugin>:<agent>` with foreign prefix | Another plugin's subagent | Exit 0 (foreign — not our concern) |
| `<bare-name>` (no colon) | CC built-in (statusline-setup, etc.) | Exit 0 (foreign) |
| `""` (empty) | Main session orchestrator | Exit 0 (not gated) |

## Hook exit codes

| Exit | Meaning |
|---|---|
| `0` | Allow / observe / no-op |
| `1` | Generic error (CC may log; doesn't block) |
| `2` | **Block** (PreToolUse only). Stderr message reaches the calling agent so it can self-correct. |

## Every hook the marketplace ships

### path-lock.py × 6 (PreToolUse, matcher `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owners: `build-team/hooks/`, `build-hex/hooks/`, `discovery/hooks/`,
`design/hooks/`, `docs-topology/hooks/`, `marketing/hooks/`. (`build-solo`
ships no path-lock: it is deliberately hookless.)

Enforces per-agent write allowlists. Each instance has a `PLUGIN_NAME`
constant and an `ALLOWED_WRITES` dict keyed by agent name.

**Logic (post-fix flow):**

```python
1. Parse stdin JSON; fail-open on parse error.
2. If tool_name not in {Edit, Write, MultiEdit, NotebookEdit}: exit 0.
3. If file_path missing: exit 0.
4. raw_agent_type = payload["agent_type"]
   If has colon:
     prefix = raw_agent_type.split(":")[0]
     If prefix != PLUGIN_NAME: exit 0  (foreign plugin)
   Else: exit 0  (main session, built-in CC agent, or no agent info)
5. agent = detect_agent(payload)  (strips prefix; falls back to legacy keys)
6. If is_own_expertise_file(file_path, agent): exit 0
7. allowed = ALLOWED_WRITES.get(agent)
   If allowed is None: BLOCK ("unknown agent X")
8. If path_matches(file_path, allowed, project_root): exit 0
   Else: BLOCK with allowlist contents.
```

See [`path-lock.md`](path-lock.md) for design rationale, the
multi-plugin collision fix (`PLUGIN_NAME` prefix scoping), the
built-in-agent fail-open fix, and debugging via
`CEPA_HEX_PATHLOCK_DEBUG=1`.

### bash-path-lock.py × 6 (PreToolUse, matcher `Bash`)

Owners: same six topologies as `path-lock.py`.

One exception to its denial of unlisted verbs: `proof-reviewer` may run
`cepa mutate <item> [--queue NAME] [--max N] [--json]`, at the start of the line.

The Bash half of the path-lock. `path-lock.py` only gates
`Edit/Write/MultiEdit` — so an agent blocked from a `Write` could land the
same write through the shell (`sed -i`, `cat > file`, `tee`, a heredoc). This
hook closes that bypass: it detects **shell-level writes** to an **in-project**
path outside the agent's allowlist and exits 2.

**Logic:**

```python
1. tool_name must be Bash; act only on this plugin's prefixed subagents.
2. Reuse the sibling path-lock.py's allowlist (build_allowed_writes /
   ALLOWED_WRITES, imported via importlib — single source of truth).
3. extract_write_targets(command): redirections (>, >>), tee, sed -i, cp, mv,
   install, dd of=, `git mv`, truncate. Indecidable constructs (python -c,
   heredoc-to-interpreter, ...) → fail open, but logged to
   BASH_PATHLOCK_COVERAGE_LOG.
4. For each target inside project_root and outside the agent's allowlist
   (own expertise file exempt): BLOCK. Out-of-root targets (/tmp, $HOME,
   build caches) are out of scope — allowed.
```

Deliberately narrow to keep false positives near zero: subprocess-internal
writes (`mvn`, `git`, `npm`) are invisible — only explicit shell redirection/
file-mutation commands are caught. It is a guardrail, not a sandbox; see
[`path-lock.md`](path-lock.md)#the-bash-half-and-the-enforcement-surface.

### enforcement-guard.py (PreToolUse, matcher `Bash` + `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`.

The path-locks protect in-project paths; they cannot protect the files that
DEFINE the rules, which live out of root: installed plugin code under
`~/.claude/plugins/`, the global `~/.claude/settings.json` (which declares the
hooks), and a project's own `.claude/hooks/`. A subagent once edited the cached
`path-lock.py` via Bash to whitelist itself — a silent privilege escalation
both locks allowed (out-of-root blind spot). This guard is the missing
invariant: **no plugin subagent writes the enforcement surface, anywhere.**

**Logic:**

```python
1. Only gate plugin-prefixed subagents (main session / built-in agents
   fail open — you can still reinstall + edit settings).
2. Collect targets: file_path (Edit/Write) or shell-write targets (Bash).
3. BLOCK if a target resolves under any `.claude/` segment whose child is
   `plugins`, `hooks`, or one of {settings.json, settings.local.json,
   keybindings.json} — home OR project.
4. Carve-out: the agent's own <agent>-mental-model.yaml in an expertise/
   dir stays writable (its legitimate mental-model home, even in the cache).
```

### waiver-write-guard.py (PreToolUse, matcher `Bash` + `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`.

`proof-verdict-guard` accepts any `.claude/waivers/*.yaml` whose required
fields are filled, so an agent that writes one by hand with `autor: alegomes`
forges the owner's decision. This guard denies, for **every** agent (main
session included, unlike `enforcement-guard`), a file-tool write, a shell write
target (`_shellscan`) or an inline interpreter (`python`/`perl`/`ruby`/`node`
with `-c`/`-e`, or a heredoc) whose text names `.claude/waivers`. Reads stay
allowed. The legitimate writers never put the literal path on the call:
`waivers.write` (a proposal inside a run), `cepa queue answer` (the owner's
terminal command) and `/board-flow:decide`. A target that reaches the folder through a symlink is resolved and denied too (file tools and shell write targets). Limits: an inline interpreter that reaches the folder through a link is not seen (its check reads the literal path only); the look inside `bash -c '...'` stops at 3 nested levels, so a write wrapped deeper than that is not seen. The Bash scan runs on every command, so an internal error in it fails open (one stderr line, exit 0); a deny always exits 2. Test: `tests/test_waiver_write_guard.py`.

### no-worktree-in-run.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`.

With `CEPA_RUN` set (read through `_cepaenv`, so the old `CEPA_UNTIL_RUN` counts),
denies `git worktree add` (also `git -C x worktree add`, `git -c k=v ...`),
except when the payload's `agent_type` is `proof-reviewer` or `ui-proof-reviewer`
(with or without a `<plugin>:` prefix). Reads the command through `_shellscan`,
so quoted text and heredocs are not matched. Outside a run it never fires; an
internal error allows the call. The denial (pt-BR) says to prove red by ordering
(test before fix) or to leave it to `proof-reviewer`. Test:
`tests/test_no_worktree_in_run.py`.

### proof-isolate-guard.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`.

For any caller (no `agent_type` exemption, no `CEPA_RUN` requirement: the
2026-12-13 incidents, where broken code run in a proof worktree executed
`kill -- -1`, also happened in interactive sessions), denies a Bash call that
runs code in a throwaway proof worktree without `cepa-isolate`. A throwaway
proof worktree is a path under `/tmp`, `/private/tmp` or `$TMPDIR` whose first
component below the root starts with `proof-` or `ui-proof-`. A segment acts in
one when its directory (payload `cwd`, moved by `cd` and `git -C`) is one, or an
argument of it is a path inside one. It passes when its real program (past `env`,
`timeout`, `VAR=x`) is `cepa-isolate` or `cepa isolate`, or is on the allowlist of
programs that run no code of the card (git, ls, cat, sed, rm, find without
`-exec`...); everything else (`./mvnw`, `python3`, `npm`, `sh -c`...) is denied. The one
exemption is the browser: `playwright` (also `node_modules/.bin/playwright`) or
`npx [flags] playwright` passes without the wrapper, because Chromium dies inside
`sandbox-exec` and the page code cannot signal OS processes (the KP-3 decision);
`ui-proof-reviewer` also passes `extension_dir` from the throwaway tree there.
The denial (English) names the segment, says why, prints the corrected command
(the original line with each offending segment prefixed by `cepa-isolate -- `, placed after
any leading `VAR=x` assignments; a segment whose program is the builtin `source`, `.`
or `exec` becomes `cepa-isolate -- sh -c '<segment>'`) and
says that a refusal of `cepa-isolate` (exit 126/127) skips the level, verdict
NEEDS-HUMAN. Outside a proof tree nothing changes; quoted text and heredocs are
not read as calls (`_shellscan`). It does not read `$(...)`, backticks, `eval`, a
tree reached through a variable or symlink. An internal error allows the call.
Known limits, all deliberate-bypass gaps and not the normal proof flow, which is
what the hook covers: `git` is on the safe list although `git rebase -x`,
`git bisect run`, `-c core.pager=...` and repo hooks can run code; `awk` with
`system()` passes; a `bash -c '...'` started OUTSIDE the tree with a `cd` into it
inside the quotes is not read; `$(...)` and `pushd` are not read.
Test: `tests/test_proof_isolate_guard.py`.

### run-head-guard.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`.

With `CEPA_RUN` set (read through `_cepaenv`), denies any command that would move
HEAD when its effective directory is a worktree whose current branch starts with
`until/` (the run's worktree). It applies to every agent, `proof-reviewer` and
`ui-proof-reviewer` included. The effective directory is the
payload's `cwd`, moved by `cd X` and `git -C X`; a `cd` inside a subshell does not
outlive it, and after a `cd` that may have failed both directories are checked. A detached throwaway tree (`/tmp/proof-X`), a directory that does not
exist and one that is not git all allow, and so does going back to the branch from
a detached HEAD. Denied: `git checkout <commit-ish>` with no path (also
`<ref> --` with nothing after the `--`, `-b`/`-B`/`--orphan`/`--detach`, `-`, a
name that only exists as a remote branch), `git switch ...`, and a single argument
containing `$`, which cannot be resolved. Allowed: `git checkout [<ref>] -- <path>`,
`git checkout <ref> <path>`, `-p`, checkout or switch to the branch already
checked out, `git checkout HEAD`. Redirections (`2>/dev/null`) are not paths;
wrappers (`env`, `command`, `VAR=x`) and `bash -c "..."` are read with the helpers
shared with `no-worktree-in-run.py` in `_shellscan.py`. An internal error allows
the call. The denial (pt-BR) says the commits made after it would sit outside the
run's branch and gives the two ways out: `git checkout <ref> -- <file>`, or
working in the throwaway tree by literal path (`git -C /tmp/proof-... checkout`).
Before reading it joins backslash-newline continuations and cuts `#` comments outside quotes and drops heredoc bodies (the command after one is still read), in a `bash -c` string too; `timeout [opts] DURATION` counts as a wrapper, and the `-C` of a wrapped git is followed; it does not read `eval`, `xargs`, backticks, `$(...)`, plumbing (`symbolic-ref`, `update-ref`), `rebase`, `bisect`, `pushd`, `nice`, `time -p` or a tree named by `--git-dir`, `GIT_DIR=` or `env -C`, a long option cut short (`--det`), or a `cd` undone by a following `|` or `&`, and there the supervisor's reattachment of the branch is the net.
Test: `tests/test_run_head_guard.py`.

### maven-reactor-guard.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`.

`./mvnw test -pl <modulo>` **sem** `-am` resolve os módulos irmãos pelos jars do
`~/.m2` em vez de recompilar o reator. Cache defasado ⇒ os testes rodam contra
código antigo e o vermelho é **falso**: determinístico, reproduzível e irreal —
o que faz ele se disfarçar de bug funcional. Em 2026-07-21 (WEGO-1949) isso
custou uma investigação inteira e um card acusando indevidamente uma feature
entregue: o jar de `application` era de 16/jul e sequer tinha o método que o
teste exercitava. Já estava documentado no README do projeto e na memória, e
reincidiu — daí a barreira ser mecânica e bloquear, não avisar.

**Logic:**

```python
1. Só tool Bash; comando contendo `stale-ok` fail-open (escape hatch para
   quem ACABOU de rodar `./mvnw install -DskipTests`).
2. cwd precisa ser raiz de reator multi-módulo (`<modules>` no pom.xml).
   Single-module e sem-pom fail-open — o problema não existe lá.
3. Por segmento (split em ; | && ||): achar uma invocação REAL do Maven.
   Prefixo de env (`FOO=bar ./mvnw`) e wrapper (`timeout 600 mvn`) contam;
   `echo`/`grep`/`cat` + amigos não — ali o `mvn` é texto citado.
4. `-pl`/`--projects` (inclusive `-pl=x`) sem `-am`/`--also-make` é candidato a
   bloqueio, coletado em TODOS os segmentos do comando (não só o primeiro):
   `./mvnw -pl a clean && ./mvnw -pl b test` tem dois ofensores. `-amd`/
   `--also-make-dependents` NÃO conta: constrói os dependentes, não as
   dependências, então o buraco continua aberto.
5. Três liberações automáticas (2026-09-27, docs/investigations/
   2026-09-25-stale-e-reactor-no-wego.md seção 5), goals via `_mvnscan.py`:
   (a) todo goal do segmento é não-compilante (`clean`/`validate`/
   `initialize`/`dependency:*`/`help:*` — `install` fica de fora de
   propósito) — aplicada por ofensor: com vários ofensores no comando, o guard
   usa o PRIMEIRO que compila para as regras 5c/6, e só libera de fato quando
   TODOS os ofensores não compilam (bug corrigido em 2026-09-27: olhar só o
   primeiro segmento deixava um `-pl b test` que compila passar escondido
   atrás de um `-pl a clean` inofensivo); (b) `.claude/last-root-install.json`
   (gravado por `capture-build-result.py` a cada Maven SUCCESS que roda
   `install` sobre o reator inteiro — sem `-pl`, sem `-rf`/`--resume-from`, e
   com o pom EFETIVO — `-f`/`--file`, se presente, resolvido relativo ao build
   dir; sem `-f`, o pom.xml do próprio build dir — apontando para o pom.xml da
   RAIZ DA SESSÃO, não de um submódulo. `cd domain && ./mvnw install` sem
   `-f` nenhum NÃO grava: o pom efetivo é o de `domain`, não o da sessão, bug
   reproduzido pelo pair-reviewer em 2026-09-27) existe na raiz da sessão e
   nenhum arquivo-fonte do reator (`_buildsource.is_source`) tem mtime posterior ao
   `at` gravado ali — fail closed se o arquivo faltar/for ilegível; (c) goal
   `quarkus:*` nunca ganha a sugestão de `-am` (quebraria o prefixo do plugin)
   — sem install fresco, a mensagem manda instalar a raiz e repetir o mesmo
   comando.
6. BLOCK se nenhuma liberação valeu. `T.emit("maven_reactor_allow", ...)` nas
   liberações 5a/5b; `T.emit("maven_reactor_block", ...)` com
   `reason="pl-without-am"` (genérico) ou `"quarkus-without-fresh-install"`.
```

Testes: `tests/test_maven_reactor_guard.py` (sem deps) e
`tests/test_capture_build_result_root_install.py` (marcador de install da
raiz).

### gate-advance.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`.

Hard gate against advancement commands (`git commit`/`push`, `gh pr
create/merge`, deploys) when `.claude/last-build.json` is unsafe. Two
tiers: LOCAL (`git commit`, recoverable, fails open on a missing
baseline with a loud warning) and SHARING (push/PR/deploy,
unrecoverable, fails closed on a missing baseline), plus a
`.claude/no-build` opt-out and a warning-only path for repos with no
recognizable build manifest. `UNKNOWN` status is treated as `FAILURE`.
This is one of three hooks (with `mark-build-stale.py` and
`capture-build-result.py`) behind the `last-build.json` state machine;
the full behavior table, states, and recovery flows live in
[`../green-or-revert.md`](../green-or-revert.md); this entry just
says where the gate sits in the hook lifecycle. Internal file format
and per-tool detection detail: [`build-state.md`](build-state.md).

### mark-build-stale.py (PostToolUse, matcher `Edit|Write|MultiEdit`)

Owner: `common/hooks/`.

Marks `last-build.json` as STALE after source edits.

**Logic:**

```python
1. Parse stdin; tool_name must be Edit/Write/MultiEdit.
2. file_path = tool_input["file_path"]
3. If is_source(file_path):
     - Read current .claude/last-build.json (if present) for last_known_*
     - Write new state: { status: STALE, since: now, after_edit_to,
       last_known_status, last_known_at, last_known_command }
4. Else: exit 0 (not production code; docs/specs/tests don't invalidate)
```

`is_source` allowlist: source-language extensions (`.java`, `.ts`,
`.py`, `.go`, etc.), build manifests (`pom.xml`, `package.json`,
`Cargo.toml`, etc.), SQL migrations. Path exclusions: `.claude/`,
`docs/`, `spec/`, `specs/`, `*/src/test/`, `/test/`, `/tests/`,
`/__tests__/`.

### capture-build-result.py (PostToolUse, matcher `Bash`)

Owner: `common/hooks/`.

Detects build/test invocations and writes SUCCESS or FAILURE to
`last-build.json`.

**Logic:**

```python
1. Parse stdin; tool_name must be Bash.
2. command = tool_input["command"]
3. Match against PATTERNS list (maven, gradle, npm, yarn, pytest,
   cargo, go-test, docker-build). If no match: exit 0 (don't classify).
4. For matched kind:
     - Extract response text from tool_response (handles dict shape
       variants: stdout/output/result/content/stderr)
     - Check for kind-specific marker: BUILD SUCCESS / BUILD SUCCESSFUL
       in success path; BUILD FAILURE / BUILD FAILED in failure path
       (docker-build uses its own text markers, no exit code to read)
     - Fallback: exit_code 0 → SUCCESS; non-zero → FAILURE
     - Ambiguous (marker missing, exit code unknown): exit 0
5. Follow a leading `cd X &&`/`cd X;` prefix (effective_build_dir) to
   find where the build actually ran; a build outside the session tree
   (e.g. a proof-reviewer throwaway worktree) is recorded in THAT
   directory's own .claude/last-build.json, never the session's.
6. Write { status: SUCCESS|FAILURE, at: now, command, kind,
   tail: last ~12 lines of response_text }
```

Pattern list is extensible — add a `(regex, kind, success_marker,
failure_marker)` tuple to `PATTERNS`. `None` markers fall back to exit
code only. Full behavior table: [`../green-or-revert.md`](../green-or-revert.md).

### autonomous-checkpoint.py (PostToolUse, matcher `Task`)

Owner: `common/hooks/`.

Out-of-band state writes during autonomous runs. Active only when
`CEPA_AUTONOMOUS_RUN_ID` is set in env.

**Logic:**

```python
1. Read CEPA_AUTONOMOUS_RUN_ID env. If unset: fast no-op.
2. Parse stdin; tool_name must be Task.
3. Extract subagent_type, prompt summary (description or first ~200
   chars of prompt), result text (handles list-of-blocks shape).
4. Append YAML list item to docs/autonomous/<run-id>/state.yaml's
   "log:" section: { timestamp, subagent, prompt_summary,
   result_summary, exit_status }.
5. Failures stderr-only; never break the workflow.
```

Append uses raw file manipulation (not PyYAML — no external deps).
Trusts the file ends with a `log:` list created by
`/common:autonomous-start`.

### session-log.py (UserPromptSubmit)

Owner: `common/hooks/`.

Captures every user prompt to `.claude/session-log.md` with date and
UTC time headers.

**Logic:**

```python
1. Parse stdin.
2. prompt = payload["prompt"] or payload["message"] (handles dict
   content shape).
3. Skip empty/whitespace prompts (CC sometimes fires on internal
   events).
4. Append to .claude/session-log.md:
   - First write to file → "# Session log\n\n## YYYY-MM-DD\n\n"
   - New date → "\n## YYYY-MM-DD\n\n"
   - Entry → "### HH:MM:SS UTC\n\n<prompt>\n\n"
```

`/common:recap` reads this file to render its "Asked / Status /
Delivered" table.

### feedback-nudge.py (UserPromptSubmit)

Owner: `common/hooks/`.

Notices when a prompt is a complaint **about the harness** and injects one line
telling the agent to record it (`common:feedback-capture` skill →
`cepa-feedback add`) before getting on with the turn's actual work.

**Logic:**

```python
1. CEPA_FEEDBACK_NUDGE=off → silent (kill switch).
   Strip every <task-notification>...</task-notification> block first: a
   subagent/background-task notice arrives as the prompt, carrying the
   AGENT's text, not the owner's. Nothing left → silent (and the
   once-per-session marker is not spent).
2. Require BOTH regexes on the remaining prompt:
   - QUEIXA: complaint shape ("me irrita", "para de", "não devia", ...)
   - ALVO:   a harness target (cepa|hook|gate|comando|skill|agente|
             worktree|plugin|/plugin:command|...)
   Either one alone → silent. "That vendor API is broken" is a project
   card, not harness feedback.
3. Once per session: marker file `.claude/feedback-nudge` (anchored with
   _wtlib.session_root, never the raw cwd) holds the session_id.
4. Inject additionalContext. Never blocks, never answers the complaint.
```

Why a hook and not just the skill: the same lesson this repo has catalogued
three times — a control that depends on the agent remembering is not a control.
The skill says *how* to record; the hook makes sure the moment gets noticed.
Once per session, because a line repeated every turn is how you teach an agent
to ignore it.

### session-subject.py (UserPromptSubmit)

Owner: `common/hooks/`.

Lexical subject-shift detection plus the wrap-up/handoff nudge. Tracks a
per-session vocabulary centroid in the registry entry. "Lexical proposes, model
disposes": the hook injects a discreet note; the model, which understands the
live conversation, decides whether to surface it.

- **Subject divergence** (overlap below `CEPA_WT_SUBJECT_THRESHOLD`, after a
  baseline of `CEPA_WT_SUBJECT_MINPROMPTS`): a gentle hint to isolate a new
  task in its own worktree.
- **Wrap-up nudge** (a divergence AND a recent commit = prior work closed, OR a
  long session past `CEPA_WT_SESSION_SOFTCAP=45` prompts): suggest saving a
  handoff and starting fresh; on agreement the model runs `/common:handoff`.
  Higher bar than the isolate-hint to avoid nagging.

Off-switches: `CEPA_WT_SUBJECT=off` (whole detector), `CEPA_WT_NUDGE=off`
(just the wrap-up nudge).

### session-activity.py (PostToolUse, matcher `Edit|Write|MultiEdit`)

Owner: `common/hooks/`. Records which top-level dirs a session touches into its
registry entry (`touched_dirs`), feeding the worktree "multi-area" flag and the
handoff checkpoint's "areas touched" line.

### session-registry.py (SessionStart / SessionEnd)

Owner: `common/hooks/`. The live-session registry + worktree hygiene, plus
**transparent handoff resume**. On start: registers the session (capturing
`start_commit`), prunes dead entries, **warns when the repo's plugin code isn't
what's installed** (see below), warns on same-tree overlap, auto-cleans
finished worktrees, removes the leftover folder of a removed worktree when it holds
nothing but `.claude/session-log.md` (listed in the home worktree index, no live
session, diary untouched for 24h; the diary is first copied to
`.claude/rescued/<name>/`), and — via a direct branch-keyed lookup — injects the
previous session's handoff as background with a "don't announce, just continue"
rule (suppressed when a live peer shares the tree or the handoff is >48h old).
On end: WIP-autosaves a dirty `session/*` worktree and deregisters.

**The version notice (`_pluginver.py`).** The most recurring failure in this
project's history is epistemic, not technical: a fix is committed, never
installed, and everyone — owner and agent — keeps operating as if it were live.
`cepa-doctor` has always detected this, but only when someone chose to ask,
which is never the moment you suspect anything. `_pluginver.boot_notice()`
compares every repo `plugin.json` against the newest version in the cache and
returns **one line** naming what isn't live — or `None`, which is the normal
case and deliberate: a notice that fires every session trains the eye to skip
it. It is the **first** notice in the list, because a version drift contaminates
how you should read every other conclusion in that session.

`cepa-doctor` and this hook share the comparator through `_pluginver.py` rather
than each carrying a copy — the same single-source discipline the path-locks
still owe. Cache *ahead* of the repo is silent (another clone installed newer;
that's the doctor's business, not an alarm). Tests:
`tests/test_pluginver_boot.py` (17 checks; perturbation: dropping the call from
`session-registry.py` turns 2 red).

**The handoff claim (`_handoff.py`).** A handoff is resumed by one session.
Delivery records who took it, in the frontmatter (`resumed_by`) and in a
sibling `.claim` file created with `O_EXCL`, both tied to the handoff's
`updated_at`. The live-peer check compares the exact `cwd` and missed a session
opened in a subdirectory; the claim does not guess. A dead claimer's claim is
released. `tests/test_handoff_claim.py` (13 checks; perturbation: making
`holder()` return nothing turns 4 red). See [`../handoff.md`](../handoff.md).

**The memory validity sweep (`_memval.py`).** A Claude Code memory that asserts
a *state* ("not installed yet", "not run on a real repo") carries
`validade: YYYY-MM-DD` under `metadata:` in its frontmatter. Past that date the
sweep prefixes its line in `MEMORY.md` with `[VENCIDA desde D, reconfira antes
de afirmar]` and the session gets a notice naming it. The mark lands for the
*next* session (this one already loaded the index); the notice covers this one.
A memory without the field never expires, and extending the date removes the
mark. The memory directory is derived from the main clone's path, the way
Claude Code names it. By hand: `python3 common/hooks/_memval.py sweep`.
`tests/test_memoria_validade.py` (21 checks, one drives the real hook as a
subprocess; perturbation: dropping the call turns 2 red).

### session-checkpoint.py (Stop)

Owner: `common/hooks/`. Every turn, rewrites the AUTO zone of
`<main-root>/.claude/handoffs/<branch-slug>.md` with mechanical facts (commits
this session, dirs touched, last intents from `session-log.md`). Crash-proof:
the skeleton is always current, so a token-limit kill never loses the thread.
The narrative (NOTE zone) is written separately by `/common:handoff`; the two
zones are marker-delimited and never clobber each other (`_handoff.py`).

### loop-budget.py (PreToolUse + PostToolUse, matcher `Task`)

Owner: `common/hooks/`.

Separates **iterating** (each round carries new information) from **repeating**
(the same round, the same red). `engineering-lead` is told to "iterate until
APPROVED" and `till-done` says not to stop early; neither has a ceiling, so a
card whose failure the worker can't see can burn a whole session cycling
dev→qa→dev.

The signal that the loop started is available without guessing: **the failure is
the same**. The fingerprint comes from the delegation's *result*, not its prompt
— the prompt changes every round (it carries the feedback), the failure doesn't.

```python
PostToolUse: extract a failure signature from the result → count it in
             .claude/loop-state.json. Volatile noise (timestamps, durations,
             SHAs, /tmp paths) is normalized away first, or the same failure
             would look new every round and the ceiling would never fire.
             A SUCCESS in last-build.json clears the table.
PreToolUse:  any signature at CEPA_LOOP_LIMIT (default 3) → exit 2, naming the
             repeated failure and the three ways out (diagnose / go green /
             declare BLOCKED with the diagnosis).
```

The counter lives outside the agent's reach for the same reason as
`last-build.json`: whoever is being judged doesn't write the number that judges
them. A signature absent for 6 delegations is forgotten (a red already fixed
must not keep counting). Turning it off is an explicit decision
(`CEPA_LOOP_BUDGET=off`), never an accident — same discipline as the
`.claude/no-build` marker.

`loop-state.json` is in `_wtlib.RESCUE_SKIP`: it describes the session that
produced it, so carrying it into another tree would block a delegation over
someone else's red.

Tests: `tests/test_loop_budget.py` (16 checks). Half of them exist to prove it
does **not** bite legitimate iteration — alternating failures, a green build, a
clean run: all pass. A ceiling that bites real work gets switched off on day
one, and then protects nothing.

### lead-no-worktree.py (PreToolUse, matcher `Task`)

Owner: `common/hooks/`. Blocks spawning a lead agent with worktree isolation —
leads are write-locked out of the workers' lanes, so isolating them is a
mistake. Exit 2 with a re-issue suggestion.

### acceptance-gate.py (PreToolUse, matchers `Bash` and `mcp__.*(transitionJiraIssue|jira_transition_issue)`)

Owner: `common/hooks/`. Blocks the In-Review transition while the per-card
acceptance audit (`.claude/acceptance/<KEY>.yaml`, written by
`completion-auditor`) is absent or incomplete. Also matches `Bash`: the
`twg` CLI transitions a card the same way the MCP tool does, and used to slip
past this gate uncaught because it never showed up as an `mcp__...` call. See
[`../acceptance-completeness.md`](../acceptance-completeness.md).

### no-busy-wait.py (PreToolUse, matchers `Bash` and `Monitor`)

Owner: `common/hooks/`. Blocks active-waiting Bash (`sleep`-in-a-loop,
polling a marker file, `wait` on a backgrounded PID), measured as the
single biggest wall-clock cost in the harness's own transcripts
(2026-08-26 measurement). Steers the agent toward `run_in_background` +
being re-invoked on completion instead of burning a turn in a spin-loop.

A loop inside `Monitor` passes: the Monitor runs in the background and is the
supported way to wait for a condition (fb-20261122-3). Claude Code (measured on
2.1.332) also fires the `Bash`-matcher hooks for a Monitor call, with a payload
identical to a real Bash call, and runs both hook processes in parallel. So the
`Monitor`-matcher run writes a marker named after the `tool_use_id`
(`$TMPDIR/cepa-monitor-calls-<uid>/`, `CEPA_MONITOR_MARK_DIR`), and the Bash
path, only when it is about to block, waits up to `CEPA_MONITOR_GRACE` (2s)
for that marker. No marker, no block lifted.

### validation-owed-gate.py (Stop)

Owner: `common/hooks/`. Blocks the end of a turn while the session owes a
validation-lead verdict for an item it built. `cepa-queue finish` writes a
marker in `~/.claude/cepa-validation-owed/<session-id>/` when it refuses
`done` for lack of `docs/validation/<id>.yaml`, or when the item goes back to
`pending` without it; `done` or `blocked` removes it. The block message names
each item and the way out (delegate to validation-lead, close `blocked`, or
delete the marker if the item was not built). Does not block twice in a row
(`stop_hook_active`). Origin: fb-20261103-1, two built WEGO items left
`pending` while the session asked the owner whether to run the validator.

### herdr-needs-you.py (Stop)

Owner: `common/hooks/`. When a turn ends with a pending question, the session
goes under "Needs you" in the Herdr desktop app (spec
`docs/spec/pergunta-do-cepa-aparece-no-herdr.md`, CS-1 and CS-2). A pending
question is either (a) a "Decisions and next steps" (or "Decisões e próximos passos") section with at least one
numbered item, or (b) a last non-empty line that ends in "?". When both exist, (a)
wins and the `msg` is the first numbered item. For (b), only the last line counts:
a "?" in the middle of the text does not. Trailing blanks and closing Markdown
emphasis (`*`, `_`) after the "?" are ignored, so `**Topo essa regra?**` counts, and
the `msg` is that line without the emphasis and without a leading list, quote or
heading marker. A last line inside a code fence does not count (a message that
ends with a closing fence ends in ``` and does not count either). `Nada pendente.`
is not a question. Known limits, decided in the spec ("Decided without asking"):
a "?" followed by a parenthesis, quote, emoji, `<br>` or `~~` does not count; a last line
that is a URL ending in "?" does; only three-backtick fences are recognised, not
`~~~` nor the length of the fence. The check uses `str` methods only, no regex with adjacent
unbounded runs: a very long last line costs linear time.

Claude Code writes its own `done` (OSC 7501) after the Stop hooks, so the
hook does not write `blocked` itself: it spawns a detached watcher (the same file
with `--watch`) that polls `herdr-core get <terminal> --json` every 0.2 s for at
most 5 s and writes `state=blocked:kind=question:app=claude-code:msg=<b64>` to the
terminal device only after reading `done` (or, CS-9, `working` with a background shell still
running, below). The `msg` is one line, cut to 200
chars. Silent when `HC_TERMINAL_ID` is unset, `CEPA_RUN` (or the old `CEPA_UNTIL_RUN`) is
set, the payload has `agent_id`, the session's stdin is known not to be a terminal
(CS-5, below), there is no `herdr-core`, or no terminal device is found by walking up
the parent chain with `ps`. A turn without a pending question (`Nada pendente.`, or no
numbered item and a last line that does not end in "?") writes nothing and never calls `herdr-core`, so Claude Code's own
`done` stands (CS-3).

CS-5: the end of a turn of a headless `claude -p` writes nothing. A `claude -p` of a
run carries `CEPA_RUN`; one started from the Bash tool of an interactive session or
by cepa-prove does not, inherits `HC_TERMINAL_ID`, and would leave a token (retiring
the real session's watcher) and start a watcher on that terminal. The hook cannot
look at its own stdin (always the payload pipe), so after the guards and before the
token it reads the stdin of the Claude Code process that owns the turn: Claude Code
exports `CLAUDE_PID` to hooks (that process, set fresh even when nested), and
`lsof -a -p <pid> -d 0 -Ftn` names fd 0 (measured with claude 2.1.346: `/dev/null`
under `claude -p ... < /dev/null`, `/dev/ttysNNN` on a terminal). A name starting with
`/dev/tty` or `/dev/pts/` is a terminal; any other name (`/dev/null`, a pipe, a
socket) makes the hook return. Fail open: no `CLAUDE_PID`, a value that is not
digits, no `lsof` (looked up on `PATH`, then `/usr/sbin`, `/usr/bin`), an error or a
3 s timeout, or no name in the output means "unknown" and the hook goes on as before,
so CS-1 never depends on `lsof` working. Not covered: a `claude -p` typed by hand in
a terminal, whose stdin is that terminal. Tests: `test_cs5` (each silent case, also
asserting no `herdr-core` call and no token file, has a control that writes). Live:
`tests/e2e_herdr_needs_you.py --only cs5` (a stand-in for a run in a Herdr terminal
runs the real `claude -p` as its child: `cs5-run`, `cs5-stdin`, and `cs5-control` with
the terminal as stdin, which has to read `blocked`).

The owner's answer (CS-4). Answering after the session shows "Needs you" needs no
code: Claude Code writes `working` on the next prompt, and looking at the tab
changes nothing (the status stays `blocked`; the app's own view record is the label
`herdr.seen=<turn>`, which does not touch `status`). The case that needs code is an
answer typed while the Stop hooks of the question's turn are still running
(measured live 2026-12-12, claude 2.1.346): Claude Code goes straight into the next
turn and writes no `done` between the two (`working` stays, and herdr-core's `turn`
does not move, so `turn` cannot tell the watcher's `done` from the next turn's). The
watcher, still inside its 5 s, used to read the next turn's `done` and put the
already answered question back under "Needs you" until the following turn. The next
turn's Stop hook always runs before that `done`, so every Stop hook that is a real
turn of the terminal (past the `HC_TERMINAL_ID`, `CEPA_RUN` and `agent_id` guards,
question or not) writes a token (`<tempdir>/herdr-needs-you-<uid>/<terminal>`, a
fresh `<pid>-<time_ns>`), passes it to its watcher, and a watcher stops when the file
no longer holds its token: checked before each poll and again after reading `done`.
If the token cannot be stored the watcher runs as before (fail open). What remains:
(1) the gap between reading `done` and the `write` (a `herdr-core get` takes 5 to
13 ms): an answer inside it is overwritten by `blocked` until that turn ends;
(2) an answering turn interrupted with Esc runs no Stop hook, so within 5 s of the
question's turn the older watcher can still write. Tests:
`tests/test_herdr_needs_you.py` (`test_cs4`: a later Stop of the same terminal
supersedes, each silent case with a control that writes); live rounds:
`tests/e2e_herdr_needs_you.py` (`--only cs3`, `--only cs4`). The `cs4` rounds look
at a terminal the script created (`attach --observe` plus the `herdr.seen` label),
which is an approximation of the app's view, not the app focusing a tab.

CS-9: a question wins over a background shell still running. Measured live 2026-12-13
(claude 2.1.346, Herdr app): a turn that starts a `run_in_background` shell and ends
with the question never gets a `done`. Its last status is `working` with `msg`
"1 shell still running" (written at the end of the turn; while a turn runs the status
is plain `working`), so a watcher that waited only for `done` wrote nothing and the
row stayed under "Working". The watcher now also writes `blocked` when it reads
`working` with a `msg` that is a string ending in "still running" (right-stripped;
`state_of` returns `SHELL_RUNNING` for it), and the supersede check after the read
applies to both reads. The match is case-sensitive and exact at the end (trailing
blanks ignored): "2 shells still running" counts; "STILL RUNNING", "still running.",
"still  running" and the words in the middle do not. A CS-2 question (last line ending
in "?") wins the same way. Plain `working`, `working` with any other msg or a msg that is
not a string, and any other state with that msg keep it polling; a turn with no
question and a shell alive writes nothing and never calls `herdr-core`. A `blocked`
written that way stayed for as long as the shell lived (22 s measured, 23 s in the
live round). When the shell ends, Claude Code opens a turn on its own and writes
`done` when it ends: CS-10 below keeps the question through it. A turn with no
question and a shell alive stays `working`. Tests: `test_cs9` (silent cases each with a control
that writes; the fake `herdr-core` reports a given `msg` after N polls); live:
`tests/e2e_herdr_needs_you.py --only cs9` (a background `sleep 25.<digits>` unique per
round, found with `ps` so the status can be shown read WHILE the shell is alive).

CS-10: an unanswered question stays under "Needs you" after the background shell ends.
Measured live 2026-12-13: when the shell ends Claude Code opens a turn by itself (a
transcript row with `origin.kind` `task-notification`, `promptSource` "system"), and
when that turn ends writes `done`, so a message with no question took the row out of
"Needs you" with the question unanswered. The hook is stateless: when the current
message has no question, `pending_question` walks the transcript backwards from the
end (blocks of 64 KB, at most 32 MB, stopping at the first owner row). An automatic
opening row (`task-notification`, `peer`, or `promptSource` "system" with a kind that
is not human) is a boundary and the last assistant text before it is how the previous
turn ended; a question there is the pending one, otherwise the walk goes on to that
turn's own opening, so a chain of automatic turns keeps the question. The owner acting
ends the walk with nothing pending: a human row (typed, queued, accepted suggestion, a slash command that opens a turn),
any user row of an unknown shape (no `origin`: a `!` command with `<bash-input>`/`<bash-stdout>`,
a local command such as /model with `<command-name>`/`<local-command-stdout>`), a `queued_command` attachment of human or
unknown origin, and the answer to the option box (`toolUseResult` a dict with `answers`).
A row met before the question that does not parse, or parses with a malformed `message` (a string), may be the owner's answer, so it also ends the walk with nothing pending: a corrupt transcript can cost a notice, never raise an answered question.
Sidechain rows, blank lines, tool results, meta rows (Stop hook feedback, a skill body,
a system-reminder), compact summaries and automatic `queued_command` attachments are
skipped. The text of the current turn is never used. When an automatic turn brings a
question of its own, that newest question wins. Past 32 MB of transcript, or with no
readable regular file (a FIFO is never opened), nothing is pending and the hook is silent.
The rest of the path (watcher, supersede token, CS-4 answer) is unchanged. Tests:
`test_cs10` (transcript fixtures with the measured row shapes, each silent case with a
control that writes; a 21 MB transcript, the cap, lines split between blocks with
accents); live: `tests/e2e_herdr_needs_you.py --only cs10` (`cs10-hook`, `cs10-control`,
`cs10-new`, `cs10-answered`); proof in
`docs/proof/pergunta-do-cepa-aparece-no-herdr-CS-10.live.txt`.

### no-background-build.py (PreToolUse, matchers `Bash` and `Monitor`; also `Stop`)

Owner: `common/hooks/`. Scoped to `cepa-until` runs only (`CEPA_RUN`
env var set; outside that mode, backgrounding a build is the right move
and the hook is a no-op). Under `claude -p` (what `cepa-until` uses per
queue item), there is no next turn to be woken up by a background job's
completion notification: a build sent to the background is never
collected, the item rots `in_progress`, and the next window finds an
orphaned reservation. Blocks a build/test command from backgrounding via
either `run_in_background: true` or shell-level detachment (trailing `&`,
`nohup`, `disown`, `setsid`) outside quotes, and blocks polling it back via
the `Monitor` tool. The `Stop` registration catches a session that ends
mid-build.

Exception since 2026-09-27: a build that declares its own end
(`...; echo EXIT=$? >> <file>`) may go to the background, because a build
longer than 10 minutes has no foreground option (the Bash tool moves it to
the background anyway). The turn must then wait for that file in the
foreground with a loop that exits on its own before the 10-minute cap
(`for i in $(seq 27); do grep -q EXIT= <file> && break; sleep 20; done
# espera-ok`), repeated until `EXIT=` shows up (a full 10-minute wait is
itself moved to the background), and `Stop` is blocked while the file
lacks `EXIT=`. Measured the same day
on claude 2.1.283: `claude -p` kills background tasks when the turn ends
whatever `CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS` says (0, unset or 120000),
and an armed `Monitor` does not keep the turn alive.

### reforma-gate.py (PreToolUse, matchers `Bash` and `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`. Blocks editing an EXTERNAL test while the
"Reforma" work mode is active (`docs/modos-de-trabalho.md`). Reforma's exit
condition has three parts (declared budget exhausted, build green, no
external test edited), and the third is the only one this hook can check
mechanically, so it's the one enforced.

### modo-escrita-gate.py (PreToolUse, matchers `Bash` and `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`. Each session mode (set via `session-mode.py`) only
writes what it PRODUCES: a mode announced in prose was routinely ignored
under pressure; this closes that gap mechanically instead of re-teaching it
every session.

### merge-truth-gate.py (PreToolUse, matchers `Bash` and `mcp__.*(transitionJiraIssue|jira_transition_issue)`)

Owner: `common/hooks/`. Blocks a card's forward transition while its code
sits unmerged. The Implementation Summary is written the moment the work
is done, necessarily before the merge exists, so it says "pending merge"
and nobody revisits it; a 2026-08-01 board review found six cards closed
this way. Recomputes merge state instead of trusting the comment.

### summary-nulls-gate.py (PreToolUse, matcher `mcp__.*(addCommentToJiraIssue|jira_add_comment)`)

Owner: `common/hooks/`. Blocks posting an Implementation Summary that
omits the explicit-null fields ("new debt introduced: none", "release
needed: no") instead of stating them outright: the structural teeth of
the "explicit nulls" discipline (imported from the Ariad method).

### bounce-reason-gate.py (PreToolUse, matcher `mcp__.*(addCommentToJiraIssue|jira_add_comment)`)

Owner: `common/hooks/`. Sibling of `summary-nulls-gate.py`, one seam
later: blocks bouncing a card back from Review without a structured
reason, so the next session doesn't have to re-derive WHY from the diff.

### bitbucket-decision-lock.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`. Only `bitbucket-expert` decides a pull request's
fate (approve, merge, decline, request changes); this hook is the same
"one decider" invariant `review-gate` enforces, applied to Bitbucket
instead of a direct `git push`/merge.

### jira-write-lock.py (PreToolUse, matcher `Bash`)

Owner: `common/hooks/`. Only `board-flow:atlassian-expert` writes to Jira
via the `twg` CLI. Via MCP the "one agent writes Jira" rule holds through
the `tools:` frontmatter allowlist (only `atlassian-expert` has the
write-scoped Jira MCP tools); the CLI path has no such allowlist, so this
hook is the CLI's equivalent gate.

### jira-create-fields-gate.py (PreToolUse, matcher `Bash` and `mcp__.*(createJiraIssue|jira_create_issue|jira_batch_create_issues)`)

Owner: `common/hooks/`. A new Jira card must carry the `required_fields`
declared in the project's `board-flow.yaml` (e.g. Team, Módulo do
sistema); Jira itself doesn't enforce a per-project required-field list,
so this hook does.

### handoff-seeds-gate.py (PreToolUse, matcher `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`. Blocks writing a discovery handoff that omits the
forward-carrying fields (validation seeds, etc.), the fields exploration
routinely drops at the seam into delivery.

### decision-altitude-gate.py (PreToolUse, matcher `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`. Blocks a `### Decision:` block whose `**Altitude:**`
field isn't one of `strategic` / `tactical` / `implementation`, the field
that routes the decision to the right reviewer at `/common:debrief` time
(owner for strategic, lead for tactical, `--all`-only for implementation).

### spec-readiness-gate.py (PreToolUse, matcher `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `common/hooks/`. Blocks a specification declaring itself
build-ready (`Status: ready`) while some success criterion still has no
surface + red test: the failure mode is the `/common:spec` interrogation
ending from agent fatigue rather than actual readiness. Epics (`docs/epics/*.md`
or a document opening with `# Epic:`, written by `/common:epic`) get their own
sieve: `Status: ready` is blocked until every cycle of the value ladder fills
"Script", "Effect on screen" and "Effect in backend", the invariants list has at
least one item, the "Decided without asking" section exists and no open
question is left.

### ui-proof-verdict-guard.py (PreToolUse, matcher `Write`)

Owner: `common/hooks/`. Sibling of `build-hex/hooks/proof-verdict-guard.py`,
one altitude up: parses the `ui-proof-reviewer`'s `flows` schema (written
to `docs/proof/ui-<slug>.yaml`) and blocks a declared `verdict: proven`
that the recorded flow statuses don't support.

### reflexao-gate.py (PreToolUse, matcher `Write`)

Owner: `common/hooks/`. Integrity gate for the "Reflexão" report, sibling
of `ui-proof-verdict-guard.py`: the verdict is a value recalculated from
the report's own content, not an opinion the agent writes, and is blocked
when it doesn't match. Reflexão's exit condition is "no finding without a
destination," checked mechanically here.

### editorial-lint.py (PostToolUse, matcher `Edit\|Write\|MultiEdit`)

Owner: `common/hooks/`. Opt-in per-project lint for pt-BR editorial style
(zero em dash, not sounding LinkedIn-ish, niche-specific hashtags), rules
that were being re-taught every session and still getting violated.

### session-mode.py (UserPromptSubmit)

Owner: `common/hooks/`. Injects the active work mode (set via `cepa
--mode <x>`, stored in `.claude/session-mode`) into context every turn:
a session-long STATE, distinct from a routine (a task that ends). Full
design: `docs/modos-de-trabalho.md`.

It also injects the session intent (`.claude/session-intent`, written only by
`cepa-intent`), capped at two lines, in one of three states: no intent yet
(only when a mode is set, i.e. the session came from `cepa`): the session's
first three prompts plus the request to propose and record one; intent recorded
by ANOTHER session: the date and "continuo ou abro nova?" instead of showing it
as current (answered by `cepa-intent continue` or `write --reason`); and
the normal state: purpose, step N/M, how many turns the cursor has sat there,
and the next step. Silent about intent inside a `cepa-until` round
(`CEPA_RUN`), where the intent is the `plan.yaml` item. Design:
`docs/estrategia-intencao-da-sessao.md`.

### session-routine-guard.py (UserPromptSubmit)

Owner: `common/hooks/`. Refuses, at the start, a conversational routine
handed to `/common:session`. That command's own rule is "no questions
between launch and report," and a routine that isn't ready to run
straight through breaks it.

### report-style-lint.py (UserPromptSubmit and Stop)

Owner: `common/hooks/`. Measures the turn's final report against the
`plain-report` skill's format (2 plain-language sentences, explicit
default recommendation, technical detail last), added after the user
reported having to read reports more than once to understand them.
Since 2026-10-15 it also blocks a report whose `For you:` announces
something pending while the final list is "Nothing pending." or has no numbered
item (`pra-voce-sem-lista`), and a "Você ..." list item that carries no command,
file path or "Done when" line (`tarefa-sem-passo`), after the owner's
"O que, afinal, que eu tenho que fazer?" feedback of 2026-10-14.
Since 2026-12-21 it also blocks, in a turn that changed something, a sentence
that says a run is in progress now ("o seu `cepa until` ...", "há um run
rodando") when no run record of the repo is alive by the single liveness rule
of `_state.runs` (`run-citada-sem-registro`, feedback `fb-20261124-2`).

### proof-verdict-guard.py (PreToolUse, matcher `Edit\|Write\|MultiEdit\|NotebookEdit`)

Owner: `build-hex/hooks/`. Reads the `.claude/proof/<KEY>.yaml` /
`docs/proof/<KEY>.yaml` the `proof-reviewer` is about to write, recomputes
the verdict mechanically from the level statuses, and blocks the write
when a declared `verdict: proven` contradicts a level marked `skipped` /
`assumed` / `survived` / `gap` (or an `l4_adversarial_input` with
findings), the same integrity gap `ui-proof-verdict-guard.py` closes for
UI proofs, one topology down. An `l4_adversarial_input.status: waived` stands
only when every finding has an `id`, a `destination` and an owner-signed
`achado-decidido` waiver whose `escopo` is that id; a `findings` whose every
finding is already signed is blocked so the owner is not asked again
(`tests/test_proof_l4_owner_decision.py`). A `proven` with `proof_level: none`
is blocked unless the diff `base_commit..head_commit` recorded in the file, as
git reads it in the artifact's tree, is made only of plain markdown; a diff that
is empty or cannot be computed blocks too (`tests/test_proof_level_guard.py`).
Under any verdict, a `proof_level` other than `none` or `full` is blocked. Upper
case is accepted, a YAML null or empty value counts as `none`, and a file
without the field is judged as one with `full`. In a file that cannot be read as
YAML only a plain-word value is recognised as unknown; odd forms are refused
only under `proven`.
Each `proof_verdict` telemetry event it writes carries `level` (`none` or
`full`; no field means `full`); the field is left out when the value is not one
of the two or cannot be read. The event of an accepted write whose verdict is
exactly `unproven` (any case) also carries `reasons`, the file's
`unproven_reasons` list as written (same order, repeats kept), which
`cepa metrics` counts. Refused writes, other verdicts and `ui-*` files carry no
`reasons`, and `unproven_reason_text` never goes to the ledger.
A refused file never reaches disk, so the hook keeps a copy of it, byte for byte,
in `refused-proofs/` under the telemetry folder, and the event of the refusal
names the copy in `refused_file` (null when saving failed; the refusal stands).
Files refused by `ui-proof-verdict-guard.py` are not kept
(`tests/test_proof_refused_file_kept.py`).

### no-direct-main.py (PreToolUse, matcher `Bash`)

Owner: `review-gate/hooks/`. THE FENCE: blocks a direct `git merge` /
`git push` to the protected branch in a repo that opted into `review-gate`
(a `review-gate.yaml` at root), redirecting to the PR flow
(`/review-gate:open`, `/review-gate:merge`) instead. Silent (self-scoped
exit 0) in repos without that config.

### push-nudge.py (PostToolUse, matcher `Bash`)

Owner: `review-gate/hooks/`. THE NUDGE, never a block: after a feature-branch
push, suggests `/review-gate:open` ("lexical proposes, model disposes,"
same discretion pattern as `session-subject.py`).

## Hook ordering when multiple match

CC fires hooks in the order they appear in `plugin.json`. When multiple
plugins each register hooks on the same event + matcher, **all of them
fire**. Order across plugins is unspecified.

Practical implication: every hook that returns exit 2 on the same call
short-circuits the rest. The strictest verdict wins.

This was the bug behind the multi-plugin path-lock collision (commit
`0284825`). Every path-lock fires on every gated tool call; without
prefix scoping, plugin A would block plugin B's agents. Fix: each hook
exits 0 early when the calling agent isn't from its plugin.

## Debugging hooks

### Verbose CC debug mode

```sh
claude --debug
```

Hooks print stderr; messages surface in the debug log.

### Hook-specific debug logs

`build-hex/hooks/path-lock.py` has a `CEPA_HEX_PATHLOCK_DEBUG` env var:

```sh
export CEPA_HEX_PATHLOCK_DEBUG=1
# Re-run the operation. Log lands at /tmp/hex-pathlock-debug.log.
```

Each entry: payload top-level keys, identity fields probed,
env-agent vars, resolved agent name, tool, file path.

Useful when CC version changes (the `agent_type` payload field might
move; debug log shows what's actually arriving).

`docs-topology/hooks/path-lock.py` has the equivalent
`CEPA_DOCS_PATHLOCK_DEBUG` (log at `/tmp/docs-pathlock-debug.log` by default,
overridable via `CEPA_DOCS_PATHLOCK_DEBUG_LOG`). `build-team`, `discovery`,
`design`, and `marketing` ship no debug env var today; if you need one
there, mirror `CEPA_HEX_PATHLOCK_DEBUG`'s pattern rather than inventing a new
shape.

### Adding your own debug print

Insert `print(payload, file=sys.stderr)` at the top of `main()` and
re-run. The payload goes to CC's debug output.

### Hook didn't fire

Three common causes:

1. **Plugin disabled.** `claude plugin list` should show enabled.
2. **Cache stale.** Edited the hook source but CC is using the cached
   copy. Run `bin/install.sh --clean`.
3. **Matcher mismatch.** The `"matcher"` field in `plugin.json`'s hook
   declaration uses a regex against `tool_name`. Common matchers:
   `Edit|Write|MultiEdit|NotebookEdit`, `Bash`, `Task`. Typo
   silently skips the hook.

### Hook fires but is wrong

```sh
CEPA_HEX_PATHLOCK_DEBUG=1 claude --debug
```

Then read `/tmp/hex-pathlock-debug.log`. If `resolved_agent` is wrong,
check `detect_agent`'s fallback list — CC might be using a different
payload field in your version.

## Adding a new hook

See [`extending.md`](extending.md). Short version:

1. Write `<plugin>/hooks/<name>.py` (make executable: `chmod +x`).
2. Register in `<plugin>/.claude-plugin/plugin.json` under `hooks.<event>`:

   ```json
   {
     "hooks": {
       "PreToolUse": [
         {
           "matcher": "Bash",
           "hooks": [
             { "type": "command", "command": "python3 \"${CLAUDE_PLUGIN_ROOT}/hooks/<name>.py\"" }
           ]
         }
       ]
     }
   }
   ```

3. `bin/install.sh --clean` (refreshes cache).
4. Test in a fresh CC session in a host project.

## Memory of past gotchas

These are documented in `cc_plugin_quirks` memory and in
[`cc-quirks.md`](cc-quirks.md). Read those before adding a new hook —
the failure modes are predictable.
