# The next major version of Cepa: one document for the discussion

**Status:** draft for discussion, nothing here is decided unless it says so · **Date:** 2026-12-29

**Decided by the owner on 2026-12-29:**

1. The major version is a milestone for the whole of Cepa. Each plugin keeps its own version number.
2. Cepa must work with more than one harness (the program that runs the agent): Claude Code, Codex and Pi. This replaces the position of 2026-11-12, which listed support for several agent tools under "what not to copy". Section 5.1 covers it. **Pi comes first**, by the owner's priority, then Codex.
3. **The conductor is in this version.** This reverses the order of 2026-12-24, which gave it no date.
4. **Cepa on any harness can use any model that harness offers.** No plan or vendor is assumed.
5. **The queue `test-selection-by-impact` is held** until `cepa run` is split.
6. **Nothing starts yet.** First, everything that will and will not be done is defined.
7. **Architecture: canonical model, core, one driver per harness, shared tests.** Claude Code becomes a driver like the others (section 5.1).
8. **Work tracking leaves the core**, behind a small interface (section 5.2).
9. **The bench runs first; the version ends with Pi and the conductor, and Codex is the next minor version; a growth lock holds during the migration** (section 5.3).
10. **The feature inventory uses the format of section 5.4**, and `common` is renamed `cepa`, as already built in the rename.
11. Only decisions that are irreversible, costly or a matter of preference become questions. `~/.claude/CLAUDE.md` was corrected the same day.
12. **The feature inventory is written (2026-12-30):** 72 sheets in `docs/features/`, indexed in `docs/features/README.md` by `bin/features-index.py`. Proposed destination: 54 keep, 10 cut, 8 later. **The owner approved the ten cuts on 2026-12-30:** `maestro` (already decided), `autonomous-mode`, `session-routine`, `context-fork`, `decision-debrief`, `editorial-lint`, `prompt-coverage`, `dor-and-hotspots`, `jira-drain` and `repeat-loop-budget`. Each had no measured use in the 30 days to 2026-12-30. A repository tag taken before the deletion is the way back.
13. **Parallel work belongs to the conductor (2026-12-30).** The idea behind `maestro` holds: independent items can run at the same time, and none of the 49 client runs in the 30 days to 2026-12-30 had to wait for the 5-hour usage cap, so there is room for it. The plugin is still deleted. Running independent items in parallel is part of the conductor's scope (phase 5): between queues or repositories, and between the proof of one item and the build of the next. Items of one queue depend on each other and stay in order.
14. **A command recomputes use and benefit per feature (2026-12-30).** It is part of the measurement bench. Each sheet in `docs/features/` declares how to measure (which event counts as use, which as benefit), the command writes a dated table, and the sheet points to it. Numbers typed into a sheet by hand go stale within weeks. **Built on 2027-01-01:** `bin/features-usage.py` (section 5.4).
15. **The scope is closed and phase 1 has a queue (2026-12-30).** The owner confirmed the 15 destinations that were still proposals: 13 keep, 2 later (`e2e-cycle` and `investigate`). Phase 1 of section 5.3 is the queue `proxima-versao-fase-1`, 18 items. The items still open in the running queues stay in those queues.

**What this is.** Since August, Cepa was reviewed or redesigned in four separate rounds. Each left its own document, and some later decisions cancel earlier ones. This document puts the four together, says what still holds, checks what was built, and proposes a scope for the next major version.

**How to read it.** Sections 1 to 4 are the record. Sections 5 and 6 are my proposal. Section 7 lists the questions still open.

## 1. The four rounds in one page

