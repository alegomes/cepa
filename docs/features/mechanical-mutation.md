---
id: mechanical-mutation
name: Mechanical mutation before the reviewer (`cepa mutate`)
promise: A program breaks each changed line and runs the tests, so the reviewing agent only has to look at the breaks that no test noticed.
pain: The reviewer breaks code by hand, one edit at a time, read, edit, run, undo. That is machine work done by a model, and it is most of the proof time on large items.
group: verification
state: partial
evidence: None yet, and the first numbers do not show a gain. Three runs in the cepa repository on 2026-12-30 made 16 breaks (15 noticed by a test, 1 not) in 2,749 seconds, so 2,749 / 16 = 172 seconds per break, against about 2 minutes per break by hand estimated in the specification
evidence_source: proof_mutation events in ~/.claude/cepa-telemetry (repository cepa) and docs/spec/mechanical-mutation-before-the-agent.md
use_30d: 8 calls in three WeGo repositories, all on 2026-12-30, all with zero breaks made, because the client code is Java and the Java half is not built. 3 calls in cepa
use_source: proof_mutation events in ~/.claude/cepa-telemetry, fields total, killed, survived, not_mutated, seconds
measure:
  use: {source: telemetry, event: proof_mutation}
  benefit: {source: telemetry, event: proof_mutation, where: {survived: {min: 1}}, note: "calls that left at least one surviving break"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: the list of killed and surviving breaks printed by cepa mutate, and docs/proof/<item>.mutants.yaml
pieces:
  - common/bin/cepa-mutate
  - build-hex/agents/proof-reviewer.md
  - docs/spec/mechanical-mutation-before-the-agent.md
  - .claude/queues/mechanical-mutation-before-the-agent/queue.yaml
harness_needs: [throwaway copy of the repository, run the project's tests, stop a command from signalling other processes]
next_version: keep
next_version_note: 13 of 15 criteria are done. The two for Java (through PIT, a mutation tool the client already configures) and a time limit for the first test run are still open, and they are where the client's proof time is.
---
## How it works

1. As its first step, the proof reviewer (the agent that tries to break each change) runs `cepa mutate` on the item.
2. The command takes the changed lines, applies one break at a time in a throwaway copy of the repository, and for each break runs only the tests tied to that file. At most 40 breaks per item, one on each line before any line gets a second. Lines it did not break are listed with the reason.
3. A break that a test noticed counts as proof. The agent handles only the survivors and the lines left over. The full result is saved next to the proof file.

Today it breaks Python only. On a Java repository it lists every line as not broken and the reviewer works by hand as before.

## Why it exists

It was specified on 2026-12-23, from the same measurement that produced the proof level per item. Large items are where the time goes: items over 100 changed lines take 55% of proof time in cepa and 86% in the WeGo repositories (3,594 / 4,175 minutes). Of 317 proof files read, 316 used the manual technique. PIT appeared in 1 of 109 proofs of the client's billing backend, although that project already configures it.

Breaking code mechanically has a price already paid once: on 2026-12-13 a broken shell script ran `kill` on every process of the owner. Every test run of `cepa mutate` goes through `cepa isolate`, a wrapper that stops a command from signalling anything outside itself. No wrapper, no run.

## Content angle

The reviewer agent was doing by hand, at two minutes a go, what mutation tools have done for decades. The first measured runs of the mechanical version were not faster, which is why it is still called partial.
