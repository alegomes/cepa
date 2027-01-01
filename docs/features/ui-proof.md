---
id: ui-proof
name: UI proof
promise: A screen or browser extension counts as proven only when a scripted run through it leaves a fresh, checkable effect in the backend.
pain: The backend has a proof gate and the place where the user actually suffers, the web page and the Chrome extension, has none. A screenshot that looks right is taken as proof.
group: verification
state: works
evidence: None that shows a defect caught. 29 proof files exist in four WeGo repositories (24 proven, 2 partly proven, 2 needs-human, 1 unproven)
evidence_source: docs/proof/ui-*.yaml under ~/coding/wego/wego-*, counted on 2026-12-30
use_30d: none. The newest UI proof file is dated 2026-11-07, and no ui_proof_verdict event was recorded from 2026-11-30 to 2026-12-30 in the WeGo repositories or in cepa
use_source: ui_proof_verdict events in ~/.claude/cepa-telemetry and file dates of docs/proof/ui-*.yaml
measure:
  use: {source: telemetry, event: ui_proof_verdict}
  benefit: {source: telemetry, event: ui_proof_verdict, where: {verdict: [unproven]}}
measured_in: docs/features/usage/2027-01-01.md
where_seen: PROVEN, UNPROVEN or NEEDS-HUMAN in docs/proof/ui-<flow>.yaml and a plain report after /common:prove-ui
pieces:
  - common/agents/ui-proof-reviewer.md
  - common/hooks/ui-proof-verdict-guard.py
  - common/commands/prove-ui.md
  - docs/ui-proof-manifest.md
  - <project>/docs/ui-proof.yaml (per project, lists the flows to prove)
harness_needs: [independent reviewer, refuse a write, drive a browser, start the application under test, throwaway copy of the repository]
next_version: keep
next_version_note: Named with the other reviewers that become separate processes on Pi, and listed there as not tested. No use in the last 30 days, so it is ported after the backend proof.
---
## How it works

1. The project lists its flows in `docs/ui-proof.yaml`, a file that says what to click and what must be true in the backend afterwards. With no such file the command proves nothing and says what to declare.
2. An agent that did not write the change (`ui-proof-reviewer`) starts the application and runs each flow with Playwright, a tool that drives a real browser, loading the extension when the flow needs it. The check must find an effect created by this run, such as a record carrying the run's own marker. A green that is only visual, or that could come from old data, is weak evidence.
3. When the diff is known, it breaks the change in a throwaway copy, serves that copy on a free port and requires the same flow to fail there.
4. A hook (a script the harness runs before a write, able to refuse it) recomputes the verdict from the status of each flow and refuses a file that says "proven" beside a flow that failed, was skipped or was only visual.

## Why it exists

No recorded incident. The stated reason, in `docs/ui-proof-manifest.md` (the document of the flows file): the backend had a proof gate and the surface where the user suffers most had none. The agent entered the repository on 2026-07-11 as part of a July improvement programme.

One dated lesson: until 2026-08-22 the flows file lived in `.claude/`, a folder those projects keep out of git, so it vanished with each session's throwaway copy and took the declared flows with it. The verdict hook copies the lesson of two backend items (WEGO-1711 and WEGO-1785): a rule that is clear in the prompt and still broken needs a check, not more prose.

## Content angle

A passing browser test proves the page rendered. It does not prove anything was saved, unless the test goes and looks for the record it just created.