| Round | Question the owner asked | Answer it reached | What happened next |
|---|---|---|---|
| 1. 2026-08-17 | How strong is Cepa against the frontier, and what would improve it? | Verification is excellent. Prompts are too long, a small task pays for the full pipeline, and nothing measures whether a change to Cepa helps. | The four urgent fixes were built. The measurement was started and never used to compare anything. |
| 2. 2026-10-07 and 08 | Propose a deep refactoring that takes Cepa to the next level. | The owner had become the scheduler between cards, modes and sessions. Work should be declared as an Epic, delivered in cycles that can be demonstrated, and driven by a conductor (a program that opens the sessions by itself). | Cycle 1 of 4 was built. The owner parked the Epic on 2026-12-18. |
| 3. 2026-11-23 and 24 | Review every command for clarity, simplicity and consistency. | One word named several things, and one thing had several names. New names for commands, flags, variables and all 12 plugins. | Built. The plugin names are still on a branch. |
| 4. 2026-12-24 | Is Cepa's contribution real or an illusion? | The proof gate is real. The value of the whole is unproven. Shrink to the verification kernel, delete what is frozen, measure before adding. | Mostly not started. |

Two terms used everywhere below:

- **Proof gate:** an independent agent, `proof-reviewer`, breaks each changed behaviour on purpose and requires a test to fail. A hook (a script Claude Code runs around an agent action, able to refuse it) computes the verdict.
- **Verification kernel:** the green-build lock, the proof gate, the completion auditor (ties each acceptance criterion to a test), the UI proof, and the write locks.

## 2. What the rounds agree on

These points survived every round that touched them, so I treat them as settled.

1. **Verification is what Cepa is for.** Round 1 called it ahead of the public frontier. Round 2 left it untouched. Round 4 found it to be the one part with field data: 224 of 656 client items were sent back at least once (224 / 656 = 34%).
2. **Locks work better than instructions.** Whatever a hook or a script can decide should not be left to a prompt.
3. **Nobody knows whether a change to Cepa improves anything.** Raised in August, repeated in October, and still true in December.
4. **Cepa takes too much of the owner's attention.** 19.5% of sessions in October (181 / 927). On 2026-12-24 the December share was 27% (420 / 1,566).
5. **Too many questions reach the owner.** In October, "1. sim" and "1. sim 2. sim" appeared 205 times in 911 messages. On 2026-12-23 the owner said they were answering yes to everything because they had lost the thread.

## 3. Where the rounds contradict each other

| Subject | Earlier position | Later position | What holds today |
|---|---|---|---|
| Order of work | October: scorecard, Epic, conductor, then pruning | December: prune first, conductor has no date | Prune first, and the conductor is in this version (2026-12-29). |
| `maestro`, the plugin that runs several sessions in parallel | October: reuse its parts in the conductor, retire it later | December: delete it, a repository tag is the way back | December. Deleted on 2026-12-30, the tag is `before-maestro-removal`. |
| The team of leads and workers in `build-hex` | August: merge or drop some roles | December: measure the whole team against a short one before touching it | December. No role was merged. |
| New features in `cepa run`, the command that works through a queue unattended | October: grow it into the conductor | December: fixes only, until the first measurement exists | The conductor is in, as a separate program. `cepa run` itself still takes only fixes. In practice it keeps growing (section 4). |
| Plugin versions | November: each plugin keeps its own version | 2026-12-29: one milestone for the whole of Cepa | Both. The milestone has one name and each plugin keeps its number. |
| Other agent tools | November: do not copy multi-tool support. December: one primary harness | 2026-12-29: Claude Code, Codex and Pi | The decision of 2026-12-29. |

One goal was never revoked: **the owner should be able to step away.** Round 4 questioned the cost of the route, not the destination.

## 4. What was promised and what exists

Checked on 2026-12-29 in the repository, unless the row says otherwise.

