#!/usr/bin/env python3
"""proof-proportional-to-risk CS-9: the commands that call the proof ask the level first.

- `queue-run.md`, `prove.md` and `prove-drain.md` run `cepa queue proof-level
  <item> --write` before the `proof-reviewer` call and waive the agent only on
  `none`; anything else runs the proof, the `none` file is committed at once.
- `proof-reviewer.md` cites the command and both values and never waives itself.
- The command line quoted in the prompts is accepted by the real CLI.

Each rule is one exact sentence searched in its own passage (whitespace
collapsed), so deleting or inverting it turns this file red.

No third-party deps - run with `python3 tests/test_proof_level_prompts.py`.
"""

import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from test_proof_level import commit, new_repo, queue  # isolates telemetry

REPO = Path(__file__).resolve().parent.parent
CEPA = REPO / "common" / "bin" / "cepa"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def passage(path, start, end):
    """From `start` up to `end`, quote marks dropped and whitespace collapsed;
    empty if either is gone."""
    txt = (REPO / path).read_text(encoding="utf-8")
    i = txt.find(start)
    j = txt.find(end, i + len(start)) if i >= 0 else -1
    if j < 0:
        return ""
    return " ".join(re.sub(r"(?m)^\s*> ?", "", txt[i:j]).split())


def rules(name, seg, sentences):
    check(f"{name}: passage exists", bool(seg))
    for label, sentence in sentences:
        check(f"{name}: {label}", sentence in seg, f"missing: {sentence}")


def in_order(name, seg, *marks):
    at = [seg.find(m) for m in marks]
    check(f"{name}: order", -1 not in at and at == sorted(at), f"{marks} -> {at}")


QUEUE_CMD = "cepa queue proof-level <id> --write --queue <nome>"
PROVE_CMD = "cepa queue proof-level $ARGUMENTS --write"
DRAIN_CMD = "cepa queue proof-level <card-key> --write"

AGAIN = ("Do not run the command again: the written file counts as a change and "
         "the answer becomes `full`.")
BY_HAND = "Never decide the level yourself and never write `proof_level: none` by hand."
GATE_FILES = ("(`docs/pair-review/`, `docs/validation/`, `docs/proof/`, "
              "`.claude/acceptance/`)")
NOT_MD = ("Do not run the command, and call `proof-reviewer`, when the "
          "Implementation Summary's touched files list any file that is not `.md`, "
          "or when there is no such list: the recorded base may skip earlier code.")
LATER_COMMIT = ("if a later commit of the card changes anything beyond the gates' own "
                f"files {GATE_FILES}, it no longer holds and `proof-reviewer` runs and "
                "replaces the file.")
ONLY_DIFF = f"The waiver covers only the diff the command read: {LATER_COMMIT}"
# The board's "had an earlier attempt": `start` rewrites the base on rework.
COVER = ("Tell `proof-reviewer` to cover the commits of the earlier attempts too, "
         "not only `base_commit..HEAD`.")
RAISES = "This only raises the level to `full`, never lowers it."
# What `cepa-queue start` prints for an item with an earlier attempt.
RESUMED_MARKS = ("evidence anterior", "reserva órfã recuperada")


