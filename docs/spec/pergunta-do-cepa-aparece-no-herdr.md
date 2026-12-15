# Especificação: a Cepa question shows the agent as "Needs you" in the Herdr desktop app

**Status:** ready-to-build
**Aberta em:** 2026-12-11    **Fechada em:** 2026-12-11
**Fontes lidas:** docs/spec/land-reporta-ao-herdr.md, common/bin/cepa-run (`read_line`, `herdr_blocked`, `hc_answered`, `_decide_reporting`, `ask_auto_land`, `ask_preferences`, `ask_at_launch`, arming at `_herdr_armed = True`), ~/.claude/settings.json (hooks), ~/.claude/hooks/herdr-agent-state.sh, ~/.config/herdr-app/AGENTS.md, ~/.config/herdr-app/herdr.d.ts, ~/.config/herdr-app/mods/agents/main.js, `hc get t33 --json` (live status of this session's terminal)

## Como chegamos aqui
"Notificar o Herdr sempre que o Cepa fizer uma pergunta para que o agente apareça no Herdr como blocked." (owner, 2026-12-11, opening `/common:spec`)

## Problema
When a Cepa session stops to ask the owner something, the Herdr Agents panel does not always put it under "Needs you", so the owner does not notice the session is waiting on them. Two cases measured on 2026-12-11: an interactive session whose turn ends with questions written in the text shows "Done", like a session that simply finished; and the launch questions of `cepa run` (the owner's example: "pre-authorization … merge into `main` and push without asking? [y/N]") leave the row without "Needs you".

## Escopo
### Entra
- Interactive Claude Code session: when a turn ends with a pending question written in the text, the session goes to "Needs you". A pending question is (a) a "Decisões e próximos passos" section with at least one numbered item, or (b) a last line ending in "?".
- `cepa run` launch questions (the preferences, the pending items asked at launch, and the pre-authorization of the automatic land) put the run under "Needs you" while they wait.
- Guards for what already works: the option box (`AskUserQuestion`), `cepa run decide`, and the mid-run and end-of-run questions keep showing "Needs you".
### Não entra
- The `herdr` command-line multiplexer (`herdr pane report-agent`): the owner works in the desktop app.
- Claude Code's own permission prompts: they belong to Claude Code, not to Cepa.
- The `claude -p` children of a run: they never ask the owner, and their turn ending must not touch the run's row.
- Changing the Agents panel itself (`~/.config/herdr-app/mods/agents/main.js`).

## Estado e migração
Nada in files: the status is an escape sequence written to the terminal (OSC 7501). A new hook runs on Claude Code's end of turn (`Stop`), registered by the `common` plugin; no record, queue or spec format changes.

## Critérios de sucesso

In every criterion "the terminal" is a terminal of the Herdr desktop app (`HC_TERMINAL_ID` set) and "status" is the OSC 7501 state read with `hc get <terminal> --json` (field `status.state`), or, in an automated test, the last OSC 7501 sequence in the bytes written to a pseudo-terminal with `HC_TERMINAL_ID` set.

### CS-1: An interactive turn that ends with a "Decisões e próximos passos" section with numbered items leaves the session under "Needs you"
**Surface:** cli
**Red test:** an interactive Claude Code session in the terminal ends a turn whose last message has `### Decisões e próximos passos` followed by `1. Mato X? Recomendo sim…`; after the turn ends, `hc get` reports `state=blocked` with the first question in `msg`. Today it reports `done`.

### CS-2: An interactive turn whose last line ends in "?" leaves the session under "Needs you"
**Surface:** cli
**Red test:** same as CS-1 with a last message whose last non-empty line is `Topo essa regra?` and no "Decisões" section; `hc get` reports `state=blocked`. Today it reports `done`.

### CS-3: A turn without a pending question keeps Claude Code's own "Done"
**Surface:** cli
**Red test:** a turn ending with `### Decisões e próximos passos` followed by `Nada pendente.`, and a turn with no question at all, both end with `hc get` reporting `done` and no OSC 7501 written by the hook. Passes today; goes red if the hook marks every end of turn.

### CS-4: The owner's answer takes the session out of "Needs you"
**Surface:** cli
**Red test:** after CS-1, the owner sends the next prompt and `hc get` reports `state=working`. Looking at the tab without answering keeps `blocked`.

### CS-5: The end of a turn of a `claude -p` child of a run writes nothing
**Surface:** cli
**Red test:** the hook run with the final message of CS-1 and `CEPA_RUN` set (or stdin not a terminal, or no `HC_TERMINAL_ID`) writes no OSC 7501 byte. Passes today (the hook does not exist); goes red if the hook fires inside a run and puts the run's row under "Needs you".

### CS-6: The launch questions of `cepa run` put the run under "Needs you"
**Surface:** cli
**Red test:** `cepa run <queue>` in the terminal, with a preference to ask, a pending item asked at launch and the automatic-land pre-authorization, writes `state=blocked:kind=question:app=cepa-until` before each of the three prompts, and `state=working` once the last answer is in and the run starts. Today none of the three prompts is preceded by OSC 7501.

### CS-7: The questions that already report keep reporting
**Surface:** cli
**Red test:** the existing tests stay green: `cepa run decide` (`tests/test_cepa_until_decide.py`, `state=blocked:kind=question` per question) and the end-of-run question of an armed run (`tests/test_cepa_until.py:1881`). A guard, green today.

### CS-8: Where nobody looks at a Herdr terminal, the launch questions write nothing
**Surface:** cli
**Red test:** the CS-6 launch with stdout piped, and in a pseudo-terminal without `HC_TERMINAL_ID`, has no OSC 7501 in its output. Green today; goes red if the launch reporting ignores the tty rule.

### CS-9: A question wins over a background shell still running
**Surface:** cli
**Red test:** a turn that ends with the CS-1 message while a `run_in_background` shell is still alive ends with `hc get` reporting `state=blocked`, not `working` with `1 shell still running`. Today it reports `working`.

### CS-10: An unanswered question stays under "Needs you" after the background shell ends
**Surface:** cli
**Red test:** a turn ends with the CS-1 message while a `run_in_background` shell is alive, and `hc get` reports `state=blocked` (CS-9). When the shell ends, Claude Code opens a turn by itself whose message carries no question; after that turn ends, with no answer from the owner, `hc get` still reports `state=blocked` with the same question in `msg`. Today it reports `done`. An answer typed by the owner still takes the row out (CS-4).

## Perguntas em aberto
- [x] Which Cepa questions put the session under "Needs you"? — The option box (`AskUserQuestion`), the report that ends with pending questions ("Decisões e próximos passos"), the questions of `cepa run decide`, and the launch question of the automatic land (owner, 2026-12-11).
- [x] In which sessions? — Interactive Claude Code sessions and the unattended run (`cepa run`) (owner, 2026-12-11, against the recommendation of interactive only).
- [x] Does "Needs you" go away when the owner only looks at the tab? — No: it stays until the owner answers (owner, 2026-12-11).

- [x] How does the session know a report ends with a question? — A `Stop` hook reads the last message: a "Decisões e próximos passos" section with at least one numbered item, or a last line ending in "?" (owner, 2026-12-11; examples given: the `cepa run decide` card and the launch "pre-authorization" prompt, plus "falta ainda o caso de quando a pergunta vem a partir de um `cepa run`").
- [x] Has `cepa run decide` been seen outside "Needs you"? — No, `decide` shows "Needs you"; a question asked inside a `cepa run` is not remembered showing it (owner, 2026-12-11). The code confirms the launch questions as the gap (CS-6); mid-run and end-of-run already report (CS-7).
- [x] When a turn ends with a question but a background shell is still running (Claude Code then shows "working, 1 shell still running"), does the question win and put the session under "Needs you"? — Yes (owner, 2026-12-11).
- [x] Run the R1 experiment (throwaway `Stop` hook in this worktree's `.claude/settings.local.json`)? — Yes (owner, 2026-12-11).

## Decided without asking
- The hook writes `app=claude-code`, the same app Claude Code reports, so the row keeps its identity and only the state changes. Vete aqui se discordar. · mantida em 2026-12-11
- The `msg` of the blocked status is the first pending question, cut to one line (same `_hc_b64` rule as `cepa run`). Vete aqui se discordar. · mantida em 2026-12-11
- The hook writes nothing outside a Herdr desktop terminal (`HC_TERMINAL_ID` unset), inside a run (`CEPA_RUN` set) or in a subagent (`agent_id` in the hook input). Vete aqui se discordar. · mantida em 2026-12-11
- A "?" inside the text (not on the last line) does not count: only the last non-empty line, to keep rhetorical questions in the middle of a report from raising the row. Vete aqui se discordar. · mantida em 2026-12-11
- "Ends in ?" is literal (CS-2): after the "?" only blanks and closing Markdown emphasis (`*`, `_`) are ignored. `(Topo?)`, `"Topo?"`, `Topo? :)`, a link, `~~Topo?~~`, an emoji or `<br>` after the "?" (more examples of the same literal rule), an invisible character after the "?" or a fullwidth "？" stay under "Done"; a URL, a lone "?" or an indented line that ends in "?" goes to "Needs you". Vete aqui se discordar. · mantida em 2026-12-13
- A last line inside a code block does not count (CS-2). Only fences of three backticks are recognised, each such line opening or closing the block; `~~~` fences and the length of the fence are not looked at, so a line ending in "?" left inside one of those can raise the row. Vete aqui se discordar. · mantida em 2026-12-14
- The `Stop` hook does not write the status itself (R1): it starts a detached process that reads `hc get <terminal>` until the state is `done` (at most 5 s, every 0.2 s) and only then writes `blocked`. If within that time the state becomes `working` for another reason than a background shell (the owner already answered), it writes nothing. A background shell is recognised by `working` with `msg` ending in "still running" (CS-9). Vete aqui se discordar. · mantida em 2026-12-11
- CS-4: every Stop hook that is a real turn of the terminal (past the `HC_TERMINAL_ID`, `CEPA_RUN` and `agent_id` guards), with or without a question, leaves a token file under the temp dir, and a watcher stops when the token is no longer its own. This replaces the literal "if the state becomes `working` it writes nothing" for the case measured on 2026-12-12: an answer typed during the Stop hooks of the question's turn makes Claude Code write no `done` between the two turns and the `working` the watcher reads is also its own start state, so only the next turn's Stop can tell. If the token cannot be stored the watcher runs as before. Two gaps stay open and are not claimed closed: the few milliseconds between reading `done` and writing, and an answering turn interrupted with Esc (no Stop hook). Vete aqui se discordar.
- CS-5: "stdin not a terminal" is read from the stdin of the Claude Code process that owns the turn, not from the hook's own stdin (always the payload pipe): `CLAUDE_PID` (exported to hooks) plus `lsof -a -p <pid> -d 0 -Ftn`; a name starting with `/dev/tty` or `/dev/pts/` is a terminal, anything else (`/dev/null`, a pipe, a socket) is not and the hook writes nothing and leaves no token. Unknown (no `CLAUDE_PID`, no `lsof`, an error, no name) means go on, so CS-1 never depends on `lsof`. A `claude -p` typed by hand in a terminal, with the terminal as its stdin, is not covered: it looks like a session and the hook acts. Vete aqui se discordar.
- CS-9: the shell is recognised by the exact text "still running" at the very end of `msg` while the state is `working` (trailing blanks ignored): "2 shells still running" counts; "STILL RUNNING", "Still running", "still running." (full stop), "still  running" (two spaces), "still running tests", the words in the middle, a missing, empty, blank or non-text `msg`, and any state other than `working` do not. Vete aqui se discordar. · mantida em 2026-12-14
- CS-9: a question that is a last line ending in "?" (CS-2) wins over the shell the same way as the numbered one. A turn with no question and a shell alive is left as `working`: no `herdr-core` call, nothing written. The first half follows from the owner's answer of 2026-12-11 above ("does the question win? Yes"), given for any question. Vete aqui se discordar.
- CS-9: when the shell ends, Claude Code opens a turn by itself and writes `done` at its end (measured 2026-12-13); the hook is not involved in that turn, so if its message carries no question the row goes from `blocked` to `done` with the question still unanswered. CS-9 stops at the shell; CS-10 covers that follow-up turn. Vete aqui se discordar. · mantida em 2026-12-14
- CS-10: when the turn Claude Code opens by itself brings a NEW question, the newest one is shown; the old one is kept only when that turn brings none. The same holds for a chain of such turns. The owner did not answer; this is the pre-read default. Vete aqui se discordar.
- CS-10: what counts as the owner acting, which ends the pending question: any human row (typed, queued, an accepted suggestion), a queued prompt of human or unknown origin that arrived in the middle of a turn, and the answer to the option box. A user row the hook cannot recognise (an interruption, a row from an older Claude Code with no `origin`, an unknown origin kind) also counts as the owner acting, so no notice is raised: a missed notice is cheaper than a false one over an answer the hook cannot see. Vete aqui se discordar.
- CS-10: a turn opened by a subagent hand-back or by another session (`origin.kind` `peer`) is treated like the end of the shell: the question is kept through it. Vete aqui se discordar.
- CS-10: a `!` command and a local command such as `/model` typed by the owner count as the owner acting because they are user rows with no `origin` (unrecognised rows, see the previous entry), not because they are human rows; slash commands that open a turn (`<command-message>`) do have origin human. They do not answer the question, yet the notice is not raised after them. Vete aqui se discordar.
- CS-10: the hook reads at most 32 MB of the transcript, from the end; a question further back than that is not found and nothing is raised. The reading is linear (blocks from the end) because the hook holds the end of the turn. Vete aqui se discordar.
- CS-10: a corrupt transcript. (a) A row that parses as JSON but is malformed (`message` a string instead of an object) in a user or assistant row that the walk meets before the question makes the walk give up: nothing is pending and the notice is lost, never a false one. A malformed row older than the question is never reached. (b) A line with an invalid UTF-8 byte outside a JSON string does not parse and is skipped; when it is the question's own line the question is not found (a byte inside a string is repaired and the line still reads). So a corrupt transcript can cost a notice. It cannot always avoid a false one: when the skipped line is the OWNER'S answer, or the plain text that ended the previous turn, the walk goes on to the older question and raises it, over an answer the hook could not read. That is a known limit, accepted because Claude Code does not write such lines. Vete aqui se discordar.
- The decisions heading is accepted in the two forms the report format has had: "Decisions and next steps" (since 2026-10-23, what `plain-report` asks for today) and "Decisões e próximos passos". Found on 2026-12-13: with only the Portuguese one, 0 of 18 real reports of a session raised the notice. A test reads the heading from the `plain-report` template, so a new rename turns the suite red. Vete aqui se discordar. · mantida em 2026-12-14
- CS-6: the run goes back to `working` with `<queue>: starting` when EACH launch question ends, not only after the last one, and also when nobody answered in time or the owner pressed Ctrl+C on it (the launch goes on without that answer, and the pre-read can take minutes). The card's follow-up "Anything to add" is a question too and reports like the others. A `--all` run uses the label `all`. Vete aqui se discordar.
- CS-6: a launch that ends before the first item (nothing to do, the run branch could not be created, an exception, Ctrl+C outside a question) drops the status and the title. A SIGTERM while a launch question waits does not: typed in a shell, the row stays under "Needs you" with the old question until the next program in that terminal writes a status (measured 2026-12-12; `cepa run decide` installs no SIGTERM handler either, read in the code). Vete aqui se discordar.
- Between the last launch answer and the first item, the run reports `working` with the title `<queue>: starting`. Vete aqui se discordar. · mantida em 2026-12-11

## What already works (measured 2026-12-11)
- The option box: Claude Code itself writes OSC 7501 `state=blocked` (app `claude-code`, msg `answer: <question>`) while `AskUserQuestion` waits, and `working` when the owner answers. Recorded with `hc get t33 --json` every second: `06:57:34 blocked | answer: Que tipo de pergunta…`, `07:01:34 working`.
- `cepa run decide`, the mid-run questions and the end-of-run questions: `read_line` calls `herdr_blocked`, which writes `state=blocked:kind=question` when the run is armed or inside `decide`.
- Gap found by reading the code: the launch questions (`ask_preferences`, `ask_at_launch`/`ask_at_launch_all`, `ask_auto_land`, called around line 9159-9188 of `common/bin/cepa-run`) run before `_herdr_armed = True` (line 9390), so `herdr_blocked` returns without writing.

## Riscos e o que ficou de fora desta especificação
- R1 (risky assumption), measured 2026-12-11 with a throwaway `Stop` hook in `.claude/settings.local.json` (removed after the test):
  - Write inside the hook: written at 07:32:45.18, `hc get` read `done` 0.3 s, 1 s, 3 s and 10 s later; the owner saw the row under Idle. A direct `printf … > /dev/ttys020` from a shell showed `blocked` at once, so the write reaches herdr-core: Claude Code writes its own `done` after the `Stop` hooks run.
  - Write from a detached process 1 s later (R1b): written at 07:34:16, `hc get` read `blocked | R1b test: waiting for your answer` at +0.3 s, +2 s, +5 s and +20 s; the owner saw the row under "Needs you" (screenshot, 2026-12-11), and the next prompt brought it back to `working`.
  - Consequence for the design: the hook cannot write the status itself; it hands the write to a detached process that writes after Claude Code's `done`.
- R2: the detached write races with Claude Code. A fixed 1 s wait worked once on this machine; a slower `done` would still overwrite it, and an owner who answers within that second would be put back under "Needs you". The "Decided without asking" rule below (write only after reading `done`, never over the owner's `working`) is the answer; its proof is CS-1 run against the real app, not a unit test.
- The Agents panel itself cannot be read by the agent: verification goes through the `status` field of `hc get <terminal> --json`, not through the drawn panel.