| Round | Commitment | State |
|---|---|---|
| 1 | Close the hole that let an agent write through `python3 -c` | Done |
| 1 | Limit on repeated loops, one source for the copied locks, warning when the installed version is old | Done |
| 1 | Token accounting | Done, the event log records token use |
| 1 | A cached map of each repository, to save rediscovery | Not found in `common`, `build-hex` or `board-flow` |
| 1 | A lighter pipeline for small tasks | Not found as a general router. The queue `proof-proportional-to-risk` does it for the proof step only: 10 items done, 5 pending. |
| 1 | An evaluation suite with 8 to 12 tasks | 3 tasks, no before-and-after comparison |
| 2 | Epic document, value ladder, chained sessions, scorecard | Done (cycle 1, 6 of 6) |
| 2 | Conductor | Not started. Back in scope on 2026-12-29 |
| 2 | Closed questions only for what is irreversible, costly or a matter of preference | Approved on 2026-10-08. The rule reached `~/.claude/CLAUDE.md` only on 2026-12-29. |
| 2 | Plugin version in every telemetry event | Not found in `common/hooks/_telemetry.py` |
| 3 | New names for commands, flags and variables (10 of 15 items) | On `main` |
| 3 | New names for the 12 plugins and their folders (5 of 15 items) | Built on `session/reforma-de-nomes`, not on `main`. The queue on `main` already says done. |
| 3 | A command that repeats the naming review | Specified, not built |
| 4 | Delete `maestro` | Done on 2026-12-30, tag `before-maestro-removal` |
| 4 | Review the questions `cepa run` asks the owner (3,385 lines on 2026-12-24) | Pending |
| 4 | Measurement bench: 30 delivered items rebuilt with `build-hex`, with `build-solo` and with no Cepa | Specified, not built |
| 4 | Correct the README sentence on the 51 refused proofs | Pending |
| 4 | Keep the file the hook refuses | Done on 2026-12-31 |

**The code kept growing while the plan said shrink.**

| File | 2026-10-08 | 2026-12-29 | Growth |
|---|---|---|---|
| `cepa run` (was `cepa-until`) | 3,352 lines | 13,123 lines | 3.9 times |
| `cepa queue` (was `cepa-plan`) | 2,989 lines | 10,839 lines | 3.6 times |
| Both | 6,341 lines | 23,962 lines | 3.8 times |

On 2026-12-24 `cepa run` had 12,450 lines and a target of no growth. It gained 673 lines since (13,123 - 12,450). The work behind it, building in batches to save time, was started on 2026-12-23, one day before the target was set. Round 4 looked closely at `cepa run` and did not examine `cepa queue`.

**What is running now.** The session `chain-1224-0801` is executing five queues that cut delivery time. Two are complete (`full-build-per-batch`, `unproven-reasons-reach-the-builder`), `proof-proportional-to-risk` has 10 of 15 items done, `mechanical-mutation-before-the-agent` has 10 of 15 and is running, and `test-selection-by-impact` has not started.

## 5. Proposed scope

**In one sentence:** the next major version makes Cepa smaller, frees it from Claude Code, gives it one consistent set of names, asks the owner less, and proves what it is worth.

It has two large additions: working on more than one harness, starting with Pi, and the conductor.

| Order | Block | What the owner sees at the end | Why in this position |
|---|---|---|---|
| 1 | **Finish what is running** | The five queues above are closed or explicitly cut | The rename changes 796 files, and its specification forbids landing it while a run is open |
| 2 | **Delete** | `maestro` is gone. A list of the remaining frozen pieces (`cepa dor`, `cepa hotspots`) and of the hooks that only repeat refusals, each kept or deleted | Less to rename, split and measure |
| 3 | **One set of names** | Every command starts with `cepa`, and the 12 plugins (11 without `maestro`) have the new names on `main` | This breaks what people type and what other repositories have configured, which is what makes the version a major one |
| 4 | **Fewer and better questions** | A run ends with only the questions that need a person. The rest is decided and recorded | The largest part of `cepa run` (27% on 2026-12-24) and the most repeated complaint |
| 5 | **Split the two large files and separate the core from the harness** | `cepa run` and `cepa queue` become modules with tests of their own. Everything that knows Claude Code sits in one adapter | After block 4, so that code about to be deleted is not reorganized first. The split and the separation touch the same code, so they are one job |
| 6 | **Pi** | A real queue runs unattended in Pi, from start to proof, and the owner can spend a day there | The owner's priority. Its first two stages (`docs/pi-migration.md`, section 5) do not depend on block 5 and can start right after block 1 |
| 7 | **Conductor** | One cycle of an Epic goes from approved plan to demonstration, calling the owner twice | It opens sessions, so it needs the launcher that block 6 builds |
| 8 | **Measure** | A table comparing `build-hex`, `build-solo` and no Cepa on the same 30 items | It decides the future of the team of leads and workers |
| 9 | **Codex** | The same shared tests pass on a third harness | By then the separation has been tested by a harness that is very different from Claude Code |

