---
id: evaluation-suite
name: Evaluation of the harness itself (golden tasks and hook replay)
promise: A change to Cepa can be measured, by giving agents past fixes to redo and by replaying recorded calls against the guards before and after.
pain: Nobody can say whether a change to a prompt or a guard made agents finish more tasks, or made a guard refuse more than it should.
group: session
state: partial
evidence: None that a change to Cepa was ever compared with it. The golden tasks have one reference number (2 of 3 tasks passed on 2026-09-27, 1.78 + 1.46 + 1.45 = US$ 4.69 per round) and no second run to compare. Their first run (0 of 3, 2026-08-18) measured the suite's own flaw, not the agents
evidence_source: tests/eval/README.md
use_30d: 0 runs of the golden tasks (the newest result file and the last commit in tests/eval are from September). The replay runs inside the repository's test suite and is not counted
use_source: tests/eval/results/ and git log of tests/eval. It would need an event per evaluation run with the label and the score
measure:
  use: {not_measured: "an evaluation run writes no event"}
  benefit: {not_measured: "no event says what the work produced or prevented"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a table per task (passed or failed, turns, cost, refusals) saved under tests/eval/results/, and for the replay a table of calls, refusals and holes per guard
pieces:
  - tests/eval/run-eval.py
  - tests/eval/tasks/ (3 tasks)
  - tests/eval/results/
  - tests/eval/README.md
  - tests/replay/run.py
  - tests/replay/ (9 scenario files for 3 guards)
  - tests/test_hook_replay.py
harness_needs: [start an unattended session in a throwaway copy of the repository, read its cost and number of turns, run a guard script with a recorded input]
next_version: keep
next_version_note: The measurement bench of the next version is built in tests/eval (30 delivered client items, three configurations, spec in docs/spec/bancada-de-medicao.md). The 3 golden tasks stay beside it.
---
## How it works

1. A golden task is a fix that already happened in this repository. The runner creates a clean copy at the commit before the fix and gives an agent the problem as it was, without the solution.
2. When the agent finishes, the runner brings in the test from the real fix and runs it. The agent never writes its own acceptance test. A second check runs that test with no agent at all and requires it to fail, so a task that already passes measures nothing.
3. The hook replay costs no tokens. Hand-written inputs are fed to the guards (hooks, scripts the harness runs around an agent action, able to refuse it) as they are now and as they were at any earlier commit, and a table shows which decisions changed and which calls that must be refused got through.

## Why it exists

The suite's README starts from the same sentence as the telemetry library: "every improvement was anecdotal". Counting how often a guard refuses does not say whether refusing helped.

The first run, on 2026-08-18, scored 0 of 3 for US$ 8.83 (3.03 + 3.07 + 2.73). The reading was not "the agents cannot do it". The three acceptance tests demanded the exact file name of the original fix, which the problem statement never gave. The suite was measuring the ability to guess the original design. Each task then gained a contract field saying where the check will look. The reference run of 2026-09-27 gave 1 of 3, then 2 of 3 after two more hidden conventions were moved into the contract.

The replay was added on 2026-11-13. On 2026-12-24 the strategy review asked for a larger, permanent bench in the same folder, because three fixes in Cepa's own repository cannot say whether the full team of agents beats a pair.

## Content angle

Our first benchmark of the harness scored zero out of three. The agents were fine. The benchmark was asking them to guess a file name.