def test_queue_run():
    path = "common/commands/queue-run.md"
    seg = passage(path, "  c. **Go through both gates**", "  d. **Do not end the turn")
    lead = "Before the `proof-reviewer` call, run in the item's tree:"
    waive = ("Waive `proof-reviewer` only when the command prints `none` and exits 0: "
             "do not call it.")
    other = ("(`full` with exit 3, exit 2 or 4, command missing, any error): "
             "`proof-reviewer` runs as today.")
    rules("queue-run 3.c", seg, (
        ("both gates, no judgment call on behavior",
         "`completion-auditor` (COMPLETE) and `proof-reviewer` (PROVEN)."),
        ("before the call", lead),
        ("resumed item gets the full proof",
         "Do not run the command, and call `proof-reviewer`, when `start` printed "
         "`evidence anterior` or `reserva órfã recuperada`: the item had an earlier "
         "attempt, and the recorded base is only the latest one."),
        ("resumed proof covers earlier commits",
         "Tell `proof-reviewer` to cover the commits of the earlier attempts too."),
        ("timing", "Run it once, after the item's work is committed and before any "
                   "reviewer records its file."),
        ("a command decides", "A command, not you, says whether the item has anything "
                              "to prove."),
        ("review files make it full",
         "`docs/pair-review/`, `docs/validation/` and `.claude/acceptance/` files "
         "are not markdown: in the diff, or uncommitted, they make the answer "
         "`full`."),
        ("waived only on none", waive),
        ("commit of the file", "`docs/proof/<id>.yaml` (`verdict: proven`, "
                               "`proof_level: none`): commit that file right away."),
        ("once", AGAIN),
        ("anything else runs the proof", other),
        ("never by hand", BY_HAND),
        ("waiver covers only the diff read",
         "The waiver covers only the diff the command read."),
        ("later commits drop the waiver",
         "If a later commit of the item changes anything beyond the gates' own files "
         f"{GATE_FILES}, as a fix a reviewer asked for does, the waiver no longer "
         "holds: `proof-reviewer` runs and replaces the file."),
        ("only the proof", "The command waives only `proof-reviewer`: pair review, "
                           "`completion-auditor` and `validation-lead` stay."),
    ))
    in_order("queue-run 3.c", seg, lead, QUEUE_CMD, waive, other)

    seg = passage(path, "  b. **Run the item**", "**On the overnight branch")
    rules("queue-run 3.b", seg, (
        ("the order overrides the flow",
         "Whatever the topology, this order overrides the flow's own."),
        ("order inside the flow",
         "Commit the item's work, run the proof-level command of step c (unless "
         "step c says not to run it), and only then delegate to the first reviewer"),
        ("build-solo order", "(in build-solo: commit the build, run the command, "
                             "then delegate to `pair-reviewer`)."),
    ))
    seg = passage(path, "### 4. Terminal outcome", "### 5. Report")
    rules("queue-run 4", seg, (
        ("DONE admits the waiver",
         "proof passed, or waived by the `none` of step 3.c"),))


def test_prove():
    path = "board-flow/commands/prove.md"
    seg = passage(path, "## Purpose", "## Variables")
    rules("prove purpose", seg, (
        ("the exception",
         "One exception: a diff made only of plain markdown has nothing to prove, and "
         "`cepa queue proof-level` (step 3), not an agent, says so."),))
    seg = passage(path, "### 1. Fetch card details", "### 2. Precondition")
    rules("prove 1", seg, (
        ("the claim read is reused",
         "the claim read in that same turn already returned summary, description, "
         "acceptance criteria, issue type, status, the latest Implementation Summary, "
         "the number of Implementation Summary comments and whether an earlier "
         "`Proof gate` comment exists."),
        ("the read returns the earlier attempts",
         "Also report how many Implementation Summary comments the card has and "
         "whether an earlier `Proof gate` comment exists: these two cover its whole "
         "comment history."),))
    seg = passage(path, "### 3. Run the proof gate", "### 3b.")
    waive = ("Waive `proof-reviewer` only when the command prints `none` and exits 0: "
             "skip the delegation below and the level cross-check (the file has no "
             "levels), still do step 3b, and take the backend verdict as PROVEN in "
             "step 4.")
    other = ("(`full` with exit 3, exit 2 as for a card in no queue, exit 4, command "
             "missing, any error): `proof-reviewer` runs as today, delegated below.")
    rules("prove 3", seg, (
        ("before delegating", "Before delegating, run in the card's tree:"),
        ("earlier attempt gets the full proof",
         "Do not run the command, and call `proof-reviewer`, when the card had an "
         "earlier attempt: more than one Implementation Summary comment, or any "
         "earlier `Proof gate` comment (UNPROVEN or NEEDS-HUMAN)."),
        ("unknown history gets the full proof", "Do the same when that cannot be told."),
        ("earlier commits covered", COVER),
        ("only raises", RAISES),
        ("review files make it full",
         "A review file in the diff, or uncommitted, makes the answer `full`."),
        ("timing", "Run it once, after the card's work is committed and before any "
                   "reviewer records its file."),
        ("code in the summary gets the full proof", NOT_MD),
        ("waived only on none", waive),
        ("commit of the file", "`docs/proof/$ARGUMENTS.yaml` (`verdict: proven`, "
                               "`proof_level: none`): commit only that file right away."),
        ("once", AGAIN),
        ("anything else runs the proof", other),
        ("never by hand", BY_HAND),
        ("later commits", ONLY_DIFF),
        ("only the proof", "The command waives only `proof-reviewer`: every other "
                           "gate stays."),
    ))
    in_order("prove 3", seg, PROVE_CMD, waive, other,
             "Delegate to `<default_topology>:proof-reviewer`:")

    seg = passage(path, "**Waived proof", "#### UNPROVEN")
    rules("prove 4", seg, (
        ("honest summary",
         "**Waived proof (`proof_level: none`):** post this summary instead, never "
         "the L2/L3/L4 one, following the same `done` rule above:"),
        ("diff", "**Diff:** `<base_commit>..<head_commit>`"),
        ("says why", "The diff is only plain markdown, so there is nothing to prove: "
                     "`proof-reviewer` was not called."),
        ("files", "**Files:** <the `files` of the artifact>"),
        ("artifact", "Artifact: `docs/proof/<KEY>.yaml`."),
    ))
    seg = passage(path, "## Report", "## Constraints")
    rules("prove report", seg, (
        ("no level lines when waived",
         "On a waived card there are no level lines: say the diff is only plain "
         "markdown, so there was nothing to prove."),))