One small correction can enter at any time: the README sentence. A second one, keeping the file the hook refuses, was done on 2026-12-31, before block 8, where the proof gate is the judge.

### 5.1 Working with Claude Code, Codex and Pi

**How tied Cepa is today** (counted on 2026-12-29, outside `tests/` and `docs/`):

| What | Count |
|---|---|
| Hook commands registered in Claude Code's format | 75, of which 51 run before a tool call |
| Hook files that read Claude Code's call format (`tool_name`, `tool_input`) | 48 of 92 |
| Files that mention the `.claude/` folder | 170 of 351 |
| Files that use the variable `CLAUDE_PLUGIN_ROOT` | 43 |
| Agents written in Claude Code's format | 55 |

`cepa run` also starts `claude -p` directly and reads its output format to detect usage limits and session ends.

**The full analysis for Pi is in `docs/pi-migration.md`:** 24 gaps, the trials, the order, and which pieces go first.

**What the other two offer.** Read from the official documentation on 2026-12-29. Most of the Codex column comes from an automatic summary of long pages, so each row must be confirmed by a real run.

| Cepa needs | Codex (0.167.0 installed) | Pi (1.8.0 installed) |
|---|---|---|
| Refuse a call before it runs | Yes. Same event names as Claude Code, and exit code 2 also refuses | Yes. Tested on 2026-12-29: an unchanged Python hook refused a command through a small bridge |
| Stop the agent from finishing too early | Yes, the `Stop` event can send it back to work | Yes. Tested on 2026-12-29 |
| Know which subagent is calling, for the write locks | Documented when a subagent starts and stops. Not confirmed for each tool call | No built-in subagents |
| Limit the tools of each agent | No allowlist per agent | Allowlist per process (`--tools`) |
| Skills | Yes, `SKILL.md` | Yes, `SKILL.md` |
| Package it all | Plugins that can bundle hooks. Codex sets `CLAUDE_PLUGIN_ROOT` for compatibility and local marketplaces read `.claude-plugin/marketplace.json` | Packages with extensions, skills and prompts |
| Run unattended | `codex exec`, with JSON output and resume. Whether hooks run there is not stated | `pi -p`, with JSON output. Extensions run there |
| Instruction file | `AGENTS.md` | `AGENTS.md` and `CLAUDE.md`, but not the files they import with `@` |

Two warnings. Codex skips a hook until the user has trusted it, and calls hooks "a useful guardrail, not a complete enforcement boundary". A lock that is silently off is worse than no lock, so Cepa must detect that state and refuse to run.

**Proposed design.**

1. **A core that knows no harness.** The queue, the runner, the gates and the verdicts receive plain facts ("this agent wants to write this file") and answer allow, refuse or continue.
2. **One thin adapter per harness.** It translates events into those facts, installs the package, starts an unattended session and reads its output.
3. **Independent reviewers run as separate processes.** Today `proof-reviewer` and `completion-auditor` are subagents, which Pi does not have. Started by the runner as their own session, they work the same way in all three, and each process can have its own write limits.
4. **A shared test suite for adapters.** The same scenarios, such as "a red build refuses the commit" and "a worker cannot write outside its folder", run against each harness. A harness is supported when it passes, not when it installs.

