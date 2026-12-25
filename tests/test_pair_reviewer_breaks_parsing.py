#!/usr/bin/env python3
"""The readers of `tests/test_pair_reviewer_breaks_real_claude.py`, offline
(CS-4 of docs/spec/unproven-reasons-reach-the-builder.md).

That file opens a real `claude` and only runs with `--real-claude`, so a reader
that takes `OK` for `NEEDS-FIX`, or finds `Breaks` where it is not, would show up
only there. This file imports it as a module (nothing is launched) and feeds its
functions literal samples:

  1. the `verdict:` line of the verdict file;
  2. the `notes` field (scalar, block scalar, indented or unindented list), which
     ends at the next top-level key;
  3. the name of the section, not the verb "breaks", cited by the notes of the
     verdict file and not by the returned report;
  4. the delegation, its report and the outer edits read from `stream-json`.

No dependencies: run with `tests/run-all.sh --quick pair_reviewer_breaks_parsing`.
"""

import importlib.util
import json
import sys
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "test_pair_reviewer_breaks_real_claude.py"
spec = importlib.util.spec_from_file_location("pair_reviewer_breaks", SOURCE)
real = importlib.util.module_from_spec(spec)
spec.loader.exec_module(real)

FAILURES = []


def check(name, ok, detail=""):
    # A failure starts at column 0: `tests/run-all.sh` only echoes such lines.
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


for line, expected in (
        ("verdict: NEEDS-FIX", "NEEDS-FIX"),
        ("verdict: OK", "OK"),
        ("verdict: OK-WITH-NOTES", "OK-WITH-NOTES"),
        ('verdict: "needs-fix"', "NEEDS-FIX"),
        ("verdict: 'OK'", "OK"),
        ("verdict:NEEDS-FIX", "NEEDS-FIX"),
        ("verdict:", None),
        ("verdict:\nnotes: x", None),
        ("  verdict: NEEDS-FIX", None),
        ("previous_verdict: NEEDS-FIX", None),
        ("", None)):
    got = real.verdict_of(f"id: a\n{line}\n")
    check(f"veredito de {line!r} é {expected}", got == expected, f"{got}")

BLOCK = ("id: a\nverdict: NEEDS-FIX\nnotes: |\n  first\n\n  second Breaks\n"
         "reviewed_commit: Breaks\n")
got = real.notes_of(BLOCK)
check("as notas em bloco vão até a próxima chave, com linha em branco no meio",
      got == "|\n  first\n\n  second Breaks", repr(got))
got = real.notes_of("notes: no section\nreviewed_commit: a..b\n")
check("as notas numa linha só", got == "no section", repr(got))
got = real.notes_of("notes:\n  - one\n  - Breaks missing\n")
check("as notas em lista, no fim do arquivo",
      got == "- one\n  - Breaks missing", repr(got))
for shape, text, expected in (
        ("lista sem recuo", "notes:\n- a\n- Breaks missing\n",
         "- a\n- Breaks missing"),
        ("lista sem recuo, item em duas linhas e linha em branco",
         "notes:\n- a\n  more\n\n- b\nreviewed_commit: x\n",
         "- a\n  more\n\n- b"),
        ("lista sem recuo, item vazio", "notes:\n-\n  a\n", "-\n  a"),
        ("bloco dobrado", "notes: >\n  Breaks missing\nid: a\n",
         ">\n  Breaks missing"),
        ("lista sem recuo para na próxima chave",
         "notes:\n- a\nreviewed_commit: Breaks\n", "- a"),
        ("para no marcador de fim de documento", "notes:\n- a\n---\nb\n",
         "- a")):
    got = real.notes_of(text)
    check(f"as notas: {shape}", got == expected, repr(got))
for shape, text in (
        ("escalar", "notes: no Breaks section\n"),
        ("bloco literal", "notes: |\n  no Breaks section\n"),
        ("bloco dobrado", "notes: >\n  no Breaks section\n"),
        ("lista com recuo", "notes:\n  - no Breaks section\n"),
        ("lista sem recuo", "notes:\n- a\n- no Breaks section\n")):
    arm = ("NEEDS-FIX", real.notes_of(text), "")
    check(f"cita `Breaks` nas notas: {shape}", real.cites_breaks(arm) is True,
          repr(arm))
for where, text, returned in (
        ("num campo depois das notas",
         "notes:\n- a\nreviewed_commit: Breaks\n", ""),
        ("só no relatório devolvido", "notes: |\n  a\n", "no `Breaks` section")):
    arm = ("NEEDS-FIX", real.notes_of(text), returned)
    check(f"`Breaks` {where} não conta", real.cites_breaks(arm) is False,
          repr(arm))
for text in ("verdict: OK\n", "  notes: x\n", "release_notes: x\n"):
    got = real.notes_of(text)
    check(f"sem campo notes: {text!r}", got == "", repr(got))

for text, expected in (
        ("no `Breaks` section", True),
        ("Breaks: none is missing", True),
        ("this change breaks nothing", False),
        ("Breaksdown", False),
        ("", False)):
    check(f"cita a seção {text!r}: {expected}",
          real.names_breaks(text) is expected)


def event(block, parent=None):
    return json.dumps({"parent_tool_use_id": parent,
                       "message": {"content": [block]}})


def use(i, name, parent=None, **args):
    return event({"type": "tool_use", "id": i, "name": name, "input": args},
                 parent)


def result(i, content, parent=None):
    return event({"type": "tool_result", "tool_use_id": i, "content": content},
                 parent)


ASK = {"subagent_type": real.AGENT, "prompt": "p"}
inputs, report, edits = real.delegation_of("\n".join([
    "not json", use("D", "Agent", **ASK), use("w", "Write", "D"),
    result("w", "inner", "D"), result("other", "no"),
    result("D", [{"type": "text", "text": "a"}, {"type": "text", "text": "b"}])]))
check("uma delegação, relatório em blocos, escrita do subagente não conta",
      (inputs, report, edits) == ([ASK], "a\nb", []),
      f"{inputs} {report!r} {edits}")

inputs, report, edits = real.delegation_of("\n".join([
    use("X", "Task", subagent_type="other"), result("X", "other report"),
    use("w", "Edit"), use("D", "Task", **ASK), result("D", "mine")]))
check("relatório é o do pair-reviewer; edição de fora é contada",
      ([i["subagent_type"] for i in inputs], report, edits)
      == (["other", real.AGENT], "mine", ["Edit"]),
      f"{inputs} {report!r} {edits}")

if __name__ == "__main__":
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
