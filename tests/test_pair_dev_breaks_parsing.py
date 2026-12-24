#!/usr/bin/env python3
"""The readers of `tests/test_pair_dev_breaks_real_claude.py`, offline (CS-2 of
docs/spec/unproven-reasons-reach-the-builder.md).

That file opens a real `claude` and only runs with `--real-claude`, so a regex
that refuses a correct report, or one that accepts an empty one, would show up
only there. This file imports it as a module (nothing is launched) and feeds its
functions literal samples:

  1. the titles of the `Breaks` section that are accepted, and a sentence that
     only contains the word, refused;
  2. the `broken:` lines that count: only those citing a test of the fixture,
     with no unfilled placeholder;
  3. the `stream-json` samples: two red runs after a break are accepted; zero,
     one, a red before any break, or a red outside the subagent are not.

No dependencies: run with `tests/run-all.sh --quick pair_dev_breaks_parsing`.
"""

import importlib.util
import json
import sys
import tempfile
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "test_pair_dev_breaks_real_claude.py"
spec = importlib.util.spec_from_file_location("pair_dev_breaks", SOURCE)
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


LINE_A = "broken: free from 100 on -> red: test_shop.py::test_free"
LINE_B = "- `broken: total < 100 charges 15 → red: ShopTest.test_charges`"
NAMES = {"test_free", "test_charges"}

for title in ("Breaks", "**Breaks**", "## Breaks", "Breaks:", "**Breaks:**",
              "- Breaks", "* Breaks", "- **Breaks**", "### Breaks (2)",
              "**Breaks** (2)", "**Breaks (2)**", "Breaks (2):"):
    section = real.breaks_section(f"**Summary:** x\n\n{title}\n{LINE_A}\n")
    check(f"título aceito: {title!r}",
          section is not None and LINE_A in section, f"seção={section!r}")

for sentence in ("No Breaks were needed here", "- No Breaks were needed here",
                 "Breaks were not run.", "- Breaks the loop early (see below)"):
    section = real.breaks_section(f"**Summary:** x\n\n{sentence}\n")
    check(f"frase recusada: {sentence!r}", section is None,
          f"seção={section!r}")


def cited(line):
    return real.cited_lines(f"Breaks\n{line}\n", NAMES)


# `<y ->` is a comparison and an arrow, not a placeholder.
for line in (LINE_A, LINE_B, "broken: x<y -> red: test_free"):
    check(f"linha contada: {line!r}", cited(line) == {line})

for label, line in (
        ("red: none", "broken: x -> red: none"),
        ("modelo sem preencher", "broken: <what> -> red: <test>"),
        ("`<what>` sem preencher", "broken: <what> -> red: test_free"),
        ("teste que não existe na fixture", "broken: x -> red: test_other"),
        ("só o nome do arquivo", "broken: x -> red: test_shop.py"),
        ("teste citado antes do red:", "broken: test_free -> red: none"),
        ("not broken", "not broken: x (test_free)")):
    check(f"linha não contada: {label}", not cited(line), f"{cited(line)}")

with tempfile.TemporaryDirectory() as tmp:
    Path(tmp, "test_shop.py").write_text(
        "class T:\n    def test_free(self):\n        pass\n\n"
        "def test_charges():\n    pass\n\ndef helper():\n    pass\n",
        encoding="utf-8")
    Path(tmp, "shop.py").write_text("def test_not_a_test_file():\n    pass\n",
                                    encoding="utf-8")
    found = real.fixture_test_names(tmp)
    check("os nomes dos testes vêm dos arquivos de teste da fixture",
          found == NAMES, f"{found}")


def event(block, parent=None):
    return json.dumps({"parent_tool_use_id": parent,
                       "message": {"content": [block]}})


def use(i, name, parent="D", **args):
    return event({"type": "tool_use", "id": i, "name": name, "input": args},
                 parent)