**What the first version promises.** On Pi: the pieces marked First and Second in `docs/pi-migration.md`, section 6. On Codex: the verification kernel, the queue and `cepa run`.

**What to check before the Codex specification:** whether Codex runs hooks under `codex exec`, and whether a tool call says which subagent made it. The same questions for Pi were answered by the trial of 2026-12-29.

**An extra gain.** A model reviewing its own vendor's work tends to share its mistakes. With three harnesses, one can build and another can prove. It is a possibility to test in the bench, not a promise.

**The cost.** Three harnesses change on their own schedules, and Cepa has one maintainer. That works against the target of spending less time on Cepa, which is why Codex comes last and with a narrow promise.

**The layer in the middle (proposal, 2026-12-29).** The owner's aim is a Cepa that belongs to no harness, not a Cepa for Pi. Four parts:

| Part | Contents | Knows the harness? |
|---|---|---|
| Canonical model | Commands, agents, skills and rules in Cepa's own format: what each one does, which capabilities it needs ("read", "write in this folder", "call a reviewer"), which model profile | No |
| Core | Gates, verdicts, run control. Receives facts, answers allow, refuse or continue | No |
| Driver, one per harness | Generates the harness's native files from the canonical model, translates events, starts sessions, reads results | Yes, and it is the only one |
| Shared tests | The same scenarios against every driver | No |

Claude Code gets a driver like the others. A driver also declares what its harness cannot do, and the core refuses to start when a required capability is missing.

`cepa-pi` had a separate core too (a check forbids harness names in it), but 5,003 of its 6,947 lines (72%) sit in the Pi adapter, including the control of the build and review flow, which should be in the core. It is a reference, not the base.

### 5.2 Should Beans replace the Cepa queue?

