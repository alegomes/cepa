#!/usr/bin/env python3
"""mechanical-mutation-before-the-agent CS-12: the proof-reviewer's first step.

- `proof-reviewer.md` orders `cepa mutate <item>` before the first manual
  perturbation and says what to do with each state and with a refusal.
- The double-substitution check, the external test and the bug's regression red
  at base stay.
- The command line quoted in the prompt is accepted by the real argument parser
  of `cepa mutate` and by the real build-hex lock, from the project root.

Each rule is one exact sentence searched in its own passage (whitespace
collapsed), so deleting or inverting it turns this file red.

No third-party deps - run with `python3 tests/test_proof_mutants_prompts.py`.
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

REPO = Path(__file__).resolve().parent.parent
PROMPT = "build-hex/agents/proof-reviewer.md"
FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def passage(start, end, path=PROMPT):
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


HEADING = "## The mechanical mutation: your first step"

# The whole section, sentence by sentence: what is left after removing these
# must be empty, so no rule enters or changes without a check here.
SECTION = [
    ("title", HEADING),
    ("before the first manual break",
     "Before the first manual perturbation, run the machine's breaks:"),
    ("the command", "``` cepa mutate <item> ```"),
    ("the queue", "Add `--queue <name>` when the caller named the queue: ids "
                  "repeat across queues."),
    ("which tree", "Run it from the session's tree, not from a throwaway one: "
                   "the command opens and removes its own."),
    ("foreground and timeout", "Make it one Bash call, in the foreground, with "
                               "the Bash timeout at 600000."),
    ("shape of the line", "The line starts with `cepa`: no `cd`, no env "
                          "assignment, no `--repo`, and no `cepa-isolate` "
                          "prefix, because the command isolates every test run "
                          "itself."),
    ("the lock", "The bash-path-lock lets it through only in that shape."),
    ("before writing", "It reads HEAD and refuses uncommitted work, so run it "
                       "before you write any file."),
    ("the file", "It writes `docs/proof/<item>.mutants.yaml`."),
    ("never edited", "Never edit or hand-write that file: the guard checks its "
                     "`digest`."),
    ("same head", "The proof's `head_commit` is the same commit as the one in "
                  "that file; if the code at HEAD moved since, run the command "
                  "again."),
    ("exit 0", "With exit 0, read the result:"),
    ("killed", "- A `killed` break counts as proof of that line: do not redo "
               "it."),
    ("killed and survived", "A line with a `killed` break and a surviving one "
                            "still needs the survivor treated."),
    ("one by one", "- Treat one by one each `survived` and `timeout` break, by "
                   "its id (`M3`), and each `not_mutated` line (`file:line` or "
                   "`file:first-last`)."),
    ("cited", "Cite every one in "
              "`levels.l3_load_bearing.perturbation.results`, with either a "
              "manual break that turns a test red or why the break changes no "
              "behavior."),
    ("specific reason", "An explanation needs a reason specific to that line, "
                        "never just \"equivalent\"."),
    ("manual survivor", "- A manual break that survives too is the ordinary "
                        "`surviving-perturbation`: UNPROVEN."),
    ("over-cap", "- An `over-cap` line is yours to break."),
    ("earlier attempts", "- Changed code of the card from commits outside the "
                         "result file's `base_commit..head_commit` (an earlier "
                         "attempt of a resumed item) is in no list there and is "
                         "still yours to break by hand."),
    ("technique", "- Then write `technique: mechanical+perturbation` in "
                  "`levels.l3_load_bearing`."),
    ("slow tests", "**Slow tied tests:** `--max N` is how the run fits the time "
                   "ceiling; what the cap leaves out comes back as `over-cap` "
                   "and is yours."),
    ("refusal", "**A refusal leads to manual mode.** On a non-zero exit, a "
                "missing command, a hook that denies the call, or a run that "
                "does not fit in the timeout even with `--max`, no result is "
                "usable: do every break by hand, write `technique: "
                "perturbation`, and quote the refusal line in your report and "
                "in `perturbation.results`."),
    ("stale file", "A `.mutants.yaml` left from an earlier commit is not a "
                   "result."),
    ("no workaround", "Never work around a refusal: never bypass `cepa "
                      "isolate` and never make up the file."),
    ("exit 1", "Exit 1 (`baseline-red`, or a test that does not repeat its "
               "green) also says something about the tests: establish GREEN "
               "yourself before any manual break, as always."),
    ("what stays", "**What it does not replace,** whatever was killed: the "
                   "double-substitution check, the external (`@QuarkusTest`) "
                   "perturbation of an externally-observable class, and the "
                   "bug's regression red at base."),
    ("not Python", "Files that are not Python come back as "
                   "`unsupported-language`: break them by hand."),
]


def test_section():
    seg = passage(HEADING, "## Classifying each changed class")
    rules("section", seg, SECTION)
    rest = seg
    for _, sentence in SECTION:
        rest = rest.replace(sentence, "", 1)
    check("section: nothing outside the checked sentences", not rest.strip(),
          rest.strip())
    check("section: order of the sentences",
          [seg.find(s) for _, s in SECTION]
          == sorted(seg.find(s) for _, s in SECTION))


def test_order():
    txt = (REPO / PROMPT).read_text(encoding="utf-8")
    at = [txt.find(m) for m in ("## Reconstructing the diff", HEADING,
                                "## The levels",
                                "**Perturbation (universal mechanism).**")]
    check("order: the command comes before the first manual perturbation",
          -1 not in at and at == sorted(at), str(at))


def test_touches():
    whole = passage("# Proof Reviewer", "## Why you exist")
    rules("elsewhere", whole, [
        ("reads", "the acceptance criteria, `docs/proof/<KEY>.mutants.yaml` |"),
        ("writes", "`docs/proof/<KEY>.mutants.yaml` (only `cepa mutate` writes "
                   "it, never you)"),
        ("tree rule", "The one command you run from the session's tree that "
                      "runs tests is `cepa mutate`, which breaks code only in "
                      "a throwaway tree of its own."),
        ("no sampling", "With a `cepa mutate` result there is no sampling of "
                        "what it lists: every entry that is not `killed` is "
                        "treated."),
        ("L2", "A `killed` break of `cepa mutate` counts as one you broke."),
        ("template", "# with a `cepa mutate` result: mechanical+perturbation"),
        ("both files", "After `cepa mutate` wrote its file, name both "
                       "`docs/proof/<KEY>.yaml` and "
                       "`docs/proof/<KEY>.mutants.yaml`, so the caller commits "
                       "both."),
    ])


def test_queue_run_clean_tree():
    seg = passage("  c. **Go through both gates**", "  d. **Do not end the turn",
                  path="common/commands/queue-run.md")
    rules("queue-run 3.c", seg, [
        ("clean tree for the proof",
         "Before the `proof-reviewer` call, commit the files the other gates "
         "wrote (`docs/pair-review/`, `docs/validation/`, `.claude/acceptance/`) "
         "and make sure no other gate is still running: `cepa mutate`, its first "
         "step, refuses uncommitted work, and the proof would fall back to manual "
         "breaks."),
    ])


def test_preserved():
    seg = passage("### The double-substitution check", "### Bug cards")
    rules("double substitution", seg, [
        ("every class", "So, for **every** entry in `scope.changed_classes`:"),
        ("blocks proven", "A non-null value makes `verdict: proven` "
                          "**structurally unavailable**"),
        ("real adapter", "Re-run the acceptance test with the real adapter "
                         "(`mock.enabled=false`) and WireMock at the vendor "
                         "boundary, then perturb the changed class and require "
                         "RED."),
    ])
    seg = passage("**Perturbation (universal mechanism).**", "**Discipline:**")
    rules("external test", seg, [
        ("guarding test", "For an externally-observable H the guarding test is "
                          "the `@QuarkusTest` for the endpoint:"),
    ])
    seg = passage("**The altitude rule", "### L2")
    rules("altitude", seg, [
        ("external pass", "for an externally-observable class, the verdict "
                          "needs the *external* perturbation to pass."),
    ])
    seg = passage("### Bug cards", "## Verdict routing")
    rules("regression red at base", seg, [
        ("title", "regression-red-at-base (the proven special case)"),
        ("red", "check out `base_commit`, bring in the regression test from "
                "HEAD, run it through `cepa-isolate -- <the test command>` (the "
                "code at base is the broken version here) — it MUST go **red**."),
        ("green at base", "Green-at-base → the test doesn't capture the bug."),
    ])


def test_command_is_accepted():
    seg = passage(HEADING, "## Classifying each changed class")
    block = re.search(r"``` (cepa mutate [^`]*?) ```", seg)
    check("command: quoted", bool(block))
    if not block:
        return
    base = block.group(1).replace("<item>", "CS-12")
    commands = [base,
                base + " --queue mechanical-mutation-before-the-agent",
                base + " --max 10"]

    loader = importlib.machinery.SourceFileLoader(
        "cepa_mutate", str(REPO / "common" / "bin" / "cepa-mutate"))
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("cepa_mutate", loader))
    loader.exec_module(module)

    root = Path(tempfile.mkdtemp(prefix="cepa-mutants-prompt-")).resolve()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    env = {k: v for k, v in os.environ.items() if k != "CEPA_BASHLOCK_ENFORCE"}
    for command in commands:
        try:
            args = module.parser().parse_args(command.split()[2:])
            parsed = args.item == "CS-12"
        except SystemExit:
            parsed = False
        check(f"parser accepts: {command}", parsed)
        p = subprocess.run(
            [sys.executable, str(REPO / "build-hex/hooks/bash-path-lock.py")],
            input=json.dumps({"tool_name": "Bash", "cwd": str(root),
                              "tool_input": {"command": command},
                              "agent_type": "build-hex:proof-reviewer"}),
            capture_output=True, text=True, cwd=str(root), env=env)
        check(f"lock lets through: {command}", p.returncode == 0,
              p.stderr[:300])


def main():
    for test in (test_section, test_order, test_touches, test_preserved,
                 test_queue_run_clean_tree, test_command_is_accepted):
        test()
    print(f"\n{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
