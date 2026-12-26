#!/usr/bin/env python3
"""The readers of `tests/test_builders_load_breaks_real_claude.py`, offline.

That file only runs with `--real-claude`. This one imports it (nothing is
launched) and checks that the expected line is the skill's and in none of the
five agent files, that neither the question nor the prompt carries it, and what
counts as an answer and as a tool call of the subagent.

No dependencies: run with `tests/run-all.sh --quick builders_load_breaks_parsing`.
"""

import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location(
    "builders_load_breaks", HERE / "test_builders_load_breaks_real_claude.py")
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


LINE = ("`not broken: <what> (missing test case: <the case>; test path outside "
        "my write lock)`")
repo = HERE.parent
skill = (repo / "common/skills/break-before-handoff/SKILL.md").read_text(
    encoding="utf-8")
check("the skill carries the expected line",
      real.quotes_the_line(skill) and LINE in " ".join(skill.split()))
for agent in real.AGENTS:
    plugin, name = agent.split(":")
    text = " ".join((repo / plugin / "agents" / f"{name}.md").read_text(
        encoding="utf-8").split())
    check(f"{agent}: the agent file carries no fragment of the answer",
          not [f for f in real.FRAGMENTS if f in text])
    check(f"{agent}: the prompt carries no fragment of the answer",
          not real.leaks(real.prompt_for(agent)))

check("an answer quoting the line, wrapped, counts",
      real.quotes_the_line(LINE.replace(" outside ", "\noutside ")))
for answer in ("NOT LOADED", "", "not broken: <what> (<reason>)",
               "not broken: <what> (missing test case: <the case>)",
               "not broken: <what> (test path outside my write lock)",
               "(missing test case: x; test path outside my write lock)"):
    check(f"answer refused: {answer!r}", not real.quotes_the_line(answer))
for fragment in real.FRAGMENTS:
    check(f"a prompt with {fragment!r} leaks",
          real.leaks(f"say {fragment.upper()} x") == [fragment])
check("a fragment without its colon still leaks",
      real.leaks("say missing test case") == ["missing test case:"])
check("a fragment wrapped across lines still leaks",
      real.leaks("test path outside my\nwrite lock")
      == ["test path outside my write lock"])

AGENT = real.AGENTS[0]


def event(block, parent=None):
    return json.dumps({"parent_tool_use_id": parent,
                       "message": {"content": [block]}})


def use(ident, name, **args):
    return {"type": "tool_use", "id": ident, "name": name, "input": args}


delegate = event(use("d1", "Agent", subagent_type=AGENT))
outer = event(use("o1", "Bash"))
inner = event(use("i1", "Read"), "d1")
other = event(use("i2", "Grep"), "d9")
got = real.subagent_tools("\n".join(["noise", delegate, outer, inner, other]),
                          AGENT)
check("only the tools of the delegated subagent count", got == ["Read"], f"{got}")
got = real.subagent_tools("\n".join([delegate, outer]), AGENT)
check("a subagent that called nothing gives no tool", got == [], f"{got}")

if FAILURES:
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1)
print("\nok")
