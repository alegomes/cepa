---
id: advisors-panel
name: Advisors panel and design competition
promise: Before a costly decision is closed, several critics who cannot see each other read it, and the report says where they disagree.
pain: One reviewer has one blind spot, and a design decision usually ships with the first design someone thought of.
group: session
state: works
evidence: The strategy review of 2026-12-24 was corrected after its panel (7 critics, 84 findings), and the permanent measurement bench is recorded there as the owner's decision on the fourth disagreement the panel named. In the two pilots of the design competition the three judges picked the same winner. No count of decisions changed across all panels
evidence_source: docs/reviews/2026-12-24-painel-is-cepa-worth-it.md, docs/strategy-is-cepa-worth-it.md (section 8.4), BACKLOG.md (section on /common:gauntlet)
use_30d: 2 panels, 2026-11-30 to 2026-12-30 (1 in wego-product on 2026-12-08, 1 in cepa on 2026-12-24), each with 7 critics. The design competition is not recorded
use_source: advisors_run events in ~/.claude/cepa-telemetry. Measuring the competition would need an event at the end of /common:gauntlet
measure:
  use: {source: telemetry, event: [advisors_run, gauntlet_run]}
  benefit: {not_measured: "no record of a decision a panel changed"}
measured_in: docs/features/usage/2027-01-01.md
where_seen: a report with what the critics agree on, the named disagreements and the proposals in order. Six past panels are kept as files in docs/reviews/
pieces:
  - common/commands/advisors.md
  - common/advisors/lenses.md
  - common/commands/gauntlet.md
  - common/skills/name-the-disagreement/SKILL.md
  - docs/advisors.md
  - docs/reviews/
harness_needs: [start several agents in parallel, keep each agent from seeing the others' output, collect structured answers]
next_version: later
next_version_note: Marked Later for Pi in docs/pi-migration.md, section 6. Stays available on Claude Code.
---
## How it works

1. `/common:advisors <document>` reads a decision document (a design, a plan, a pull request) and proposes a panel: five fixed critics, called lenses (the pessimist, the keeper of the project's principles, the one who thinks bigger, the outsider, the one who has to build it), plus up to two specialists for the subject. Seven at most.
2. Each critic runs as its own agent, in parallel, and sees only the document. It returns findings with a severity and a place in the text.
3. The main session writes the summary in three parts: what two or more critics found independently, the disagreements with both sides named and what would decide between them, and the proposals in order. It does not pick a side quietly.
4. `/common:gauntlet` is the sibling for a decision that has no design yet. It writes the quality bar first, has three isolated agents produce competing designs, and three judges who see only anonymous designs rank them.

## Why it exists

The panel came from a manual review on 2026-06-28 of a design in the client's access module. Five independent critics each found what the others missed, and the disagreement between them was the most useful finding.

The competition came from a question the owner asked on 2026-08-14 about a technique called Gauntlet Loop. Two pilots ran on 2026-08-15. In both the judges were unanimous, and the final design was a mix of the winner and a rival's idea that no single builder had produced. Each round cost about 600k tokens and 13 minutes for 9 agents, which is why both commands are opt-in. The competition became a command on 2026-10-16.

## Content angle

Asking one model to review a plan gets you agreement. Asking five that cannot see each other gets you the argument you needed to have.
