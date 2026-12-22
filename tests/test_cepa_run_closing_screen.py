#!/usr/bin/env python3
"""cepa-run — the closing screen says what happened, what is pending and what to
run (feedback fb-20261126-4 and fb-20261126-6, run all/2026-11-26-0838).

In that run one item had 39 commits on a side branch, the supervisor's full build
rejected it on two tests, and the screen said `RED (exited 1)`, `0 commit(s)`,
"1 owner question(s)" (the analysis said 2 decisions and 4 tasks) and, for the
commit of the run records, git's generic hint instead of the cause. Contract:

  - the screen ends with three lines (CS-2 of
    docs/spec/fechamento-do-run-por-sessao.md): delivered, stuck and the command
    that opens the closing session (`cepa run close <queue>/<run>`); the old
    "Next" panel and the `What happened:` / `Pending for you:` / `Run now:` block
    are gone, with or without analysis;
  - a build rejection shows the failed tests and the first line of each, read
    from the build output in the `.log` (Maven surefire, pytest, unittest, this
    repo's `FAIL` lines; the last lines when nothing matches);
  - the commit count separates the run branch from what was kept apart, off it;
  - the commit of the run records leaves out what git ignores, says which and
    why, and the by-hand command it suggests exits 0 in a repo that ignores
    `.claude/*` with the queue file tracked.

Run with `python3 tests/test_cepa_run_closing_screen.py`.
"""

import contextlib
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
from test_cepa_until import check, fake_claude, item, ledger_of, build_repo, run_until  # noqa: E402
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402

FAILURES = base.FAILURES

LONG_ID = "etapa-1-c1-49-sugestao-de-especialidade-do-medico-pelo-cbo"
SURE_FIRE = ("[ERROR]   RotasSimuladasMarcaE2ETest.contagemDoContrato:89 "
             "operacoes do contrato ==> expected: <59> but was: <63>")
# Fake full build: red, in Maven's words, when the item left `quebra.txt`.
MAVEN_VERIFY = (f"if [ -f quebra.txt ]; then echo '[INFO] Running tests'; "
                f"echo '[ERROR] Failures: '; echo '{SURE_FIRE}'; "
                "echo '[ERROR]   OutroE2ETest.passo1:12 rotas ==> expected: <59> "
                "but was: <63>'; echo '[ERROR] Tests run: 2111, Failures: 2'; "
                "exit 1; fi")

REVIEW = ("# run review\\n\\nThe item is finished on a side branch.\\n\\n"
          "**For you:** 2 decisions and 4 tasks.\\n\\n### Technical detail\\n\\nx\\n\\n"
          "```json cepa-decisoes\\n{\\\"itens\\\": []}\\n```")

WITH_REVIEW = (
    "if any('run-review' in a for a in ARGS):\n"
    f"    print('{REVIEW}')\n"
    "    sys.exit(0)\n"
    + WORKS)


def red_run(tmp, analysis=True):
    root = build_repo(tmp, [item(LONG_ID)])
    binv = fake_claude(tmp, WITH_REVIEW)
    args = ["--for", "2h", "--verify", MAVEN_VERIFY]
    if analysis:
        args.append("--com-analise")
    p, _ = run_until(root, binv, plan_of(root), args,
                     extra_env={"FAKE_QUEBRA": LONG_ID, "COLUMNS": "80"})
    branch = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]["branch"]
    return root, p, branch


def end_lines(out):
    """The last three non-empty lines of the screen: the end of the run (CS-2)."""
    return [l.strip() for l in out.splitlines() if l.strip()][-3:]


