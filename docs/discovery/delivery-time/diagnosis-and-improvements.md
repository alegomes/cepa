# Cutting the delivery time of work items: diagnosis and candidate improvements

**Status:** discovery, revision 1 · **Date:** 2026-12-23 · **Session mode:** discovery
**Branch:** `session/running-time`
**Sources:** `cepa run times` (10 latest runs of the cepa repo and of `wego-faturamento-backend`),
`cepa run times cepa/2026-12-21-1820`, `cepa metrics` (2026-11-23 to 2026-12-23),
`cepa metrics scorecard`.

## 0. Context

A **work item** is one entry of a queue (`.claude/queues/<name>/queue.yaml`). `cepa run` executes
the queue unattended, one item at a time: a fresh `claude -p` session builds the item, then the
supervisor runs the full build (`tests/run-all.sh` in this repo) before the next item starts.

The owner asked, on 2026-12-23, for every way Cepa could deliver items faster, with no current
restriction taken as fixed. The owner decided to specify **all** the improvements below, starting
with M1, M5 and M2.

## 1. Where the time goes

### Findings

| Code | Finding | Arithmetic |
|---|---|---|
| F1 | Item sessions (the agents working on the item) take 68% of a run | 33h37 ÷ 49h30, 10 latest cepa runs, 47 items delivered, 1h03 per item on average |
| F2 | The full build takes 27% of a run | 13h18 ÷ 49h30. 52 builds for 47 items, about 15 min each |
| F3 | Inside the item session, proving costs as much as building | run `cepa/2026-12-21-1820`, 648 min of item sessions: `build-hex:proof-reviewer` 296 min, `build-solo:pair-dev` 282 min, `build-solo:pair-reviewer` 52 min, `common:completion-auditor` 49 min. Agents overlap, so the sum passes 648 |
| F4 | Half of the proof verdicts bounce | cepa repo, 30 days: 194 `unproven` vs 181 `proven`, 194 ÷ 375 = 52% |
| F5 | The run is serial | one item per subprocess, one subprocess at a time |
| F6 | Stuck items eat the window | `wego-faturamento-backend`: 3 of the 10 latest runs delivered zero items, one run spent 10h03 on 1 item, 3h02 per item on average |

Roles named in F3: `proof-reviewer` breaks each changed line and requires a covering test to go
red. `pair-dev` writes the code. `pair-reviewer` reviews it. `completion-auditor` checks each
acceptance criterion against a test at the right surface.

### Other numbers from the same sweep

- Builds red, all repos, since the start: 7771 ÷ 20520 = 37.9%. In the cepa repo, 30 days:
  274 ÷ 485 = 56%. This counts the intentional red of a test written first, so it is not all waste.
- Prompts after the last routine, per session, since the start: 1239 ÷ 105 = 11.8.
- Network wait in the 10 cepa runs: 1h55 (one event).
- Landing: run `cepa/2026-12-21-1820` ended at 09:54 and reached `main` at 12:02, 2h08 later, with
  two side branches merged in between. Runs with no stuck item landed within 3 minutes.

### Not verified

- (Checked on 2026-12-23, while opening the M1 specification.) The `unproven` events of F4 belong
  to real items, but one bounce round rewrites the proof file more than once: 201 events are 129
  rounds, and 118 of 174 items (68%) bounced at least once. The numbers are in the M1 specification.
- How much of an item session is model generation, and how much is the fresh session rediscovering
  the repo (needed by M13 and M14).
- How `docs/spec/planejador-de-lotes-paralelos.md` relates to M8.

## 2. Candidate improvements

### On the proof (F3, F4)

- **M1. Teach the builder with the `unproven` reasons.** Classify the 194 verdicts by reason and
  put the most common ones as a checklist in the `pair-dev` prompt. If the bounce rate falls from
  52% to 25%, about a quarter of the proof rounds disappear.
- **M2. Proof proportional to risk.** A docs-only, test-only or small-diff item gets a light proof.
  The full perturbation proof stays for behavior changes.