Beans (https://github.com/henriquebastos/beans) is a small task list for agents by Henrique Bastos, version 0.7.0, last changed on 2026-09-02. I read its code and did not run it.

**As a full replacement, no.** Beans answers "which task is free?". The Cepa queue also answers "why is this one next?", "is it really done?" and "what does the owner have to decide?", and those answers feed the gates and the runner.

| Need | Cepa queue | Beans |
|---|---|---|
| Order | The list order, with a required reason per item | A priority from 0 to 4 |
| Done | Requires a commit, a clean tree and evidence, and records refusals | Changes the status, with an optional reason |
| Waiting for the owner | Closed question, with what a yes and a no trigger | Does not exist |
| Two sessions taking the same item | The claim records session, process and machine, so a dead one is recognised | The claim reads and then writes in two steps with no lock, so both could take it |
| Item names | Free, so a Jira key works | Generated by Beans. An external key fits only in a reference field |
| History | A text file reviewed in git | A database outside git, with an exported journal |
| Source | Specification, Epic, Jira or by hand | By hand |

Beans would replace the storage, which is the small part. The rules would have to be written again around it. It would not help with Pi either, because `cepa queue` is already a command-line program that any harness can call.

**The problem behind the question is real:** the queue has 10,839 lines. Block 5 splits it, and Beans is a good reference for the result: a small storage part, separate from the rules, with a short command surface. Beans would be worth another look if the queue one day has to live outside a git repository.

**Open question raised by the owner on 2026-12-29: should a harness track work at all?** The comparison above assumed that it should. The queue mixes two jobs:

| Job | Examples | Proposed home |
|---|---|---|
| Tracking work | What exists, order, reason, dependencies, status, board synchronisation | Outside the core, behind a small interface: Jira, Beans or a plain file |
| Controlling execution | Who is building the item now, commit, proof, refusal to close without evidence, questions raised by the run | Core |

The interface would need four operations: list what is ready, take an item, report the outcome, add an item. With this cut, Beans is no longer a replacement for the queue but one possible tracker. Neither is decided.

### 5.3 Final review of the strategy (2026-12-29)

The owner asked for a last check against the goals (leaner, more objective, efficient, fast, multi-harness), the proven benefit and the recurring complaints.

**What holds.** Verification as the product, the core with drivers, tracking outside the core, reviewers as separate processes, Pi first.

**What the data adds.**

| Fact | Source | Consequence |
|---|---|---|
| The team of leads and workers in `build-hex` takes 41% of the tokens, and nobody has measured whether it beats `build-solo` | `docs/spec/bancada-de-medicao.md` | Measure before porting 14 agents |
| The runner gets the most feedback: 51 of the 158 records that name a target (32%), from October to December. It is also the owner's main way of using Cepa, so the count shows where attention goes, not that it is the worst piece | `~/.claude/cepa-feedback` (`cepa-until` 40 + `cepa-run` 11) | The question review and the split come before anything is built on top of it |
| Refusals recorded in November and December come from few families: write locks 8,113, build gate 1,171, idle waiting 825, background builds 245, Maven 97 | `~/.claude/cepa-telemetry` | `common` registers 60 hooks. Count refusals per hook, then port only those that refuse something |
| "Fixes only" failed twice as an instruction: the freeze of August and the no-growth target of 2026-12-24 | Sections 4 here and 2 of `docs/pi-migration.md` | A test that fails when the two large files grow |

**Proposed changes.**

1. **The bench moves up.** It is built right after the running queues close and runs on Claude Code while the layer is specified. Its result decides whether the canonical model carries the full team or a short one.
2. **The version ends when Pi and the conductor work.** Codex becomes the next minor version. The shared tests are written for three drivers from the start, so Codex stays cheap.
3. **Standards before generators.** Skills and commands are written once as strict `SKILL.md`, which Claude Code, Pi and Codex all read. Instructions go in `AGENTS.md`. Cepa's own format exists only for roles and rules, where no standard exists.
4. **One entry point for the gates.** A driver makes one call per event, and the core runs every check inside it. Today a shell command starts 20 Python processes (0.68 s in sequence).
5. **A growth lock during the migration** (approved on 2026-12-29). A test holds a line ceiling for `cepa run` plus `cepa queue`. Something new enters only if something of the same size leaves, and each time the total falls the ceiling falls with it. The 44 items already open in queues on 2026-12-29 (32 without the held `test-selection-by-impact`) may still enter: the ceiling is raised once per item, by the size that item adds, and no new item gets that exception. The lock is `tests/test_line_ceiling.py`, which holds the ceiling, the ledger of changes and the list of items that may raise it.
6. **The attention target is reset.** 20% of sessions by February 2027 does not fit a migration. A new target is set when the scope is approved.

**Order, if approved** (replaces the table at the top of section 5):

| Phase | Contents | Ends when |
|---|---|---|
| 1. Close | Finish the running queues, delete `maestro`, land the names, build the bench and start it | `main` has one set of names and the bench is running |
| 2. Cut | Review of questions, hooks counted and pruned, bench result applied to the team | A run ends with only the questions that need a person |
| 3. Layer | Core with one entry point, canonical model, tracker interface, Claude Code driver. The two large files are split here | Cepa passes the shared tests on Claude Code through its driver |
| 4. Pi | Driver, independent proof, `cepa run`, daily use | A real queue runs unattended in Pi |
| 5. Conductor | Built once, on the core | One Epic cycle goes from plan to demonstration |

**The risk that remains.** Five phases are still a lot for one maintainer, and Cepa's share of sessions will rise before it falls. The cheapest protection is the rule that each phase ends in something visible, so the plan can stop between phases without loss.

### 5.4 Feature inventory (format approved on 2026-12-29)

The owner suggested a detailed inventory of what Cepa does, for later content. The canonical model needs the same list to decide what is kept, so one inventory serves both.

**Unit:** a feature is something a user would notice if it disappeared. It is not a file: several hooks can be one feature.

**Where:** one file per feature in `docs/features/<id>.md`, with a header a script can read and three short texts. A script builds the index table.

```markdown
---
id: proof-gate
name: Proof gate
promise: A change only counts as done after someone tried to break it and a test noticed.
pain: The agent says "done" and the tests pass, but no test would fail if the change were wrong.
group: verification          # verification | unattended run | queue | session | integrations | teams
state: works                 # works | partial | frozen | removed
evidence: 224 of 656 client items were sent back at least once (34%)
evidence_source: docs/strategy-is-cepa-worth-it.md
use_30d: 913 calls to proof-reviewer in the WeGo repositories (2026-12-29)
where_seen: verdict PROVEN / UNPROVEN in docs/proof/<item>.yaml
pieces: [build-hex/agents/proof-reviewer.md, build-hex/hooks/proof-verdict-guard.py]
harness_needs: [independent reviewer, refuse a write]
next_version: keep           # keep | cut | later
measure:
  use: {source: telemetry, event: proof_verdict}
  benefit: {source: telemetry, event: proof_verdict, where: {verdict: [unproven]}}
measured_in: docs/features/usage/2027-01-01.md
---
## How it works
Three steps, in plain words.
## Why it exists
The incident that created it, with date and numbers.
## Content angle
One sentence a reader outside the project would stop for.
```

A sheet with `state: removed` is kept as history of a deleted feature. The paths in its `pieces` are not checked against the tree, and its note names the git tag that holds them.

"Why it exists" is the richest field for content, and much of it is already written: many hooks open with the measured incident that created them.

**How use and benefit are measured.** `bin/features-usage.py [--days 30] [--until YYYY-MM-DD]` reads the `measure` key of every sheet, writes the table `docs/features/usage/<until>.md` and points each sheet's `measured_in` line at the newest table. Run `bin/features-index.py` afterwards, which links that table from the index. It reads local files only, so it costs no model quota. `--dry-run` prints the table and writes nothing.

`use_30d`, `use_source` and `evidence` stay as the dated hand reading made when the sheet was written. The current number is in the table.

`measure` is required and has two sides, `use` (the feature did its work or was invoked) and `benefit` (it caught, avoided or produced something). Each side is either `{not_measured: "<reason>"}`, used when nothing records it, or:

| Key | Meaning |
|---|---|
| `source` | `telemetry` (`~/.claude/cepa-telemetry/events-*.jsonl`, or `CEPA_TELEMETRY_DIR`) or `runs` (`.claude/queues/*/until/*.jsonl` of the directories under `--runs-root`, default `~/coding/wego`) |
| `event` | an event name, or a list of names |
| `where` | optional, field to value, list of values or `{min: N}` (a number at least N, booleans excluded); all fields must match (a list field matches when any element does) |
| `distinct` | optional, counts distinct values of this field per repository instead of events |
| `agent` | in place of `event`, telemetry only: counts distinct sessions in which one of these agents spent tokens |
| `note` | optional, one line of at most 120 characters, appended to the "Counted as" cell to say what the number includes or leaves out. It does not make two sides different |

Only repositories whose name starts with `wego-` are counted, because Cepa's own tests write into the same ledger. The window is the N calendar days ending on `--until`, both ends included (telemetry in UTC, run records in local time). The table shows `0` when the event kind exists and none matched, `not measured` with the reason, and `NEVER RECORDED` when no record of any month has the declared kind, or a field that `where` or `distinct` needs, which usually means a typo or an emitter that never fired. `recorded since` marks a count that covers only part of the window: the date is the first day of the kind or, with `where` or `distinct`, the first day a record of it carried those fields. A missing or empty ledger is an error, and so are run records with none of a `wego-` directory in the window; nothing is written. The script reuses the check of `bin/features-index.py`, so both accept the same `measure`.

**How to fill it:** three features first, to test the format, then the rest by group. The inventory is written in English, like the other documents, and the content made from it in Portuguese.

### What stays out

- Cycles 3 and 4 of the Epic `cepa-em-espiral`. The conductor was its cycle 2.
- New topologies, harnesses other than the three, and anything aimed at gaining outside users beyond what was decided on 2026-11-12.
- The cached repository map and the general pipeline router from August. Both may be good ideas, and both need the bench to show it.

### How we would know it worked

| Number | Reference | Target |
|---|---|---|
| Share of sessions spent in the Cepa repository | 27% in December, to the 24th | 20% or less over February 2027 (set on 2026-12-24) |
| Lines in `cepa run` plus `cepa queue` | 23,962 | To be set after block 4. Splitting the files does not count as a reduction. |
| Real queue items built and proven in Pi, unattended | 0 | To be set with the Pi specification |
| Questions per delivered item that reach the owner | Not measured | Measure before block 4, then set |
| Items proven at the first attempt | 66% on client items (100% - 34%) | Must not fall |

## 6. Other ways to define this version

- **A. Shrink, move to Pi, build the conductor, and measure (section 5).** Consistent with the decisions of 2026-12-29.
- **B. Rename only.** Land the names, call it the major version, and leave the rest for later. Quick, but the version would change the labels and keep every problem in section 2.
- **C. Conductor first, on Claude Code only.** Attacks the October complaint sooner, and creates one more piece to port.
- **D. Start over from the kernel.** This was tried: `~/coding/cepa-pi`, August and September. It works in part, and the current Cepa grew 3.7 times while it was being built. Details in `docs/pi-migration.md`, sections 2 and 3.

I recommend A, using `cepa-pi` as a source of parts.

## 7. Questions still open

None. The inventory was written and its destinations confirmed on 2026-12-30, see decisions 12 and 15.

Decided without asking, veto here:

- The review of questions covers `cepa queue` as well as `cepa run`.
- The order of the Pi stages, with the conductor after `cepa run` works there.
- Section 5.3, changes 3, 4 and 6.
- `build-team`, discovery, design, docs and marketing stay out of this version on Pi (no use in the WeGo repositories in the last 30 days, except 27 calls to `docs` in one repository).

## 8. Sources

| Round | Document |
|---|---|
| 1 | `docs/archive/harness-review-2026-08.md` |
| 2 | `docs/estrategia-cepa-proximo-nivel.md`, `docs/reviews/2026-10-07-painel-cepa-proximo-nivel.md`, `docs/epics/cepa-em-espiral.md` |
| 3 | `docs/spec/reforma-de-nomes-dos-comandos.md`, `docs/spec/revisao-de-comandos.md` |
| 4 | `docs/strategy-is-cepa-worth-it.md`, `docs/reviews/2026-12-24-painel-is-cepa-worth-it.md`, `docs/spec/bancada-de-medicao.md` |

Narrower strategies of the same period, not merged here because they treat one subject each: `docs/estrategia-durabilidade.md` (surviving a crash), `docs/estrategia-loops-longos.md` (using the whole time window), `docs/estrategia-lacunas-ecc.md` (comparison with the ECC plugin), `docs/estrategia-tres-portas-para-spec-e-epic.md` (entry points for specifications), `docs/estrategia-intencao-da-sessao.md` (session intent) and `docs/estrategia-fim-do-cepa-until.md` (the end of a run).

**Codex and Pi (section 5.1):** https://learn.chatgpt.com/docs/hooks, https://developers.openai.com/plugins/build/plugins, https://learn.chatgpt.com/codex/agent-configuration/subagents, https://learn.chatgpt.com/codex/non-interactive-mode, https://learn.chatgpt.com/codex/agent-configuration/agents-md, https://learn.chatgpt.com/codex/build-skills, https://github.com/earendil-works/pi (README and `packages/coding-agent/docs/`), and the `--help` of the installed versions.

**How the line counts were made:** `wc -l` on `common/bin/cepa-run` and `common/bin/cepa-queue` on `main`, and on their predecessors at the last commit of 2026-10-08. The session shares and the 27% come from the documents of rounds 2 and 4 and were not recomputed.
