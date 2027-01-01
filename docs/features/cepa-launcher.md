---
id: cepa-launcher
name: One command (`cepa`)
promise: Everything Cepa does from a terminal starts with the same word, and a mistyped subcommand is refused and not sent to the agent as a prompt.
pain: Nineteen separate scripts with hyphenated names to remember, and messages that told the owner to run a form of the command the owner does not type.
group: session
state: works
evidence: None measured. What is known is the owner's request of 2026-11-26 for one form in every message, and that the phrases were then rewritten and a test now scans for the old form
evidence_source: BACKLOG.md, section on cepa <sub> (origin fb-20261126-2), and tests/test_messages_use_cepa_sub.py
use_30d: not measured
use_source: Commands typed in a terminal are not recorded. It would need one event per dispatch with the subcommand name. Sessions opened are recorded (846 session starts in WeGo repositories and worktrees, 2026-11-30 to 2026-12-30) but the record does not say whether cepa or plain claude opened them
measure:
  use: {not_measured: "commands typed in a terminal are not recorded"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: cepa help in the terminal, lines such as "cepa run decide <queue>" in every message Cepa prints, and a refusal with the nearest name after a typo
pieces:
  - common/bin/cepa
  - common/hooks/_clihelp.py
  - docs/cepa-cli.md
  - tests/test_messages_use_cepa_sub.py
  - common/bin/cepa-plan (old name, forwards to cepa queue)
  - common/bin/cepa-until (old name, forwards to cepa run)
harness_needs: [start the harness from a wrapper script, pass a first prompt and a system prompt on the command line]
next_version: keep
next_version_note: The next version makes this the rule (every command starts with cepa, docs/next-major-version.md section 5). The wrapper must learn to start Pi as well as Claude Code.
---
## How it works

1. `cepa` with no subcommand opens an agent session in place of `claude`. What it adds on the way (an isolated copy of the repository when another session is in the same folder, the session mode, the purpose, the check of the installation) is described in other sheets.
2. `cepa <word>` runs the script `cepa-<word>` that sits next to it, when the word matches a script exactly: `cepa run`, `cepa queue`, `cepa doctor`. A flag, a card key or a quoted sentence is still a session.
3. A single word within two typing mistakes of a subcommand (`cepa untl`) is refused with the nearest name. Without this it would open a session whose first message is "untl".
4. `cepa help` lists every subcommand with one line read from the script itself, in one layout shared by all of them. Frozen subcommands come last under their own heading.

## Why it exists

The single entry was added on 2026-11-03 as "a door, not a rename": the hyphenated names kept working. The shared help layout followed on 2026-11-05.

The messages lagged. On 2026-11-26 the owner recorded that Cepa still printed `cepa-run decide <queue>` and asked for one form everywhere. The backlog item counts 63 such phrases in the runner alone. Since 2026-12-22 every phrase printed by a script or a hook uses `cepa <sub>`, and a test scans the scripts, the hooks, the installer, the side panel and the command descriptions so the old form does not come back.

## Content angle

A tool that prints "now run X" teaches its user the name X. If X is not what the user types, every message is a small lie about your own interface.
