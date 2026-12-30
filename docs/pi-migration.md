# Moving Cepa to Pi: what works, what is missing, in what order

**Status:** analysis for discussion · **Date:** 2026-12-29 · **Parent document:** `docs/next-major-version.md`

Pi is the owner's first target for the next major version. It is a terminal coding agent, like Claude Code, that is extended with TypeScript files called extensions. This analysis used Pi 1.8.0, the installed version.

Evidence labels: **[ran]** means I executed it on 2026-12-29. **[docs]** means I read it in the documentation installed with Pi. **[code]** means I read it in source code.

## 1. The short answer

1. **The hard part works.** One of today's Python hooks, unchanged, refused a command inside Pi in unattended mode, and Pi was sent back to work when it tried to finish. **[ran]**
2. **A Cepa for Pi already exists.** `~/coding/cepa-pi` has 53 commits, from 2026-08-31 to 2026-09-25, and was not mentioned in any earlier round of this review.
3. **The largest gaps are not the locks.** They are the unattended runner, independent reviewers, and four things that fail in silence (section 4).

## 2. What `cepa-pi` is and what it is worth today

It is a separate TypeScript rewrite: a core that knows no harness (1,944 lines) and a Pi adapter (5,003 lines), with 5,244 lines of tests. It can build a small change, verify it, send it to an independent reviewer, land it, keep a simple queue, prove items, and read from or write to Jira.

I tested a copy and did not change the original.

| Test | Result |
|---|---|
| Its own suite, on the Pi version it was written for (0.84.4) | 150 of 150 pass **[ran]** |
| The same suite on Pi 1.8.0 | 143 pass, 7 fail **[ran]** |
| A real task on Pi 1.8.0: fix a wrong sum, then review it | Failed, and the saved record did not say why **[ran]** |
| The same task after I raised one limit | Fixed, verified and approved by a separate reviewer process, for about US$ 0.002 (0.00122 + 0.00082) **[ran]** |

The limit was the amount of output a child process may print, 50 KB. The failed run passed it at 50,211 bytes. Six of the seven failing tests start a real Pi process with a fake model, and that fake model answers with an error on 1.8.0. I did not find out why. The seventh fails because the doctor accepts only version 0.84.4.

Two behaviours to correct if this code is reused: the change was written in the main checkout, not in a separate worktree, and the run was accepted although the builder had reported itself as blocked (the independent verification passed).

**Why it did not replace Cepa.** The plan of 2026-08-31 froze the current Cepa while the new one caught up. The freeze did not hold. Since that baseline the current repository received 3,068 commits, and its hooks and command-line programs went from 21,193 lines (13,540 + 7,653) to 77,387 (41,224 + 36,163), 3.7 times.

## 3. Which base to build on

> Superseded in part on 2026-12-29: the target is a Cepa with no home harness. See "The layer in the middle" in `docs/next-major-version.md`, section 5.1. The bridge below is only a way to reuse the Python hooks inside the Pi driver.

| Path | What it means | For | Against |
|---|---|---|---|
| **1. Bridge (recommended)** | One Cepa. A Pi extension translates each Pi event into the format the Python hooks already read | Keeps the gates that have field data. A fix reaches both harnesses. Proven in the trial | Pi needs Python installed. The harness-specific code still has to be separated |
| 2. Continue `cepa-pi` | Finish the rewrite and switch once | Cleaner design | Has to catch up with 77,387 lines that keep moving. The same bet already failed once |

With path 1, `cepa-pi` becomes a source of parts: the launcher for isolated child processes, the typed final report of each child, the write-permission rule, the check that keeps harness names out of the core, and the tests for all of them.

## 4. The gaps

Size is relative: S is a contained change, M touches several files, L is a project of its own.

### Gaps that fail in silence (close these first)

