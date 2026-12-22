# Cepa

**Agentic engineering you can walk away from.**

A solo agent's most expensive habit is lying about "done": the test it *thinks* passed, the
half of the feature it forgot. Cepa gives Claude Code a team (planner, implementer, reviewer)
and puts mechanical gates around it, so that:

1. **"Done" is a checked fact, not a claim.** The agent cannot commit on a red build, cannot
   send a card to Review without a test for each requirement, and cannot mark its own work
   proven.
2. **The rules are locks, not requests.** They run outside the model. A prompt asks an agent
   to behave. A lock stops it when it doesn't.
3. **So you can step away.** Queue the work, let it run overnight, and come back to a short
   list of yes/no questions instead of a pile of diffs to read.

> *Cepa* (Portuguese): the rootstock, the living strain every vine is grown from. This is
> the strain your software teams are cultured from. *Don't hire a team. Culture one.*

## What Cepa is

Cepa is **a set of plugins for [Claude Code](https://docs.anthropic.com/en/docs/claude-code)**,
Anthropic's coding agent that runs in your terminal. It is not an app, a website or a hosted
service. There is no account and no server. You clone this repo, run one install script
inside your project, and keep using Claude Code as before. What changes is what Claude Code
can do and what it is no longer allowed to do.

A Claude Code plugin is a folder of text files and small scripts. Cepa's plugins contain
four kinds of thing:

| Piece | What it is | Example |
|---|---|---|
| **Agents** | Specialised sub-assistants your session delegates to. Each has one job, a limited set of tools and a list of folders it may write to. | `backend-dev`, `qa-engineer`, `proof-reviewer` |
| **Commands** | Slash commands you type in the session. Each runs a whole routine. | `/common:spec`, `/board-flow:triage` |
| **Hooks** | Scripts Claude Code runs *before* each action the agent takes, which can refuse it. These are the locks. The model cannot talk its way past them. | refusing `git commit` while the build is red |
| **Skills** | Working habits loaded into every agent. | report in plain language, stay in scope |

It also ships a terminal command, `cepa`. It is a launcher you use instead of `claude` (it
declares the session's working mode and isolates parallel sessions from each other), and
`cepa run` works through a queue unattended.

You need Claude Code, a git repository and Python 3. A tracker such as Jira is optional.

For one page that shows how these pieces connect, with diagrams, see
[docs/how-it-fits.md](docs/how-it-fits.md).

## How work is organised

Work has four heights, from largest to smallest. A **session** sits beside them: it is what
does the work.

| Height | What it is | Where it lives | Lasts |
|---|---|---|---|
| **Epic** | A package of work worth a demonstration. Lists the invariants that must never regress and a ladder of cycles. Written by `/common:epic`. | `docs/epics/<name>.md` | Months |
| **cycle** | One rung of the ladder. Closes when its demonstration script runs on screen and in the backend. `/common:queue --from-epic --cycle N` turns it into a queue. | A section of the Epic | Weeks, many sessions |
| **queue** | The ordered list of items for one slice of work, with the reason each item sits where it sits. Written only by `/common:queue`. Read by `/common:next`, `/common:queue-status`, `/common:queue-run` and `cepa run`. | `.claude/queues/<name>/queue.yaml` | Until its last item closes |
| **item** | One line of a queue: `id`, `title`, `why`, `status`, `blocked_by`, `human_pending`, `evidence`. In a repo with Jira its mirror on the board is a **card**. The board keeps the status. The queue keeps the order and the why. | Inside the queue | Hours to days |

The session has two attributes:

- **mode**: what kind of work fits in it (exploration, discovery, construction, ...). It
  decides where the agent may write and what must be true before the session closes. See
  [Work has modes](#work-has-modes).
- **intent**: what this session will do inside its mode, as a purpose, a stopping point and
  one to six **steps**. Stored in `.claude/session-intent` by `cepa intent` and shown by
  `/common:whereami`. An unattended session (`cepa run`) has no intent file: its intent is
  the next item of the queue.

Demands wait in **inboxes** before they get an order: `BACKLOG.md`, the feedback ledger
(`cepa feedback`), `.claude/deviations.md`, GitHub issues and, with Jira, the backlog column.
Nothing runs from an inbox. `/common:queue` turns what is there into items.

The old slash-command names are gone (the commands are now `/common:queue`, `/common:queue-status`,
`/common:modes`); the CLI aliases `cepa intencao` and `cepa modos` are gone too: they are refused with a line naming `cepa intent` and `cepa modes`. The
`parallel-waves` queues of `maestro` are frozen since 2026-10-08 and archived in
`.claude/programs/archive/`.

The full vocabulary, with diagrams of an item's path, is in
[docs/how-it-fits.md](docs/how-it-fits.md#vocabulary).

## Work has modes

Most wasted agent time comes from mixing three different moments: wandering around a
problem, converging on what to build, and building it. Do all three in one session and you
get a half-specified feature, built too early, interrupted every ten minutes by a question
the spec should have answered.

Cepa makes the moment explicit. Every session opens in one **mode** (`cepa --mode <name>`),
and the mode decides where the agent may write and what has to be true before the session
can close.

| Mode | The moment | You come in with | You leave with |
|---|---|---|---|
| **exploration** | Wander. No solution yet. | A pain, in plain words | A strategy note with at least two paths considered and one recommended |
| **discovery** | Converge. | A behaviour you want | Acceptance criteria written at the surface where they will be checked, each with a failing test |
| **design** | Shape it before code exists. | A validated opportunity | Flows, states, visual spec, a prototype |
| **construction** | Make it real. | **A failing test**, written from the criterion by someone who will not implement it | Code and tests, passed by the acceptance and proof gates |
| **refactor** | Reorganise delivered code. | A declared budget: the closed list of what changes | Same external behaviour. Editing an external test is blocked, because that would mean behaviour changed. |
| **reflection** | Look at what exists through one lens. | A slice and a lens | Every finding turned into a card or discarded with a reason |
| **documentation** | Document stable code. | Code that is no longer moving | A doc tree where every "why" cites its source |

Two things follow from this:

- **Construction cannot start on a vague spec.** Its entry ticket is a failing test. That is
  what lets you hand over a large block of work and not be called back halfway to settle
  something that was never decided.
- **A tangent has somewhere to go.** When the agent, in construction mode, spots a refactor
  or an idea, it records it and keeps building. It neither does it now nor loses it.

In exploration and discovery the agent can only write under `docs/`, so "just a quick
prototype" does not leak into a session meant for thinking. Not every mode's exit check is
mechanical yet. [docs/modos-de-trabalho.md](docs/modos-de-trabalho.md) says which are.

## A week with Cepa

The commands below are the ones you would actually type, in the order the work happens.
The full path from idea to delivery is in [docs/workflow.md](docs/workflow.md).

**1. Turn an idea into something buildable.** Open a discovery session and run
`/common:spec`. It interviews you in rounds and writes every answer into a versioned
markdown file. It declares the spec ready only when each success criterion names the surface
where it can be observed (HTTP, CLI, UI) and a failing test for it. It writes no code. For
work that spans several queues, run `/common:epic` instead: it writes an Epic with a ladder
of demonstrable cycles, and each cycle becomes a queue.

**2. Or start from the backlog you already have.** `/board-flow:triage` reads every card in
a column, searches the code and git history for evidence, and sorts the cards: already
built, ready to build, obsolete, needs your decision. Only the last group comes to you, as
questions.

**3. Put the work in order.** `/common:queue` writes the queue to a file in the repo, with
the reason each item sits where it sits. A tracker keeps cards. It does not keep *why this
one is next*. From here on `/common:next` answers "what now?" with one step, never a menu.

**4. Build one item.** `/board-flow:execute PROJ-123` (or `/build-team:plan-build-validate
"<description>"` with no tracker). Your session plans with the planning lead, the
engineering lead splits the work among workers locked to their own folders, the validation
lead tests and security-reviews. The card moves to Review only with a test demonstrating
each requirement.

**5. Prove it.** `/board-flow:prove PROJ-123`. An independent reviewer that did not write
the code breaks each change and re-runs the tests. Proven cards advance. Unproven cards go
back with the gap named. `/board-flow:prove-drain` does the whole Review column.

**6. Go to sleep.** `cepa run my-queue --until 07:00` runs steps 4 and 5 for every item
in the queue, one fresh Claude process per item, until the clock runs out.

**7. Come back.** When the window ends, `cepa run` asks you in the terminal, one thing at
a time: land the run branch? and, for every item that only you can unblock, the closed
question that holds it, with a recommendation. Your answer is applied on the spot. Missed
it? `cepa run decide <queue>/<run>` asks again. `/board-flow:decide` reads what is sitting in Review, drops what is
nobody's decision (Docker was down, a tool was missing), groups the rest by reason and asks
**one yes/no question per group**, with a recommendation. You answer "1 yes, 2 no" and it
applies.

**8. Teach it.** `/common:debrief` walks you through the judgement calls the unattended run
made on its own. Keep, overrule or refine. Your verdicts are stored per agent and bias the
next run.

**9. Close.** `/common:wrap-up`: commit, handoff note for the next session, merge and push,
behind one confirmation.

All commands, grouped by what you are trying to do: [docs/commands.md](docs/commands.md).

## Vibe coding hopes. Cepa locks.

Vibe coding is verification by feel: you accept the output because it looks right. With one
agent you can still read everything. With ten, generation multiplies and your ability to check
does not, so either you become the bottleneck or you stop checking. The second path is where
the hoping starts.

Putting a second model in front of the first does not fix it. A model approving another
model's work is still a probabilistic opinion, with correlated mistakes.

Cepa replaces opinion with observable fact:

- **green-or-revert.** The build exited zero, or it didn't. While it is red, commit and push
  are blocked. [More](docs/green-or-revert.md)
- **acceptance-completeness.** Each requirement has a test that demonstrates it *at the
  surface it was written for* (HTTP, CLI, UI), or the card does not reach Review.
  [More](docs/acceptance-completeness.md)
- **proof gate.** An independent reviewer breaks each change and re-runs the covering test.
  If nothing goes red, the change was not doing anything, and the card bounces back. The
  verdict is computed from what the tests did, not from what the reviewer says.
  [More](docs/proof-gate.md)
- **path-lock.** Each agent can write only inside its own folders. It also cannot edit the
  hooks that lock it.

Cepa does not need you to trust the model. The model proposes, the gate decides. You stay in
the loop as the judge of exceptions: a `NEEDS-HUMAN` verdict means only a person can settle
it, and that is all that reaches you.

### What the gates caught on a real project

A claim like the one above is cheap, so here is what happened when it met real work: one
engineer, one client's product (several backends, a browser extension and web work), 13 Jul
to 21 Dec 2026. A **piece of work** is a tracker card or, since the work moved to queue
files, a queue item; each is counted once, in one total. The proof figures come from the
event log Cepa's own hooks keep (the one `/common:metrics` reads).

First, what happens in proof. The proof reviewer takes the diff of the piece of work. For
each changed behaviour it deliberately breaks the code (flips a condition, removes a line)
and runs the tests that are supposed to cover it. A test must go red. If everything stays
green with the code broken, then either the change does nothing or nothing would notice if
it stopped working. The reviewer records what it broke and what went red, and a hook
computes the verdict from that record.

**644 pieces of work** went through this. What came out:

| What happened | Work items | What it means |
|---|---|---|
| Bounced back at least once | **218 (218/644 = 34%)** | The proof found a gap in work already declared done, typically a change no test would notice. 141 of them were later proven. |
| The reviewer wrote "proven" and the hook refused it | **51 (51/644 = 8%)** | The reviewing agent concluded the work was proven, and the evidence it had recorded itself did not support that. A hook recomputed the verdict and rejected the file. |
| Ended proven | 470 | Every changed behaviour has a test that fails without it, or a waiver the owner signed. |
| Ended handed to the human | 143 | Things only a person can settle, delivered as grouped yes/no questions. |
| Ended unproven | 31 | The last verdict still names a gap. |

The last three rows are the latest verdict of each piece of work: 470 + 143 + 31 = 644.

So what? One piece of work in three was bounced at least once: it had been declared done,
and the proof found a gap in it, typically a change no test would notice breaking. And for
about one in thirteen, the reviewing model wrote "proven" and was refused, because its own
record did not back the word. If your process ends at "the agent says it's done and the
tests pass", nothing in it asks either question.

Here is what got done:

![Work in scope versus work done on one product, 14 August to 21 December 2026](docs/assets/flow.svg)

The tracker board and the queue files of that product. The board was created in July with a
first batch of cards, but development only really started in mid-August, so the chart starts
there (14 Aug) and runs to 21 Dec: 5 done before the start, **676 done** at the end. That is
676 − 5 = 671 pieces of work in 126 days on the axis (130 calendar days minus the 4 cut),
671 / 126 × 7 = about 37 a week, by one engineer. Four days when the engineer was travelling
and nothing ran are cut from the axis and marked; other idle days stay in. "Done" includes
cards that triage found already built. The chart is drawn from dates only
([data](docs/assets/flow-data.csv), [script that builds the data](docs/assets/collect_numbers.py),
[script that draws the chart](docs/assets/make_flow.py)).

## Your attention is the scarce resource

An agent can work for hours. You cannot watch for hours. Every interruption, every report you
have to decode and every decision you make twice is paid from the one budget that does not
scale. Each policy below exists because of what happens without it.

**All questions at the start, in one batch.**
*Without it:* you start a task and leave. Twenty minutes later the agent stops to ask which
branch to use. You answer an hour later, it runs ten more minutes and asks again. A two-hour
job takes the whole day, and you never got to focus on anything else, because you were on
call for a machine.
*In Cepa:* `/common:session` asks everything up front, including what the routine would only
hit halfway, then runs to the end without stopping.

**Decide on your own when it is reversible, and write it down.**
*Without it:* the agent either asks permission for everything, or decides silently and you
find out in production. Both cost you: the first in interruptions, the second in trust.
*In Cepa:* a reversible choice with a clear best option is made and logged with its
rationale. Only what cannot be undone waits for you.

**Reports for someone who was not watching.**
*Without it:* you come back to a wall of text in the agent's own vocabulary ("fixed the
adapter seam, gate is green modulo the flaky IT"). To approve it you have to open the diff
and reconstruct what happened, so you either spend the time you were trying to save or
approve blind.
*In Cepa:* every report opens in plain language, says what is waiting on you, keeps the
technical detail for last, and ends in numbered yes/no questions, each with a recommendation
and the reason in one line.

**One question per group of cards, not one card at a time.**
*Without it:* twenty cards sit in Review. You open each one, read the proof file, work out
why it stopped, and discover that eight of them stopped for the same reason and five because
Docker was down that night.
*In Cepa:* `/board-flow:decide` does that reading, drops what is nobody's decision, and asks
one question per reason.

**One next step, never a menu.**
*Without it:* "what should I do next?" gets you a list of five equal options, which is the
state you were already stuck in.
*In Cepa:* `/common:next` names one step, with the reason it was put first when the queue was
written.

**It learns your answers.**
*Without it:* you explain the same preference every week, to an agent that starts from zero
every session.
*In Cepa:* `/common:debrief` walks you through the judgement calls an unattended run made.
You answer keep, overrule or refine. The verdict is stored in that agent's expertise file,
which follows you across projects. Today's answer is one less question tomorrow.

## Run it with nobody awake

```sh
~/cepa/common/bin/cepa run my-queue --for 12h   # or --until 07:00; --dry-run shows the plan
```

`cepa run` is a terminal command, not a slash command (alias `cepa`). It runs the queue
written by `/common:queue` for a **time window**, and it starts **a new Claude Code session
for every item**.

That last part is the design, not a detail. A long session degrades before it ends. By the
fifth task the context window is full of the first four: files that have since changed,
errors already fixed, decisions that belonged to another card. The agent starts reasoning
from stale material, the automatic summarising that kicks in when the window fills throws
away detail it needed, and every new message pays again for all that history. People
describe it as the agent "getting dumber" through the afternoon.

Starting fresh per item removes the cause. Each item begins with an empty window holding
only its own card, its spec and the code as it is now. Nothing carries over in the
conversation. What has to carry over lives on disk, where it can be checked: the queue, the
outcome of each item, the proof files, the handoff note. A full context window also stops
being a failure. It is just the normal end of one subprocess, and the supervisor launches the
next.

The rest is about not wasting the night: it cuts between items and never in the middle of
one, stops after 3 failures in a row, and when the account's 5-hour usage cap hits it sleeps
until the reset and resumes the same item. The gates are what make this safe to leave alone.

It does not end with a count. It ends with questions: land the run branch, and one closed
question per item that only you can unblock, answered right there in the terminal.

Two things to know before you use it: it runs with `--dangerously-skip-permissions` by
default (turn that off with `--with-permissions`), and it needs a queue on disk.
[More](docs/cepa-until.md)

## You have been here before

| The pain | In Cepa |
|---|---|
| Context runs out in the middle of a task | Automatic handoff per branch. The next session picks it up by itself. |
| "Where was I?" | `/common:next` names one step. `/common:recap` shows asked vs. delivered. |
| Two parallel sessions trample each other | The `cepa` launcher gives each session its own git worktree when needed, with conflict prediction and a guarded merge. |
| The agent says "done" and it isn't | The gates above. |
| The agent edits what it shouldn't | Per-agent, per-folder write lock. |
| You start specifying, jump to coding, then polish docs before the code works | Modes. The session has one purpose and tangents get recorded, not followed. |
| The agent asks something every five minutes | `/common:session`: all questions at the start, then no stops. |
| The agent burns the clock polling in a loop | A hook blocks busy-wait commands. |
| The 5-hour usage cap hits at 3 a.m. | `cepa run` waits for the reset and won't start an item that doesn't fit. |
| An old backlog nobody knows is still valid | `/board-flow:triage` |
| A Review column clogged, waiting for you | `/board-flow:decide` |
| A tangent pollutes the main conversation | `/common:branch` forks it. `/common:return` brings back only the conclusion. |
| The tooling broke and you don't know where | `/common:doctor`, 30 seconds. |
| The tooling annoys you and the complaint gets lost | `/common:feedback`, one global ledger. |

## What you install

Cepa is a set of plugins made specifically for Claude Code. They use its plugin system
(agents, slash commands, hooks, skills) and do nothing outside it. It is split into several
plugins so you install only what your project needs. There are four kinds: the base, teams,
workflows and a panel.

**The base: `common`. Always installed.** It holds what is shared by everything else: the
gates (green-or-revert, acceptance-completeness, UI proof), the hooks, the working habits,
the modes, and the session tooling (`/common:spec`, `queue`, `next`, `session`, `wrap-up`,
handoff, worktrees, `cepa run`).

**A team.** A team is a plugin that ships a group of agents plus the instructions that tell
your Claude Code session how to delegate to them. You do not talk to the agents. You talk to
your session as usual, and it becomes the **orchestrator**: it hands each phase to a
**lead** (an agent that plans and delegates but never writes code), and the lead hands
pieces to **workers** (agents that each do one job and can write only in their own folders).

```mermaid
flowchart LR
  You --> O[Orchestrator: your session]
  O --> P[Plan lead] --> w1[workers]
  O --> B[Build lead] --> w2[workers]
  O --> V[Validate lead] --> w3[workers]
```

Pick **one build team** per project:

| If you're… | Use | Gates on top of `common`'s |
|---|---|---|
| Doing something small and scoped | **`build-solo`**: a dev and a reviewer, no leads | none (the reviewer is read-only) |
| Building a feature, any stack | **`build-team`**: plan, build and validate leads, each with its own workers | folder write locks |
| On a hexagonal-architecture backend | **`build-hex`**: per-task quality loop, E2E specs | folder write locks + **the proof gate on backend code** |

The proof gate described above (break the code, require a red test) is tuned for hexagonal
Java/Quarkus today and ships only with `build-hex`. The UI version of it, which drives
Playwright flows you declare in `docs/ui-proof.yaml`, is in `common` and works with any team.

Three more teams cover the work around the build. They are optional, and each one is the
team behind one of the modes:

| Team | Mode | What it does |
|---|---|---|
| **`discovery`** | discovery | Turns raw signals into validated opportunities and hands engineering a delivery brief |
| **`design`** | design | Turns a feature brief into a build-ready design spec (flows, visual, prototype, critique) |
| **`marketing`** | *(none yet)* | Turns a raw content request into reviewed, grounded commercial prose (brief, copy, brand-style and fact-check gates) |
| **`docs`** | documentation | Sweeps an existing project into a grounded doc tree for onboarding, in five checkpointed phases |

`marketing` has no dedicated session mode yet — drive it with
`/marketing:brief-write-review` directly, or per-column via `board-flow`.

**A workflow.** A workflow plugin ships no builders. It runs a process *around* whichever
team you installed: it decides when the team is called, on what, and what has to be true
before the result moves on. Each one talks to one outside system through a single agent, the
only one allowed to touch that system.

| Workflow | The process it runs | Outside system today |
|---|---|---|
| **`board-flow`** | The life of a work card, from backlog to done. `triage` grooms a column, `execute` reads a card and runs your team's build flow on it, `prove` sends a card in Review through the proof gate, `decide` brings you what is left. The card moves column only when the matching gate passes, and gets an implementation summary. | Jira |
| **`review-gate`** | The way into main. `/review-gate:open` reviews the diff and opens the pull request. `/review-gate:merge` merges only after the proof gate says PROVEN. | Bitbucket |

The tracker and the git host are adapters. The process is the product. Without `board-flow`
the same build, acceptance and proof steps exist, driven from a queue file instead of a
board (`/common:queue`, `/common:queue-run`).

**A panel: `compass`.** It is neither a team nor a workflow. It is a Claude Code mod, built
on the mods API (early access): a read-only panel beside the chat with the Epics, the queues,
the session's intent, the mode and build state, and the latest `cepa run`. `/compass`
reopens it. `bin/install.sh` installs it with the other plugins. Its labels are in
Portuguese.

How the pieces sit together:

```mermaid
flowchart LR
  subgraph conn["workflows (optional)"]
    direction LR
    BF["board-flow: card lifecycle"]
    RG["review-gate: way into main"]
  end
  subgraph teams["teams"]
    direction LR
    DI["discovery"] --> DE["design"] --> BU["build-solo | build-team | build-hex<br/>(pick one)"] --> DO["docs"]
  end
  CO["common (always): gates, hooks, modes, session tooling"]
  conn -.-> teams
  teams --> CO
```

Frozen since 2026-10-08: **`maestro`** plans four or more demands into waves of concurrent
sessions. It never ran end to end, and `cepa run` is absorbing its fork and merge train.
See [docs/maestro.md](docs/maestro.md).

How to choose and combine: [docs/topologies.md](docs/topologies.md).

## Install

```sh
git clone https://github.com/alegomes/cepa.git ~/cepa
cd /path/to/your-project
~/cepa/bin/install.sh --topology=build-team     # or build-solo / build-hex
```

The installer registers the plugins with Claude Code, wires the team into your project's
`CLAUDE.md`, writes the marker files the commands read, and tells you where the `cepa`
command is. Installing plugin by plugin with `/plugin install <name>@cepa`
also works, but leaves that project wiring to you.

→ **[Get started in 10 minutes](docs/getting-started.md)**

## Why a team that proves itself

We are building **a system that builds systems**: a strain you culture into a project that
grows the team that ships it. Compressing planner, implementer and reviewer into one agent
gets you mediocre versions of all three. Cepa packages the three-tier pattern (orchestrator,
leads, workers) so any Claude Code project can *install* a team, and the gates make that
team honest about what it has actually finished.

Edit once here, install in any project, version like normal code.

## Credits

The central insight of this project came out of the working sessions around
[Mirror Mind](https://github.com/mirror-mind-ai/mirror), with Alisson Vale, Henrique Bastos,
Vinicius Teles and Klaus Wuestefeld. The orchestrator, leads and workers pattern comes from
indydev Dan's `lead-agents`.

Book-writing and git-history analysis live in the separate **cepa-labs** marketplace.

---

## Reference

| Document | Read it for |
|---|---|
| **[docs/getting-started.md](docs/getting-started.md)** | Install, pick a topology, run your first command. |
| **[docs/how-it-fits.md](docs/how-it-fits.md)** | How the pieces connect, in five diagrams: layers, a session inside, a card's path, the night, the two terminals. |
| **[docs/workflow.md](docs/workflow.md)** | The path from idea to delivery, step by step. |
| **[docs/topologies.md](docs/topologies.md)** | Choosing between the build teams and composing the rest. |
| **[docs/commands.md](docs/commands.md)** | Every command: first by what you are trying to do, then the full reference by plugin. |
| **[docs/modos-de-trabalho.md](docs/modos-de-trabalho.md)** | The working modes: what each one asks to enter, produces, and needs to close. (Portuguese.) |
| **[docs/cepa-until.md](docs/cepa-until.md)** | Running the queue unattended for a time window. |
| **[docs/execution-plan.md](docs/execution-plan.md)** | The queue on disk: order, the `why` behind it, and the human debt a closed card leaves behind. |
| **[docs/green-or-revert.md](docs/green-or-revert.md)** | The build-state gate that blocks commits while the build is broken. |
| **[docs/acceptance-completeness.md](docs/acceptance-completeness.md)** | The per-card acceptance-evidence gate. |
| **[docs/proof-gate.md](docs/proof-gate.md)** | The change-driven proof gate for the Review column. |
| **[docs/board-flow.md](docs/board-flow.md)** | `board-flow.yaml` schema, `/configure`, Implementation Summary contract. |
| **[docs/autonomous-mode.md](docs/autonomous-mode.md)** | Unattended runs: `/autonomous-start` → checkpoint → `/autonomous-resume` → `/debrief`. |
| **[docs/handoff.md](docs/handoff.md)** | Session handoff: stop and pick up cleanly in a new session. |
| **[docs/maestro.md](docs/maestro.md)** | Multi-session orchestration in waves. Frozen since 2026-10-08. |
| **[docs/harness-ops.md](docs/harness-ops.md)** | Operational updates: the install record, `--rollback`, and what the doctor's `ops` check catches. |
| **[docs/incomprimivel.md](docs/incomprimivel.md)** | What each gate forbids compressing away, and the rule for growing a gate. |
| **[docs/precedencia-de-instrucoes.md](docs/precedencia-de-instrucoes.md)** | The five instruction layers, and the stop-and-surface rule on cross-layer conflict. |
| **[docs/versionamento.md](docs/versionamento.md)** | Which semver level a change bumps, and the "consciously excluded" release note. |
| **[docs/troubleshooting.md](docs/troubleshooting.md)** | Common errors: path-lock, gate-advance, cache staleness, MCP auth. |
| **[docs/internals/](docs/internals/)** | Extending the marketplace: architecture, hooks, path-lock, agent anatomy. |
| **[agents-overview.md](agents-overview.md)** | Per-agent reference: role, delegations, write allowlist, when-to-use. |

