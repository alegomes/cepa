---
id: jira-card-flow
name: Jira card flow
promise: Name a card and the agents take it from To Do to In Review, and the board shows where it is the whole time.
pain: Agents finish the work and the board stays behind. A card sits in To Do while its code is merged, or lands in review with no note of what was done.
group: integrations
state: works
evidence: None that compares work with and without it. What is known is use, below, and that the status of the client's cards is written by the harness and not by hand
evidence_source: no measurement exists; docs/strategy-is-cepa-worth-it.md does not cover the Jira commands
use_30d: 213 sessions in five WeGo repositories called the Jira agent, 2026-11-30 to 2026-12-30. Typed commands are rare (execute 3 times, 6 board-flow commands of 448 typed, 6 / 448 = 1%) because cards are now moved mostly from inside the unattended run
use_source: token_usage events (field por_agente, agent board-flow:atlassian-expert, distinct sessions) and prompt events in ~/.claude/cepa-telemetry, repositories named wego-* only
measure:
  use: {source: telemetry, agent: "board-flow:atlassian-expert"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the card changing column on the Jira board, and a comment on the card with the summary of what was built when it reaches In Review
pieces:
  - board-flow/commands/execute.md
  - board-flow/commands/fix.md
  - board-flow/commands/advance.md
  - board-flow/commands/capture.md
  - board-flow/commands/plan-track-build-validate.md
  - board-flow/commands/configure.md
  - board-flow/agents/atlassian-expert.md
  - board-flow/skills/suggest-capture/SKILL.md
  - docs/board-flow.md
  - <project>/board-flow.yaml (per project, holds the Jira site, project key, status names and required fields)
harness_needs: [run a command file as a slash command, start a subagent with a fixed tool list, call an external command line tool, read a config file in the project]
next_version: keep
next_version_note: Second for Pi, closing stage 4. Tracking leaves the core and sits behind a tracker interface.
---
## How it works

1. A file in each project, `board-flow.yaml`, holds the Jira site, the project key, the names of the columns and the fields every card must carry. The command `/board-flow:configure` fills it by asking, and checks the site against the sites the account can really open.
2. `/board-flow:execute <card>` reads the card, improves the description when it is too thin to build from, moves the card to In Progress and hands the work to the project's team of agents. A card of type Bug goes to the bug flow instead (`/board-flow:fix`).
3. The card reaches In Review only after an agent that did not build it (`completion-auditor`) confirms that each acceptance criterion has a test at the surface the criterion names. The summary of the work goes on the card as a comment.
4. Three smaller entries share the same plumbing. `/board-flow:capture` turns a sentence into a card without doing the work, `/board-flow:advance` moves a card one column in a custom board (the discovery and design teams use it), and `/board-flow:plan-track-build-validate` starts from an idea and creates the Epic and its Stories first.

Every read and write goes through one agent, `atlassian-expert`. It reads the config before each run, and reads the card back after each write to confirm the write landed.

## Why it exists

No recorded incident for the first version. The stated reason is in `docs/board-flow.md`: keep the cards in step with what the agents are doing, so Jira stays the source of truth.

The rules around it do have incidents. On 2026-07-28 the agent invented a Jira site by putting the repository's name in front of `.atlassian.net`. The real site was different, and it had copied the hostname out of the very sentence that forbade guessing. Since then every hostname in the prompts is fictional, a missing site is a refusal and never a request to log in, and no value is derived from the repository name.

A second rule has no date but a clear cause: a dead login returns zero cards and looks exactly like an empty column. The first Jira call of every run is now a probe that the project is visible.

## Content angle

The agent was told not to guess the Jira address, and guessed it by copying the example from the sentence that said "never do this". A negative example that looks plausible reads as a suggestion.