- **M3. Mechanical mutation before the agent.** A script breaks the changed lines and runs the
  covering tests. The agent only looks at the survivors.
- **M4. Lean topology for a small item.** Skip `pair-reviewer` and `completion-auditor` when the
  proof already covers the item. Ceiling of the gain: 101 ÷ 648 = 16% of the item session.

### On the build (F2)

- **M5. Full build per batch.** Per item, only the quick check and the affected tests. The whole
  suite every 4 items, with bisection on red. From 52 builds to about 13: close to 10h saved in
  49h30, about 20%.
- **M6. Test selection by impact, and cache.** Map which test file reads which source files, and
  reuse the green of a test whose dependencies did not change.
- **M7. Attack the slowest test files.** The run record already stores which they are.

### On parallelism (F5)

- **M8. Independent items in parallel.** Several worktrees, one item in each, a merge queue at the
  end. The largest multiplier (2 to 3 times), bounded by the account quota and by conflicts.
  Overlaps the conductor of the Epic `cepa-em-espiral`, paused by the owner on 2026-12-18.
- **M9. Prove in parallel with the next item.** While the proof and the build of item N run, item
  N+1 starts. If N bounces, N+1 is redone on top of the fix.
- **M10. Run off the laptop.** Cloud sessions remove the network wait and the one-machine limit.

### On the build session (F1, F6)

- **M11. Red test written when the queue is written.** The item arrives with the failing test, and
  the builder only makes it pass.
- **M12. Item ceiling computed from the estimate.** The default ceiling is 3h. With median plus
  typical error, an item that overruns is killed early and split.
- **M13. Model by difficulty.** A trivial item goes to a faster model. Hypothesis, not measured.
- **M14. Pre-built repo map.** Each item starts in a clean process and rediscovers the repo.
  Hypothesis, not measured.

### On measurement

- **M15. Measure the item from queue entry to `main`.** `cepa run times` measures the run only, not
  the wait before and after it.

## 3. Order

The owner will specify all fifteen. Order agreed on 2026-12-23: M1, M5, M2 first, because they
attack the two largest measured blocks (proof and build) without changing the architecture. M8 is
the largest gain and depends on the owner resuming the paused Epic.

| Code | Specification | Status |
|---|---|---|
| M1 | `docs/spec/unproven-reasons-reach-the-builder.md` | ready-to-build (2026-12-23) |
| M5 | `docs/spec/full-build-per-batch.md` | ready-to-build (2026-12-23) |
| M2 | `docs/spec/proof-proportional-to-risk.md` | ready-to-build (2026-12-23) |
| M3 | `docs/spec/mechanical-mutation-before-the-agent.md` | ready-to-build (2026-12-23) |
| M4 | | not recommended (2026-12-23), see the quality review below |
| M6 | `docs/spec/test-selection-by-impact.md` | ready-to-build (2026-12-23), narrowed: selection for the item check only, no test skipped in the full build; revised 2026-12-24 with the WeGo Maven projects (shadow record per module) |
| M7 to M15 | | pending, order not set |

### Quality review (2026-12-23)

The owner said he had been answering "yes" without following the reasoning, and asked that every
decision be checked against the quality already reached, with fewer questions and more decisions
taken by the agent. Four things changed:

- **M5, plugin reinstall.** The batch spec had the plugins reinstalled right after the 70-second
  item check. Now the reinstall waits for the green full build of the batch, as it does today for
  a single item. No hook reaches `~/.claude/cepa-live` before a green full suite.
- **M5, items before the culprit.** After a red batch, what is left on the run branch gets one
  full build before it counts as delivered.
- **M2, light proof.** Removed. It traded one break per changed line for one per hunk, for at most
  11% of the proof time in cepa (204 ÷ 1867) and 1% in the WeGo repos (28 ÷ 4175). Only the waiver
  for a diff made entirely of non-prompt `.md` files stays.
- **M4, lean topology.** Not recommended. It removes two independent checks (`pair-reviewer` and
  `completion-auditor`) for a ceiling of 101 ÷ 648 = 16% of the item session.