def test_prove_drain():
    path = "board-flow/commands/prove-drain.md"
    seg = passage(path, "## Purpose", "## Variables")
    rules("prove-drain purpose", seg, (
        ("waived cards",
         "**Heavy operation:** each card runs a full proof (integration build + "
         "JaCoCo + PIT, in a throwaway worktree), except a card `cepa queue "
         "proof-level` waives (step 4b)."),))
    seg = passage(path, "### 3. Confirm with user", "### 4. Iterate")
    rules("prove-drain 3", seg, (
        ("the owner is told",
         "A diff made only of plain markdown has nothing to prove and is waived by "
         "command."),))
    seg = passage(path, "## Card reservation", "And decide, mechanically:")
    rules("prove-drain claim read", seg, (
        ("returns the earlier attempts",
         "Also report the number of Implementation Summary comments and whether an "
         "earlier `Proof gate` comment exists: these two cover the card's whole "
         "comment history, not the last 90 minutes."),))
    seg = passage(path, "### 5. Final report", "## Card reservation")
    rules("prove-drain 5", seg, (
        ("waived cards are marked",
         "PROVEN → advanced: <count> (keys; mark the ones waived as markdown only)"),))
    seg = passage(path, "### 4. Iterate", "### 5. Final report")
    waive = ("Waive `proof-reviewer` only when the command prints `none` and exits 0: "
             "do not call it, and follow the waived path of `/board-flow:prove` "
             "(steps 3b and 4).")
    other = ("(`full` with exit 3, exit 2 as for a card in no queue, exit 4, command "
             "missing, any error): `proof-reviewer` runs as today.")
    rules("prove-drain 4", seg, (
        ("timing", "Before the proof, run once, with the card's work committed and "
                   "before any reviewer records its file:"),
        ("code in the summary gets the full proof", NOT_MD),
        ("earlier attempt gets the full proof",
         "Do not run the command, and call `proof-reviewer`, when the claim read in "
         "(a) shows more than one Implementation Summary comment or any earlier "
         "`Proof gate` comment (UNPROVEN or NEEDS-HUMAN), or when that cannot be "
         "told."),
        ("earlier commits covered", COVER),
        ("only raises", RAISES),
        ("waived only on none", waive),
        ("commit of the file", "commit only `docs/proof/<card-key>.yaml` right away, "
                               "or the next card reads `uncommitted-work`."),
        ("once", AGAIN),
        ("anything else runs the proof", other),
        ("never by hand", BY_HAND),
        ("later commits", ONLY_DIFF),
        ("prove is not repeated",
         "Run the equivalent of `/board-flow:prove <card-key>` (proof + "
         "verdict-driven transition), reusing the card content from the claim read "
         "in (a) — skip prove's step 1 fetch, and do not repeat its proof-level "
         "command."),
    ))
    in_order("prove-drain 4", seg, DRAIN_CMD, waive, other,
             "Run the equivalent of `/board-flow:prove <card-key>`")
    seg = passage(path, "## Constraints", "`atlassian-expert` is the only")
    rules("prove-drain constraints", seg, (
        ("the only waiver",
         "Per-card proof is FULL — don't shortcut to save time across cards. The "
         "only waiver is the `none` of `cepa queue proof-level` (step 4b)."),))


