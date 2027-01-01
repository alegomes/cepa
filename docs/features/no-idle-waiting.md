---
id: no-idle-waiting
name: No idle waiting
promise: An agent cannot hold the session in a loop that sleeps and checks whether a file has appeared.
pain: A lead agent hands work to another agent and then polls the disk for ten minutes at a time. In five measured runs this took between 19% and 52% of the clock.
group: verification
state: works
evidence: None after the fact. The measurement that created it, on 2026-08-26, found 155 of 299 minutes of one run spent waiting (155 / 299 = 52%), and 912 minutes over five runs (155 + 146 + 194 + 241 + 176). The same measurement has not been repeated since the lock exists
evidence_source: the opening text of common/hooks/no-busy-wait.py
use_30d: 270 refusals in eight WeGo repositories. 236 were a loop that sleeps and checks (236 / 270 = 87%), 34 a single long sleep (13%). 230 more in cepa
use_source: busy_wait_block events in ~/.claude/cepa-telemetry, 2026-11-30 to 2026-12-30, repositories named wego-* and cepa counted apart
measure:
  use: {not_measured: "apart from monitor passes, the hook records only what it refuses"}
  benefit: {source: telemetry, event: busy_wait_block}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the agent gets a refusal that names the pattern and says what to do instead. The owner sees nothing
pieces:
  - common/hooks/no-busy-wait.py
harness_needs: [refuse a shell command before it runs]
next_version: keep
next_version_note: Everyday lock, Pi First. The third most frequent family of refusals in November and December (825). Pi waits for its child tasks, so the cause may shrink there and the count should be read again.
---
## How it works

1. Before each shell command, a hook (a script the harness runs before an action, able to refuse it) reads the command outside of quoted text.
2. It refuses three shapes: a loop whose body sleeps, a single sleep of 30 seconds or more, and a loop that only repeats (`while true`, or a counter to 200 or more).
3. A short pause and a small loop pass. Waiting for something outside the session, such as a remote deploy, passes when the command carries the marker `# espera-ok`.

## Why it exists

Everyone assumed the Maven build was the slow part. The measurement of 2026-08-26 over five recorded runs said otherwise: the build took 3% to 17% of the clock, and idle waiting took 19% to 52%, nearly all of it in one role, the lead that hands out work. Runs without a lead had zero waiting.

The cause was a silence in the instructions. Handing work to another agent returns at once, not when the work is done, and none of the ten lead prompts said so. With nothing telling it that its turn ends there, the lead watched the disk. One command waited for `/dev/null` to exist. Another, with sleep unavailable, ran `git log` six thousand times as a timer. That is why the hook refuses the effect (holding the session with no work) and not a list of commands.

## Content angle

The slowest thing in a multi-agent run was not the build or the model. It was one agent waiting for another, in a loop, because nobody had told it that it could simply stop.