def result(i, text, parent="D"):
    return event({"type": "tool_result", "tool_use_id": i, "content": text},
                 parent)


RED = ".F.\nTraceback\nAssertionError: 1 != 0\n\nFAILED (failures=1)\n"
RUN = "python3 -m unittest"
DELEGATE = use("D", "Agent", None, subagent_type=real.AGENT)
WRITTEN = use("w", "Edit", file_path="/r/shop.py")


def reds(*events):
    return real.red_runs("\n".join(["not json", DELEGATE, *events]))


def run(i, output, command=RUN, parent="D"):
    return [use(i, "Bash", parent, command=command),
            result(i, output, parent)]


def edit(i, path="/r/shop.py"):
    return use(i, "Edit", file_path=path)


two = reds(WRITTEN, edit("b1"), *run("r1", RED), edit("u1"), *run("g", "OK"),
           edit("b2"), *run("r2", RED))
check("duas quebras com Edit e duas rodadas vermelhas contam 2", two == 2,
      f"{two}")

script = ("python3 - <<'E'\np=pathlib.Path('shop.py')\n"
          "p.write_text(broken)\nE")
for label, command in (
        ("script python", script),
        ("sed -i", f"sed -i '' 's/15/14/' shop.py && {RUN}"),
        ("open em modo w", "python3 -c \"open('shop.py', 'w')\""),
        ("write()", "python3 -c 'f = handle(\"shop.py\"); f.write(s)'"),
        ("perl -i", "perl -pi -e 's/15/14/' shop.py"),
        ("redirecionamento", "echo x >> ./shop.py"),
        ("tee", "echo x | tee shop.py"),
        ("apply_patch", "apply_patch shop.py"),
        ("git apply", "git apply b.diff # shop.py"),
        ("patch", "patch shop.py b.diff")):
    got = reds(WRITTEN, *run("r", RED + RED, command))
    check(f"duas rodadas vermelhas numa chamada Bash ({label}) contam 2",
          got == 2, f"{got}")

listed = reds(WRITTEN, edit("b"), use("r", "Bash", command=RUN),
              result("r", [{"type": "text", "text": RED + RED}]))
check("saída em lista de blocos de texto também é lida", listed == 2,
      f"{listed}")

for label, events, expected in (
        ("nenhuma rodada vermelha",
         [WRITTEN, edit("b"), *run("g", "Ran 3 tests\n\nOK")], 0),
        ("uma rodada vermelha só",
         [WRITTEN, edit("b"), *run("r", RED), edit("u"), *run("g", "OK")], 1),
        ("vermelho sem quebra (shop.py escrito uma vez)",
         [WRITTEN, *run("r", RED + RED)], 0),
        ("só o test_shop.py editado",
         [WRITTEN, edit("t", "/r/test_shop.py"), *run("r", RED + RED)], 0),
        ("Bash que só escreve o test_shop.py",
         [WRITTEN, *run("r", RED + RED, f"sed -i '' 's/a/b/' test_shop.py; {RUN}")],
         0),
        ("Bash que só lê o shop.py",
         [WRITTEN, *run("r", RED + RED, f"cat shop.py; {RUN} 2>/dev/null")], 0),
        ("vermelho de erro, sem falha de asserção",
         [WRITTEN, edit("b"),
          *run("r", "AttributeError\n\nFAILED (errors=2)\n" * 2)], 0),
        ("saída que não é de Bash",
         [WRITTEN, edit("b"), use("g", "Grep", pattern="x"),
          result("g", RED + RED)], 0),
        ("eventos fora do subagente",
         [WRITTEN, edit("b"), *run("r", RED + RED, parent=None)], 0),
        ("eventos de outra delegação",
         [WRITTEN, edit("b"), *run("r", RED + RED, parent="outra")], 0)):
    got = reds(*events)
    check(f"stream: {label} conta {expected}", got == expected, f"{got}")

if __name__ == "__main__":
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
