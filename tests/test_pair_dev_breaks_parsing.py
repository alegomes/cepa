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
              "**Breaks** (2)", "**Breaks (2)**", "Breaks (2):",
              "Breaks: none (only docs)", "**Breaks:** none (only docs)",
              "+ Breaks", "-   Breaks", "  Breaks", "# Breaks", "###### Breaks",
              "##Breaks", "## Breaks  ", "**Breaks**:", "**Breaks** :",
              "Breaks(2)", "**Breaks**(2)", "**Breaks (2)** (shop.py)",
              "**Breaks(2)** (shop.py)", "Breaks:  "):
    section = real.breaks_section(f"**Summary:** x\n\n{title}\n{LINE_A}\n")
    check(f"título aceito: {title!r}",
          section is not None and LINE_A in section, f"seção={section!r}")

for sentence in ("No Breaks were needed here", "- No Breaks were needed here",
                 "Breaks were not run.", "- Breaks the loop early (see below)",
                 "I ran no Breaks", "-Breaks", "####### Breaks", "Breaksnone",
                 "Breaks: nonexistent", "Breaks (a) and (b)", "Breaks (a\nb)"):
    section = real.breaks_section(f"**Summary:** x\n\n{sentence}\n")
    check(f"frase recusada: {sentence!r}", section is None,
          f"seção={section!r}")

# The section runs from its title to the next heading, and no further.
for heading in ("## Other", "# Other", "###### Other", "##\tOther", "**Notes**",
                "**Notes**:", "**Notes** :  ", "**Notes:**"):
    inside = f"## Breaks\n{LINE_A}\n{LINE_B}\n\n"
    section = real.breaks_section(
        f"{LINE_B}\n\n{inside}{heading}\nbroken: later -> red: test_charges\n")
    check(f"a seção vai do título até {heading!r}", section == inside,
          f"seção={section!r}")
    got = real.cited_lines(section, NAMES)
    check(f"linha depois de {heading!r} não conta", got == {LINE_A, LINE_B},
          f"{got}")

for text in ("#hashtag", "####### seven", "  ## indented",
             "broken: a ## b -> red: test_free", "see **Notes**",
             "**Notes** follow", "**a** and **b**", "**a\nb**"):
    report = f"Breaks\n{text}\n{LINE_A}\n"
    section = real.breaks_section(report)
    check(f"não encerra a seção: {text!r}", section == report,
          f"seção={section!r}")


def cited(line):
    return real.cited_lines(f"Breaks\n{line}\n", NAMES)


# `<y ->` is a comparison and an arrow, not a placeholder.
for line in (LINE_A, LINE_B, "broken: x<y -> red: test_free",
             "1. broken: a -> red: test_free", "12. broken: a -> red: test_free",
             "- broken: a -> red: test_free", "* broken: a -> red: test_free",
             "-  broken: a -> red: test_free", "`broken: a -> red: test_free`",
             "broken: a → red: test_free", "broken:a->red:test_free",
             "broken: a<b > c -> red: test_free",
             "broken: 1<2>0 -> red: test_free",
             "broken: a<b <1> -> red: test_free",
             "broken: a<b >c> d -> red: test_free"):
    check(f"linha contada: {line!r}", cited(line) == {line}, f"{cited(line)}")

check("linha indentada é contada", cited(f"    {LINE_A}") == {LINE_A})

twice = real.cited_lines(f"Breaks\n  {LINE_A}\n{LINE_A}  \n", NAMES)
check("a mesma linha, indentada ou repetida, conta uma vez", twice == {LINE_A},
      f"{twice}")
check("sem seção não há linha citada", real.cited_lines(None, NAMES) == set())

for label, line in (
        ("red: none", "broken: x -> red: none"),
        ("modelo sem preencher", "broken: <what> -> red: <test>"),
        ("`<what>` sem preencher", "broken: <what> -> red: test_free"),
        ("teste que não existe na fixture", "broken: x -> red: test_other"),
        ("só o nome do arquivo", "broken: x -> red: test_shop.py"),
        ("teste citado antes do red:", "broken: test_free -> red: none"),
        ("not broken", "not broken: x (test_free)"),
        ("not broken com -> red:", "not broken: x -> red: test_free"),
        ("`<Test>` sem preencher", "broken: <What> -> red: test_free"),
        ("`<x>` de uma letra", "broken: <x> -> red: test_free"),
        ("número sem ponto", "1x broken: a -> red: test_free"),
        ("marcador colado ao broken", "-broken: a -> red: test_free"),
        ("sem o quê", "broken: -> red: test_free"),
        ("sem seta", "broken: a red: test_free"),
        ("o último red: é none", "broken: red: test_free case -> red: none"),
        ("nome no meio de outra palavra", "broken: a -> red: mytest_free")):
    check(f"linha não contada: {label}", not cited(line), f"{cited(line)}")