def check_three_lines(label, out, run_id, delivered, stuck):
    last = end_lines(out)
    check(f"{label}: a tela termina em três linhas, com a contagem de entregues",
          len(last) == 3 and last[0] == f"Delivered: {delivered} item(s)", str(last))
    check(f"{label}: ...a de travados",
          len(last) == 3 and last[1] == f"Stuck: {stuck} item(s)", str(last))
    check(f"{label}: ...e o comando que abre a sessão de fechamento",
          len(last) == 3 and last[2] == f"Closing session: cepa run close fila/{run_id}",
          str(last))
    for gone in ("── Next", "What happened:", "Pending for you", "Run now:"):
        check(f"{label}: a tela não traz {gone!r}", gone not in out,
              out[max(out.find(gone) - 200, 0):out.find(gone) + 300])


def test_red_item_ends_in_three_lines():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, branch = red_run(tmp)
        out = p.stdout
        run_id = branch.split("/", 1)[1]
        check_three_lines("vermelho", out, run_id, 0, 1)
        check("a contagem separa branch da run e o que ficou à parte",
              "commits: 0 on the run branch" in out
              and "kept apart, off the run branch" in out
              and "side branch(es)" not in out, out[-2500:])
        check("a linha do branch da run não diz mais 'no commits, removed'",
              "no commits, removed" not in out, out)


def test_without_the_analysis_the_end_is_the_same_three_lines():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, branch = red_run(tmp, analysis=False)
        out = p.stdout
        check_three_lines("sem análise", out, branch.split("/", 1)[1], 0, 1)
        check("...e a tela não fala da análise que falta",
              "the analysis is missing" not in out, out[-1500:])


def test_the_failed_tests_and_their_first_line_are_on_the_screen():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, branch = red_run(tmp)
        out = p.stdout
        check("o painel traz o teste que falhou e a mensagem",
              "RotasSimuladasMarcaE2ETest.contagemDoContrato:89" in out
              and "expected: <59> but was: <63>" in out, out[-3000:])
        check("...e diz quantos testes falharam",
              "2 test(s) failed in the full build" in " ".join(out.split()),
              out[-3000:])
        events = [e for e in ledger_of(root) if e["evento"] == "verify_vermelho"]
        check("o registro grava as linhas da falha",
              events and any("expected: <59>" in l for l in events[0].get("falhas", [])),
              str(events))


def test_failure_extraction_styles():
    import importlib.machinery
    import importlib.util
    path = str(base.CEPA_UNTIL)
    loader = importlib.machinery.SourceFileLoader("cepa_run_mod", path)
    spec = importlib.util.spec_from_loader("cepa_run_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    n, lines, found = mod.build_failures(
        "[ERROR] Failures: \n[ERROR]   A.b:89 msg ==> expected: <1> but was: <2>\n"
        "[ERROR]   A.b:89 msg ==> expected: <1> but was: <2>\n"
        "[ERROR]   C.d:5 other\n[ERROR] Tests run: 3\n")
    check("surefire: dois testes, sem repetir", n == 2 and found
          and lines[0].startswith("A.b:89"), str((n, lines)))
    n, lines, found = mod.build_failures(
        "..F\n=== short test summary info ===\n"
        "FAILED tests/test_x.py::test_y - AssertionError: 1 != 2\n1 failed\n")
    check("pytest", n == 1 and lines == [
        "FAILED tests/test_x.py::test_y - AssertionError: 1 != 2"], str(lines))
    n, lines, found = mod.build_failures(
        "FAIL: test_a (mod.Case)\n----\nTraceback (most recent call last):\n"
        '  File "x.py", line 3\nAssertionError: 1 != 2\n\nRan 1 test\n')
    check("unittest: nome e a linha do erro", n == 1 and lines == [
        "FAIL: test_a (mod.Case): AssertionError: 1 != 2"], str(lines))
    n, lines, found = mod.build_failures("  ok  a\nFAIL  caso b  detalhe\n")
    check("script do repo: linha FAIL", n == 1 and lines == ["FAIL  caso b  detalhe"],
          str(lines))
    n, lines, found = mod.build_failures("one\n\ntwo\nthree\nfour\nfive\nsix\nseven\n")
    check("sem padrão: as últimas linhas, em número limitado",
          not found and lines == ["two", "three", "four", "five", "six", "seven"],
          str(lines))