| # | Gap | Evidence | What to build | Size |
|---|---|---|---|---|
| 1 | **Project instructions vanish.** Cepa connects a repository through a line such as `@.claude/hex-backend-topology.md` in `CLAUDE.md`. Pi reads `CLAUDE.md` and does not open the file the line points to. `.claude/rules/` is ignored too | **[ran]** | The extension loads the topology and the rules itself | S |
| 2 | **The model can change without warning.** The owner's default, `gpt-5.5`, is no longer in the list of models Pi offers. Pi ran `claude-opus-5-5` and printed no warning | **[ran]** | Always name the model, then compare it with the one that answered | S |
| 3 | **Locks can be off.** An extension that is not installed, or a run started with `--no-extensions`, leaves no lock and no message | **[docs]** | The runner requires a "locks are on" message from the extension before giving it work. The doctor checks the same | S |
| 4 | **Commands and skills can disappear.** 38 of 70 commands, 3 of 55 agents and 4 of 22 skills have a header that a strict YAML reader rejects. Pi does not load a malformed skill | Count **[ran]**, effect **[docs]** | Correct the headers and add a test | S |

### Verification and locks

| # | Gap | Evidence | What to build | Size |
|---|---|---|---|---|
| 5 | **Event translation.** Pi says `bash`, `edit`, `write` with `path` and a list `edits[]`. The hooks expect `Bash`, `Edit`, `file_path`, `old_string`. 48 of 92 hook files read those names | Format **[ran]** | The bridge, with recorded events from both harnesses as tests | M |
| 6 | **Delay.** 20 Cepa hooks look at each shell command in a `build-hex` repository | 0.68 s one after another, 0.10 s together **[ran]** | The bridge runs them at the same time | S |
| 7 | **Stopping too early.** The six end-of-turn hooks read Claude Code's transcript or its final message | Sending back to work **[ran]** | Translate the session record, and cap how many times an agent is sent back, because Pi has no cap of its own | M |
| 8 | **Independent reviewers.** Pi has no built-in subagents. `proof-reviewer`, `completion-auditor` and `ui-proof-reviewer` depend on them | **[docs]**, pattern **[ran]** in `cepa-pi` | Each reviewer is a separate Pi process with its own tools and model | M |
| 9 | **Who is calling.** The write locks ask which agent is writing. 20 hook files read `agent_type`, which Pi does not send | **[docs]** | The launcher gives each child its role, and the bridge adds it to every event | S |
| 10 | **Permissions.** Pi has no approval prompts and no sandbox. Anything the locks do not refuse is executed | **[docs]** | Decide what the runner denies by default. A container is the only real boundary | M |

### The unattended runner and the queue

| # | Gap | Evidence | What to build | Size |
|---|---|---|---|---|
| 11 | **Starting and reading a session.** `cepa run` starts `claude` in at least four places and reads its output format | **[code]** | One launcher per harness. Pi has `-p`, `--mode json`, `--session-id` and `--fork` | L |
| 12 | **Input left open.** `pi -p` waited until my time limit when its input was not closed, and ran normally once it was | **[ran]** | The launcher closes it | S |
| 13 | **Usage limits.** `cepa run` pauses when Claude Code reports the plan is nearly used. In Pi, a Claude model exposes weekly usage to extensions. The ChatGPT login exposed nothing in my test | **[ran]** | An extension records what exists. For ChatGPT, recognise the refusal and wait | M |
| 14 | **Tokens, time and cost.** `cepa tokens` and `cepa clock` read files under `~/.claude/projects` | **[code]** | A reader for Pi's session files, which already carry tokens and cost per answer | M |
| 15 | **Queue.** `cepa queue` is a command-line program and does not depend on the harness, except for the session identity written in each claim | **[code]** | Accept a Pi session as the owner of a claim | S |

### The owner's daily use