def test_proof_reviewer():
    seg = passage("build-hex/agents/proof-reviewer.md", "## Proof level",
                  "## Hard safety rules")
    rules("proof-reviewer", seg, (
        ("the command and both values",
         "`cepa queue proof-level <item>` answers `none` or `full`; some callers "
         "run it before calling you and some never do."),
        ("none is not a call",
         "A caller that gets `none` does not invoke you: the command writes the "
         "proof file itself."),
        ("called means full",
         "Either way, being called means the level is `full`: do the full proof."),
        ("never none", "You never write `proof_level: none`, and you never waive "
                       "yourself on it."),
        ("field optional", "Omit the field or write `proof_level: full`: both are "
                           "valid."),
        ("replaces stale none", "A `none` file already at your artifact path no "
                                "longer holds: replace it."),
    ))


def test_proof_reviewer_artifact_template():
    seg = passage("build-hex/agents/proof-reviewer.md", "## Write the artifact",
                  "scope:")
    rules("proof-reviewer artifact", seg, (
        ("the template never says none",
         "proof_level: full # optional; never `none` reviewed_at:"),))


def test_resumed_marks_are_what_start_prints():
    src = (REPO / "common" / "bin" / "cepa-queue").read_text(encoding="utf-8")
    for mark in RESUMED_MARKS:
        printed = re.search(rf'(print\(|recovered = f)"\s*{mark}', src)
        check(f"`start` prints `{mark}`", bool(printed))


def test_quoted_command_lines_are_accepted():
    for path, expected, in_queue in (
            ("common/commands/queue-run.md", QUEUE_CMD, True),
            ("board-flow/commands/prove.md", PROVE_CMD, False),
            ("board-flow/commands/prove-drain.md", DRAIN_CMD, False)):
        txt = (REPO / path).read_text(encoding="utf-8")
        found = re.findall(r"^\s*(cepa queue proof-level [^\n`]+)$", txt, re.M)
        check(f"{path}: quotes the command in a block", found == [expected], found)
        if not found:
            continue
        line = found[0]
        for mark, value in (("<id>", "CS-1"), ("<nome>", "q"),
                            ("$ARGUMENTS", "CS-1"), ("<card-key>", "CS-1")):
            line = line.replace(mark, value)
        for changed, rc, out in (("docs/x.md", 0, "none\n"),
                                 ("common/lib/x.py", 3, "full\n")):
            with tempfile.TemporaryDirectory() as tmp:
                root, base = new_repo(tmp)
                queue(root, "q", base)
                commit(root, changed)
                r = subprocess.run([str(CEPA), *shlex.split(line)[1:]],
                                   cwd=root, capture_output=True, text=True)
                check(f"{path}: {changed} -> {out.strip()}",
                      r.returncode == rc and r.stdout == out,
                      f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-300:]!r}")
        if not in_queue:
            with tempfile.TemporaryDirectory() as tmp:
                root, _ = new_repo(tmp)
                r = subprocess.run([str(CEPA), *shlex.split(line)[1:]],
                                   cwd=root, capture_output=True, text=True)
                check(f"{path}: card in no queue -> exit 2",
                      r.returncode == 2 and r.stdout == "",
                      f"rc={r.returncode} out={r.stdout!r}")


def main():
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and fn.__module__ == __name__:
            fn()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s)")
        return 1
    print("all ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