# ── the commit of the run records leaves out what git ignores ────────────────

def ignoring_repo(tmp):
    root = build_repo(tmp, [item("a1")])
    (root / ".gitignore").write_text(".claude/*\n", encoding="utf-8")
    git = lambda *a: subprocess.run(["git", *a], cwd=root, capture_output=True,  # noqa: E731
                                    text=True)
    git("add", ".gitignore")
    git("-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "ignore")
    return root


def test_commit_leaves_out_the_ignored_records_and_says_which():
    with tempfile.TemporaryDirectory() as tmp:
        root = ignoring_repo(tmp)
        binv = fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
        p, _ = run_until(root, binv, plan_of(root), ["--for", "2h"])
        out = p.stdout + p.stderr
        files = subprocess.run(["git", "show", "--name-only", "--format=", "HEAD"],
                               cwd=root, capture_output=True, text=True).stdout.split()
        check("o commit leva só a fila, que é versionada",
              files == [".claude/programs/fila/plan.yaml"], str(files))
        check("a tela diz o que ficou de fora e por quê",
              "left out of the commit because git ignores them" in out
              and ".jsonl" in out and ".gitignore:1: .claude/*" in out, out[-900:])
        check("a dica genérica do git não vira motivo",
              "advice.addIgnoredFile" not in out, out[-900:])


def test_refused_commit_suggests_a_command_that_runs_with_exit_0():
    with tempfile.TemporaryDirectory() as tmp:
        root = ignoring_repo(tmp)
        hook = root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\necho 'lint: 3 erros' >&2\nexit 1\n")
        hook.chmod(0o755)
        binv = fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
        p, _ = run_until(root, binv, plan_of(root), ["--for", "2h"])
        out = p.stdout + p.stderr
        marker = "to commit by hand: "
        cmds = [l.split(marker, 1)[1].strip() for l in out.splitlines() if marker in l]
        check("a tela traz o comando manual", len(cmds) == 1, out[-900:])
        check("o comando não nomeia arquivo ignorado",
              bool(cmds) and ".jsonl" not in cmds[0] and "plan.yaml" in cmds[0],
              cmds)
        check("o motivo é o do hook, não a dica do git",
              "lint: 3 erros" in out and "advice.addIgnoredFile" not in out,
              out[-900:])
        hook.unlink()
        r = subprocess.run(["sh", "-c", cmds[0]], cwd=tmp, capture_output=True,
                           text=True) if cmds else None
        check("o comando sai com 0", r is not None and r.returncode == 0,
              r and (r.stdout + r.stderr))


def test_pair_check_with_a_green_middle_keeps_the_failure_of_the_red_build():
    """Pair a2+a3 red twice, the middle commit green, a3 returned: the last section
    of the `.log` is then the GREEN middle build, and the screen and the event
    must still name the test of the pair's red build."""
    import test_cepa_run_pair_verify as pv
    original = pv.FAKE_SUITE
    pv.FAKE_SUITE = original.replace(
        "    print('com falha: 1')\n",
        "    print('FAIL  caso-do-par  expected 59 but was 63')\n"
        "    print('com falha: 1')\n")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, p, seen, led = pv.run(tmp, ["a1", "a2", "a3"], breaks="a3")
    finally:
        pv.FAKE_SUITE = original
    full = p.stdout
    out = " ".join(full[full.find("Why the full build failed"):
                        full.find("\nDelivered:", full.find("Why the full build failed"))].split())
    check("o meio ficou verde e a3 voltou",
          pv.ev(led, "volta_vermelha", id="a3")
          and not pv.ev(led, "volta_vermelha", id="a2"), str(led)[-600:])
    check("a tela nomeia o teste que falhou no build do par",
          "FAIL caso-do-par expected 59 but was 63" in out
          and "no test name found" not in out, out[-1800:])
    events = pv.ev(led, "verify_vermelho", id="a3")
    check("o evento grava a mesma falha",
          events and any("caso-do-par" in l for l in events[0].get("falhas", [])),
          str(events))


def test_auto_landed_run_ends_in_three_lines_and_offers_no_land_command():
    from test_cepa_until_auto_land import with_origin
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", "true", "--no-analysis",
                          "--auto-land"])
        branch = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]["branch"]
        check_three_lines("auto-land", p.stdout, branch.split("/", 1)[1], 1, 0)
        check("...não diz 'not merged' nem manda rodar land",
              "not merged" not in p.stdout and "cepa run land" not in p.stdout[
                  p.stdout.find("Delivered:"):], p.stdout[-1200:])