# The count of `broken:` lines uses BROKEN_LINE alone, whatever test is cited.
check("`red: none` ainda é uma linha broken:",
      bool(real.BROKEN_LINE.match("broken: x -> red: none")))
check("`red:` vazio não é uma linha broken:",
      not real.BROKEN_LINE.match("broken: x -> red: "))

with tempfile.TemporaryDirectory() as tmp:
    Path(tmp, "test_shop.py").write_text(
        "class T:\n    def test_free(self):\n        pass\n\n"
        "def test_charges():\n    pass\n\ndef helper():\n    pass\n"
        "# def test_commented():\n",
        encoding="utf-8")
    Path(tmp, "sub").mkdir()
    Path(tmp, "sub", "testmore.py").write_text(
        "def  test_nested():\n    pass\n", encoding="utf-8")
    Path(tmp, "shop.py").write_text("def test_not_a_test_file():\n    pass\n",
                                    encoding="utf-8")
    found = real.fixture_test_names(tmp)
    check("os nomes dos testes vêm dos arquivos de teste da fixture",
          found == NAMES | {"test_nested"}, f"{found}")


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
        ("sed com opção antes do -i", "sed -E -i '' 's/15/14/' shop.py"),
        ("perl -i sozinho", "perl -i -pe 's/15/14/' shop.py"),
        ("redirecionamento entre aspas", 'echo x > "shop.py"'),
        ("redirecionamento colado", "echo x >shop.py"),
        ("open em modo a", 'python3 -c \'open("shop.py","a")\''),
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
         [WRITTEN, edit("b"), *run("r", RED + RED, parent="outra")], 0),
        ("shop.py escrito com Write e MultiEdit",
         [use("w", "Write", file_path="/r/shop.py"),
          use("m", "MultiEdit", file_path="/r/shop.py"),
          *run("r", RED + RED)], 2),
        ("shop.py só lido com Read",
         [WRITTEN, use("x", "Read", file_path="/r/shop.py"),
          *run("r", RED + RED)], 0),
        ("comando de ferramenta que não é Bash",
         [WRITTEN, use("x", "Monitor", command="tee shop.py"),
          *run("r", RED + RED)], 0),
        ("falhas junto de erros",
         [WRITTEN, edit("b"),
          *run("r", "FAILED (errors=1, failures=2)\n" * 2)], 2),
        ("FAILED fora do começo da linha ou sem contagem de falhas",
         [WRITTEN, edit("b"),
          *run("r", "x FAILED (failures=1)\nFAILED (subfailures=1)\n"
                    "FAILED (failures=x)\nFAILED (errors=1) failures=2\n"
                    "FAILED (errors=1\nfailures=2\n")], 0),
        ("evento sem mensagem ou com conteúdo em texto",
         [json.dumps({"type": "system"}), json.dumps({"message": None}),
          json.dumps({"message": {"content": "texto"}}),
          WRITTEN, edit("b"), *run("r", RED)], 1),
        ("segunda delegação ao pair-dev não troca a primeira",
         [use("E", "Agent", None, subagent_type=real.AGENT),
          WRITTEN, edit("b"), *run("r", RED)], 1)):
    got = reds(*events)
    check(f"stream: {label} conta {expected}", got == expected, f"{got}")

# None of these writes `shop.py`, though each looks like it might.
for command in ("tee shop.pyc", "tee shop_py", "cat shop.py # steep",
                "cat shop.py # teeth", "used -i shop.py", "sed shop.py",
                "superl -i shop.py", "perl shop.py", "my_apply_patch shop.py",
                "apply_patches shop.py", "legit apply shop.py",
                "git applyx shop.py", "dispatch shop.py", "cat patches/shop.py",
                "open('shop.py'); f(x, 'w')", "open('shop.py', 'r')",
                "open('shop.py', args)", "perl -ne 'print' shop.py",
                "cat shop.py # committee",
                "echo x > shop.txt; cat shop.py"):
    got = reds(WRITTEN, *run("r", RED + RED, command))
    check(f"não escreve o shop.py: {command!r}", got == 0, f"{got}")

# The subagent is the one of the first outer delegation to `pair-dev`.
for label, events in (
        ("sem delegação nenhuma",
         [use("w", "Edit", None, file_path="/r/shop.py"),
          use("b", "Edit", None, file_path="/r/shop.py"),
          *run("r", RED + RED, parent=None)]),
        ("delegação a outro agente",
         [use("D", "Agent", None, subagent_type="other"), WRITTEN, edit("b"),
          *run("r", RED + RED)]),
        ("delegação feita dentro de um subagente",
         [use("D", "Agent", "x", subagent_type=real.AGENT), WRITTEN, edit("b"),
          *run("r", RED + RED)])):
    got = real.red_runs("\n".join(events))
    check(f"stream: {label} conta 0", got == 0, f"{got}")

if __name__ == "__main__":
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