| # | Gap | Evidence | What to build | Size |
|---|---|---|---|---|
| 16 | **Command names.** Four file names repeat across plugins (`capture`, `configure`, `plan-build-validate`, `reproduce-fix-verify`), and Pi names a command after its file | **[ran]**, **[docs]** | The extension registers each command with its full name | S |
| 17 | **Command text.** 27 commands use `CLAUDE_PLUGIN_ROOT` and 19 tell the agent to call subagents | **[ran]** | Neutral wording and one variable that both harnesses define | M |
| 18 | **Teams.** Leads that call workers need nested delegation. The Pi example runs up to 8 tasks, 4 at a time, and waits for them, while Cepa's prompts assume the answer arrives later | **[docs]** | Only for `build-hex`, after the reviewers work | L |
| 19 | **Session start and end.** Modes, intent, handoff and the session list use Claude Code events | **[docs]** | Pi has an equivalent for each | M |
| 20 | **Jira and Bitbucket.** Jira already goes through the `twg` program on this machine. Pi also supports MCP (the standard for connecting external tools) | **[docs]** | Five locks recognise Jira by Claude Code's tool names and must recognise the operation | M |
| 21 | **Installing, updating, going back.** Cepa ships as a Claude Code marketplace | **[docs]** | A Pi package from the same repository, and a doctor that knows both | M |
| 22 | **Panels.** `compass` is written for Claude Code's interface | **[code]** | Leave out | - |

### Two that are not code

| # | Gap | What it means |
|---|---|---|
| 23 | **Which account pays for the model** | Pi documents sign-in for the ChatGPT plan. Claude is not in its list of supported subscriptions. The owner's Pi has `pi-cc-patch`, which makes Pi identify itself as Claude Code so that the Claude plan is charged. The owner decided on 2026-12-29 that any model available in the harness can be used, so Cepa assumes no vendor. It should also not depend on this patch: it can stop working at any time and may put the account at risk. I did not check Anthropic's terms |
| 24 | **Pi moves fast** | From 0.84.4 to 1.8.0 in four months, enough to break `cepa-pi`. Fix the supported version and run the shared tests before accepting a new one |

## 5. Order

Each stage ends in something the owner can watch.

1. **Bridge and locks** (gaps 1 to 6, 9, 12). In Pi, a red build refuses the commit, and the doctor says which locks are on.
2. **Independent proof** (7, 8, 10). The same change is refused and then approved in Pi, by a reviewer in another process.
3. **`cepa run` on Pi** (11, 13 to 15, 24). A real queue runs unattended from start to finish.
4. **Daily use** (16, 17, 19 to 21). The owner spends a day in Pi without going back to Claude Code.
5. **`build-hex` and the conductor** (18). One cycle of an Epic goes from plan to demonstration.

The conductor comes last because it opens sessions, and stage 3 is what gives it a launcher that works on more than one harness.

## 6. What goes to Pi

| Piece | What it does for the owner | Pi |
|---|---|---|
| Verification, queue, `cepa run` | Build green, prove, work through a list alone | First |
| Everyday locks | Refuse idle waiting, forgotten builds, direct pushes to `main`, writes outside the allowed folder | First |
| Worktree commands | One isolated copy of the repository per session, opened and merged by command | First |
| Specification interview | Questions until an idea becomes testable criteria | First |
| Intent, handoff, reports | What this session is for, how the next one resumes, how results are told | First |
| Doctor, metrics, tokens, feedback | Say whether Cepa is healthy and what it costs | First |
| `build-solo` | One agent builds, another reviews | First |
| Epic interview and conductor | Large work split into cycles, with sessions opened by the program | Second |
| `build-hex` | Team for the hexagonal backends | Second |
| Session modes | Keep a session on one kind of work | Second, with the conductor |
| Jira (`board-flow`), Bitbucket (`review-gate`) | Move cards, open and merge pull requests | Second |
| `build-team` | Team for web products | Later |
| Discovery, design, docs, marketing | Work that is not code | Later |
| Advisors panel and run reviews | Several critics on one decision | Later |
| `compass` | Side panel inside Claude Code | Stays there |
| `maestro` | Several sessions in parallel | Deleted |

"First" is stages 1 to 4, except Jira and Bitbucket, which close stage 4. "Second" is stage 5 plus those two.

## 7. Not tested

A long unattended run on Pi, `build-hex`, Jira from Pi, the UI proof, behaviour after Pi compacts a long conversation, and what a ChatGPT limit looks like when it is reached.

**Cost and traces of the trials.** Six test sessions used the owner's accounts: two on the Claude login (US$ 0.022 at list price for the main one) and four on the ChatGPT plan. The copy of `cepa-pi` lives in a temporary folder.