# ── the "no progress" count is about items, not about failed test files ──────

def _no_progress_counts(root, p):
    end = [e for e in ledger_of(root) if e["evento"] == "run_end"][0]
    out = re.sub(r"\x1b\[[0-9;]*m", "", p.stdout)
    shown = re.findall(r"(\d+) no progress ·", out)
    return end, shown


def test_a_green_build_after_an_item_with_no_progress_keeps_it_counted():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        # a1 is left untouched (one attempt, then `blocked`); a2 is delivered.
        body = "if primeiro_pendente() == 'a1':\n    sys.exit(0)\n" + WORKS
        binv = fake_claude(tmp, body)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--attempts-per-item", "1",
                          "--verify", "true"], extra_env={"COLUMNS": "160"})
        end, shown = _no_progress_counts(root, p)
        check("a2 is delivered with a green build",
              end["com_progresso"] == 1
              and any(e["evento"] == "verify" and e["verde"] for e in ledger_of(root)),
              str(end))
        check("run_end counts the item with no progress",
              end["sem_progresso"] == 1, str(end))
        check("the screen says 1 no progress", shown == ["1"],
              f"{shown} {p.stdout[-2000:]}")


def test_failed_test_files_of_a_red_build_are_not_items_with_no_progress():
    import test_cepa_run_repeat_failed as rf
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen = rf.run_with_suite(
            tmp, "com falha: 2\n  - tests/test_a.py\n  - tests/test_b.py", second_rc=1)
        end, shown = _no_progress_counts(root, p)
        check("the build went red naming the failed files",
              any(e.get("arquivos") == ["tests/test_a.py", "tests/test_b.py"]
                  for e in ledger_of(root) if e["evento"] == "verify"), str(seen))
        check("run_end counts no item with no progress",
              end["sem_progresso"] == 0, str(end))
        check("the screen says 0 no progress", shown == ["0"],
              f"{shown} {p.stdout[-2000:]}")


def test_real_run_with_open_question_and_an_analysis_of_nothing():
    review = ("# run review\\n\\n**For you:** nothing.\\n\\n### Technical detail\\n\\nx")
    body = ("if any('run-review' in a for a in ARGS):\n"
            f"    print('{review}')\n    sys.exit(0)\n" + WORKS)
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(LONG_ID)])
        binv = fake_claude(tmp, body)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", MAVEN_VERIFY, "--com-analise"],
                         extra_env={"FAKE_QUEBRA": LONG_ID, "COLUMNS": "80"})
        branch = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]["branch"]
        check_three_lines("análise 'nothing'", p.stdout, branch.split("/", 1)[1], 0, 1)


