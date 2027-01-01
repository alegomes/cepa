---
id: no-lost-background-work
name: No background work left behind in an unattended run
promise: Inside an unattended run, an agent cannot send a build to the background or end its turn while something it started is still running.
pain: The agent starts the build in the background, writes "I will wait for the result" and ends. In an unattended run there is no next turn, the process exits with success and the item is half done.
group: verification
state: works
evidence: None after the fact. The two incidents that created it cost 34 of 49 minutes of one run window (34 / 49 = 69%) and 6 h 54 min of an 8 hour window (414 / 480 = 86%). Nothing measures time lost this way since
evidence_source: the opening text of common/hooks/no-background-build.py
use_30d: 18 refusals in the WeGo repositories. 11 were a build sent to the background (7 through the tool option, 4 detached in the shell) in three repositories, and 7 were a turn ending with work still pending, in five repositories. 8 more of the second kind in cepa
use_source: background_build_block and background_pending_stop_block events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30
measure:
  use: {not_measured: "the hook records only what it refuses"}
  benefit: {source: telemetry, event: [background_build_block, background_pending_stop_block, background_monitor_block]}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent is told to run the build in the foreground, or is sent back to collect what it started. The owner sees an item that finishes instead of one that stalls
pieces:
  - common/hooks/no-background-build.py
harness_needs: [know the session is unattended, refuse a shell command before it runs, stop the agent from finishing, read the session record for work still pending]
next_version: keep
next_version_note: Belongs with the unattended run, Pi First. Pi has no cap on how many times an agent is sent back at the end of a turn, so the port needs one.
---
## How it works

1. The lock exists only inside `cepa run`, the unattended runner, which marks every process it starts. In a normal session, a background build is the right thing and nothing is refused.
2. Before a shell command, a hook (a script the harness runs around an agent action, able to refuse it) refuses a build or test sent to the background, whether through the tool's own option or by detaching in the shell. Servers that must stay up beside the work are allowed.
3. It also refuses a watcher that never ends on its own.
4. When the agent tries to end its turn, the same hook reads the session record. If an agent it started has not answered yet, the turn does not end.

## Why it exists

On 2026-08-30, in a 2 hour window on the client's project, two items ended this way (WEGO-2206 after 10 min 50 s, WEGO-1941 after 23 min 46 s). Both exited with code 0, which from outside looks exactly like finished work. They were the only two failures of that window not caused by the account's usage limit.

The agent was following house advice: the lock against idle waiting suggested the background as the alternative. That is correct in a session where a notification wakes the agent up, and a trap in a process that dies when its turn ends.

On 2026-09-03 a run lost 6 h 54 min of 8 hours through a door the first version did not cover. An item armed a watcher that never ends and finished its turn with helpers still running. The process waited, hit a 600 second ceiling and killed itself, and the runner read the leftover state as a reason to stop the whole window.

## Content angle

The advice "do not wait, run it in the background" is right in a conversation and fatal in a batch job, because a batch job has no later in which to come back and look.