def test_left_out_note_gives_each_rule_and_prints_once():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("cepa_run_mod3", str(base.CEPA_UNTIL))
    spec = importlib.util.spec_from_loader("cepa_run_mod3", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    said = []
    mod.LEFT_OUT.extend([("a.jsonl", ".gitignore:1: .claude/*"),
                         ("b.md", ".git/info/exclude:2: *.md")])
    mod.note_left_out(said.append)
    mod.LEFT_OUT.extend([("a.jsonl", ".gitignore:1: .claude/*")])
    mod.note_left_out(said.append)
    check("uma nota só, com a regra de cada arquivo",
          len(said) == 1 and "a.jsonl (rule .gitignore:1: .claude/*)" in said[0]
          and "b.md (rule .git/info/exclude:2: *.md)" in said[0], str(said))


# Stands in for `cepa-run` so that its stdout and stderr are a real terminal: the
# color is then the one the run decides by itself. stdin stays closed, so the run
# asks nothing. argv[1] is the real script.
ON_TERMINAL = """\
import os, pty, subprocess, sys
env = dict(os.environ, TERM="xterm")
for name in ("NO_COLOR", "CEPA_RUN_COLOR", "HC_TERMINAL_ID"):
    env.pop(name, None)
master, slave = pty.openpty()
p = subprocess.Popen([sys.executable] + sys.argv[1:], stdin=subprocess.DEVNULL,
                     stdout=slave, stderr=slave, env=env)
os.close(slave)
while True:
    try:
        chunk = os.read(master, 4096)
    except OSError:
        break
    if not chunk:
        break
    sys.stdout.buffer.write(chunk)
sys.exit(p.wait())
"""


@contextlib.contextmanager
def on_terminal():
    """Every `run_until` inside runs `cepa run` on a pty."""
    real = base.CEPA_UNTIL
    with tempfile.TemporaryDirectory() as tmp:
        wrapper = Path(tmp) / "on_terminal.py"
        wrapper.write_text(f"import sys\nsys.argv.insert(1, {str(real)!r})\n"
                           + ON_TERMINAL)
        base.CEPA_UNTIL = wrapper
        try:
            yield
        finally:
            base.CEPA_UNTIL = real


def _no_progress_paint(out):
    """(SGR codes right before it, number) of each `N no progress` of the header."""
    return re.findall(r"((?:\x1b\[[0-9;]*m)*)(\d+) no progress", out)


RED = "\x1b[31m"


def test_on_a_color_terminal_an_item_with_no_progress_is_counted_in_red():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        body = "if primeiro_pendente() == 'a1':\n    sys.exit(0)\n" + WORKS
        binv = fake_claude(tmp, body)
        with on_terminal():
            p, _ = run_until(root, binv, plan_of(root),
                             ["--for", "2h", "--attempts-per-item", "1",
                              "--verify", "true"], extra_env={"COLUMNS": "160"})
        end, shown = _no_progress_counts(root, p)
        check("one item with no progress, then one delivered",
              end["sem_progresso"] == 1 and end["com_progresso"] == 1, str(end))
        check("1 no progress is painted red",
              _no_progress_paint(p.stdout) == [(RED, "1")],
              repr(p.stdout[-2000:]))


def test_on_a_color_terminal_zero_items_with_no_progress_is_not_red():
    import test_cepa_run_repeat_failed as rf
    with tempfile.TemporaryDirectory() as tmp:
        with on_terminal():
            root, p, seen = rf.run_with_suite(
                tmp, "com falha: 2\n  - tests/test_a.py\n  - tests/test_b.py",
                second_rc=1)
        end, shown = _no_progress_counts(root, p)
        check("the build went red naming the failed files",
              any(e.get("arquivos") == ["tests/test_a.py", "tests/test_b.py"]
                  for e in ledger_of(root) if e["evento"] == "verify"), str(seen))
        check("the screen has color (the stuck item is red)",
              RED + "1 stuck" in p.stdout, repr(p.stdout[-2000:]))
        paint = _no_progress_paint(p.stdout)
        check("0 no progress is shown and is not red",
              [n for _, n in paint] == ["0"] and RED not in paint[0][0],
              f"{paint} {p.stdout[-2000:]!r}")


def main():
    print("cepa-run — tela de fechamento\n")
    wanted = set(sys.argv[1:])
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn) and (not wanted or name in wanted):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
