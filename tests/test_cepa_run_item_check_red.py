#!/usr/bin/env python3
"""cepa-run — a red item check gives the item back
(CS-5, spec docs/spec/full-build-per-batch.md).

The test the spec names for CS-5 stays in test_cepa_run_batch_verify.py, with
the helpers of a checked run.

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_item_check_red`.
"""

import json
import shlex
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, build_repo, check, fake_claude, item, ledger_of, run_until)
from test_cepa_until_run_branch import (  # noqa: E402
    _commits, git, plan_of, status)
from test_cepa_run_pair_verify import ev  # noqa: E402
from test_cepa_run_batch_verify import WORKS_CHANGES, run_checked  # noqa: E402
from test_cepa_run_item_check import load_run  # noqa: E402

# The breaker stops the run at the first red return, so the item stays as the
# supervisor left it.
ONE = ["--max-failures", "1"]


def full_builds(seen):
    return [c["files"] for c in seen if not c["argv"]]


def outcomes(root):
    """{id: (desfecho, texto)} of the run's final state."""
    d = root / ".claude" / "programs" / "fila" / "until"
    return {i["id"]: (i["desfecho"], i["texto"])
            for f in sorted(d.glob("*.estado.json"))
            for i in json.loads(f.read_text()).get("itens") or []}


def test_cs5_the_returned_item_is_pending_with_the_note():
    with tempfile.TemporaryDirectory() as tmp:
        # The green build of a1 prints a line shaped like a failure: it must
        # not pass for one of the check's.
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], args=ONE,
            suite_text="#!/bin/sh\necho 'FAIL  linha do build  verde'\n",
            quick="test ! -f a2.txt || { echo 'FAIL  meu caso  quebrou'; exit 3; }\n")
        a2 = status(root, "a2")
        note = a2.get("evidence") or ""
        side = (ev(led, "volta_vermelha", id="a2") or [{}])[0].get("lateral")
        check("a2 volta a `pending`", a2["status"] == "pending", str(a2))
        check("a nota diz o que falhou e onde estão os commits",
              side and side in note and "item check" in note
              and "test ! -f a2.txt" in note and "exited 3" in note, note)
        check("e não fala em build completo que não rodou",
              "full build" not in note and "2nd build" not in note, note)
        red = ev(led, "verify_vermelho", id="a2")
        check("o registro traz as falhas da saída da checagem",
              len(red) == 1 and red[0]["falhas"] == ["FAIL  meu caso  quebrou"],
              str(red))
        said = outcomes(root).get("a2") or ("", "")
        check("o resumo diz que a2 voltou à fila, não que travou",
              said[0] == "volta-vermelha"
              and "went back to `pending`" in said[1], str(said))
        end = ev(led, "run_end")[0]
        check("a2 não conta como entregue: só a1",
              end["entregues"] == 1, str(end))
        check("a tela diz que o item voltou pela checagem",
              "item check NOT green (exited 3); a2 goes back" in p.stdout
              and "red return 1/2 (item check exited 3)" in p.stdout,
              p.stdout[-3000:])
        check("o painel final não culpa o build completo",
              "Why the item check failed" in p.stdout
              and "Why the full build failed" not in p.stdout
              and "failed in the item check (exited 3)" in " ".join(p.stdout.split()),
              p.stdout[-3000:])


def test_cs5_the_second_return_blocks_and_the_note_names_the_check():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick="test ! -f a2.txt\n")
        a2 = status(root, "a2")
        note = a2.get("evidence") or ""
        impede = (a2.get("owner_summary") or {}).get("impede") or ""
        check("na segunda volta a nota pede para conferir o card, pela checagem",
              a2["status"] == "blocked"
              and "Review before the item check" in note, str(a2))
        check("o que impede, em palavras simples, é a checagem e não a suíte",
              "check of the files it changed failed" in impede
              and "test suite" not in impede, str(a2))
        check("sem linha de falha na saída, o painel ainda nomeia a checagem",
              "a2: the item check failed" in p.stdout, p.stdout[-3000:])


def test_cs5_a_red_build_and_a_red_check_are_both_named_in_the_panel():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick="test ! -f a2.txt\n",
            args=["--max-failures", "10"], env={"FAKE_QUEBRA": "a1"})
        check("o painel nomeia o build completo e a checagem",
              "Why the full build and the item check failed" in p.stdout
              and status(root, "a1")["status"] == "blocked"
              and status(root, "a2")["status"] == "blocked",
              p.stdout[-3000:])


def test_cs5_a_red_matched_test_returns_the_item_and_the_batch_stays_open():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2", "a3"], tests=("test_quebra.py",), args=ONE,
            quick="true\n", env={"FAKE_MUDA": "a3=quebra.txt"})
        note = status(root, "a3").get("evidence") or ""
        check("o teste casado vermelho devolve a3",
              status(root, "a3")["status"] == "pending"
              and "tests/test_quebra.py" in note, note)
        check("a nota nomeia o comando que falhou, não o quick-check verde",
              "item check (`tests/run-all.sh tests/test_quebra.py`)" in note,
              note)
        check("o lote aberto (a2) é conferido no fim, sem os commits de a3",
              full_builds(seen) == [["a1.txt"], ["a1.txt", "a2.txt"]]
              and ev(led, "verify", id="a2", adiado=True, verde=True)
              and status(root, "a2")["status"] == "done",
              str(seen) + str(led))


def test_cs5_without_verify_a_red_check_still_returns_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="exit 3\n", args=[*ONE, "--no-verify"])
        note = status(root, "a1").get("evidence") or ""
        check("com --no-verify o item volta, sem citar build",
              status(root, "a1")["status"] == "pending" and not seen
              and "item check" in note and "build" not in note, note + str(seen))


# a3 rewrites a1's commit before its own work: the start of a3 is no longer an
# ancestor of the branch, so its commits cannot be taken off.
WORKS_REWRITES = WORKS_CHANGES.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == 'a3':\n"
    "    import subprocess as _sp\n"
    "    _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "             'commit', '-q', '--amend', '-m', 'reescrito'], check=True)\n", 1)


def test_cs5_commits_that_cannot_be_taken_off_stop_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2", "a3", "a4"], quick="test ! -f a3.txt\n",
            body=WORKS_REWRITES)
        end = ev(led, "run_end")[0]
        check("o run para, dizendo que foi a checagem do item",
              end["motivo"] == "verify-vermelho"
              and "item check of a3" in end["detalhe"]
              and not ev(led, "item_start", id="a4"), str(end))
        a3 = status(root, "a3")
        note = a3.get("evidence") or ""
        check("a3 fica `blocked`", a3["status"] == "blocked", str(a3))
        check("a nota diz que foi a checagem, sem citar build completo",
              "item check" in note and "full build" not in note, note)
        said = outcomes(root).get("a3") or ("", "")
        check("o item que parou o run tem a linha dele no resumo",
              said[0] == "travado"
              and "red item check exited 1" in said[1]
              and "still on the run branch" in said[1], str(said))
        check("o lote aberto não é conferido e fica registrado assim",
              [e["id"] for e in ev(led, "verify_adiado_sem_conferir")] == ["a2"]
              and full_builds(seen) == [["a1.txt"]], str(led) + str(seen))


# b reopens a2 while a2 waits for the batch's build; a2's 2nd try commits
# again, on top of its own first commit.
WORKS_REOPENS_LAST = WORKS_CHANGES.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == 'b':\n"
    "    marca('a2', status='pending')\n"
    "    marca(ident, status='blocked', evidence='ok')\n"
    "    sys.exit(0)\n"
    "if ident == 'a2' and os.path.exists('a2.txt'):\n"
    "    import subprocess as _sp\n"
    "    open('a2.txt', 'a').write(' de novo')\n"
    "    _sp.run(['git', 'add', '-A'], check=True)\n"
    "    _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "             'commit', '-qm', 'a2'], check=True)\n"
    "    marca(ident, status='done', evidence='ok')\n"
    "    sys.exit(0)\n", 1)


def test_cs5_a_reopened_item_still_waiting_in_the_batch_is_returned_whole():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2", "b"], body=WORKS_REOPENS_LAST,
            quick="! grep -q 'de novo' a2.txt 2>/dev/null\n")
        back = ev(led, "volta_vermelha", id="a2")
        side = back[0]["lateral"] if back else None
        check("a2 volta, com os dois commits na branch lateral",
              len(back) == 1 and back[0]["status"] == "pending"
              and git(root, "log", "-2", "--format=%s", side).split() == ["a2", "a2"],
              str(back) + p.stdout[-1500:])
        check("o a2 antigo sai do lote: o refeito entra como o primeiro dele",
              [(e["id"], e["lote"]) for e in ev(led, "verify_adiado")]
              == [("a2", 1), ("a2", 1)]
              and full_builds(seen) == [["a1.txt"], ["a1.txt", "a2.txt"]]
              and status(root, "a2")["status"] == "done", str(led) + str(seen))


# What Gradle prints when no test of a task matches its `--tests` filters (an
# abstract base class, a test annotation such as `SlowTest`). The line matched
# is "> No tests found for given includes: [<filter>](--tests filter)".
NO_TESTS = """\
* What went wrong:
Execution failed for task ':app:test'.
> No tests found for given includes: [AbstractRepositoryTest](--tests filter)
"""
FAILING = """\
* What went wrong:
Execution failed for task ':app:integrationTest'.
> There were failing tests. See the report at: file:///x/index.html
"""


def gradle_output(*blocks):
    head = (f"FAILURE: Build completed with {len(blocks)} failures.\n\n"
            if len(blocks) > 1 else "FAILURE: Build failed with an exception.\n\n")
    return head + "\n* Try:\n> Run with --scan.\n\n".join(blocks) + "\nBUILD FAILED in 5s\n"


ABSTRACT = "app/src/test/java/p/AbstractRepositoryTest.java"
FOO_IT = "app/src/integrationTest/java/p/FooIT.java"


def run_gradle(tmp, output, changed, quick=None, env=None, hang=False):
    """A run with `--verify "./gradlew build"` over a fake `gradlew`: the full
    build is green; a run filtered with `--tests` prints `output` and exits 1
    (`hang`: and then does not finish)."""
    root = build_repo(tmp, [item("a1")])
    calls = Path(tmp) / "gradle-calls"
    tool = root / "gradlew"
    tool.write_text(
        "#!/usr/bin/env python3\n"
        "import json, sys, time\n"
        f"open({str(calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if '--tests' in sys.argv:\n"
        f"    print({output!r}, flush=True)\n"
        + ("    time.sleep(90)\n" if hang else "") +
        "    sys.exit(1)\n"
        "print('BUILD SUCCESSFUL')\n")
    tool.chmod(0o755)
    if quick is not None:
        (root / ".claude").mkdir(exist_ok=True)
        (root / ".claude" / "quick-check").write_text(quick)
    _commits(root, "build tool")
    binv = fake_claude(tmp, WORKS_CHANGES)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", "./gradlew build", *ONE],
                     extra_env={"FAKE_MUDA": ",".join(f"a1={f}" for f in changed),
                                **(env or {})},
                     timeout=300)
    seen = ([json.loads(l) for l in calls.read_text().splitlines()]
            if calls.exists() else [])
    return root, p, seen, ledger_of(root)


def test_cs5_gradle_finding_no_test_for_the_filters_is_not_a_red_check():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_gradle(tmp, gradle_output(NO_TESTS), [ABSTRACT])
        check("o gradle rodou só a classe sem teste, sem `--continue`",
              [":app:test", "--tests", "AbstractRepositoryTest"] in seen, str(seen))
        check("sem volta vermelha: a1 é entregue, com o build completo",
              not ev(led, "volta_vermelha") and status(root, "a1")["status"] == "done"
              and ev(led, "verify", id="a1", verde=True), str(led))
        got = ev(led, "item_check", id="a1")
        check("o registro diz que não julgou: nem verde nem vermelho",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"].startswith("skipped: ")
              and "No tests found for given includes" in got[0]["motivo"], str(got))
        check("a tela diz que quem decide é o build completo",
              "item check of a1 skipped: " in p.stdout
              and "NOT green" not in p.stdout, p.stdout[-2000:])


def test_cs5_gradle_a_failing_test_beside_the_unmatched_filter_returns_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_gradle(
            tmp, gradle_output(NO_TESTS, FAILING), [ABSTRACT, FOO_IT])
        check("com duas tarefas o gradle roda as duas, mesmo com a primeira "
              "falhando",
              any("--continue" in c and "FooIT" in c
                  and "AbstractRepositoryTest" in c for c in seen), str(seen))
        check("o teste que falhou devolve o item",
              status(root, "a1")["status"] == "pending"
              and ev(led, "item_check", id="a1", verde=False), str(led))


def test_cs5_gradle_every_block_without_tests_is_not_a_red_check():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_gradle(
            tmp, gradle_output(NO_TESTS, NO_TESTS), [ABSTRACT, FOO_IT])
        check("duas tarefas sem teste: não julga",
              status(root, "a1")["status"] == "done"
              and ev(led, "item_check", id="a1", verde=None), str(led))


def test_cs5_gradle_a_red_with_no_failure_block_returns_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_gradle(tmp, "daemon disappeared", [ABSTRACT])
        check("saída sem a mensagem do gradle continua vermelha",
              status(root, "a1")["status"] == "pending", str(led))


def test_cs5_gradle_the_message_from_the_quick_check_is_still_red():
    with tempfile.TemporaryDirectory() as tmp:
        printed = gradle_output(NO_TESTS).splitlines()
        quick = "printf '%s\\n' " + " ".join(shlex.quote(l) for l in printed) + "; exit 1\n"
        root, p, seen, led = run_gradle(tmp, "", [ABSTRACT], quick=quick)
        check("só o comando dos testes casados tem essa leitura",
              status(root, "a1")["status"] == "pending", str(led))


def test_cs5_gradle_a_failure_block_with_no_cause_returns_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        unknown = "* What went wrong:\nSomething broke.\n"
        root, p, seen, led = run_gradle(tmp, gradle_output(unknown), [ABSTRACT])
        check("bloco sem causa reconhecida continua vermelho",
              status(root, "a1")["status"] == "pending", str(led))


def test_cs5_gradle_a_cut_run_stays_a_cut():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_gradle(
            tmp, gradle_output(NO_TESTS), [ABSTRACT], hang=True,
            env={"CEPA_ITEM_CHECK_CEILING": "5"})
        got = ev(led, "item_check", id="a1")
        check("cortado no teto, o motivo é o corte",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"] == "did not finish within the window", str(got))


def test_cs5_outside_gradle_the_message_is_still_red():
    with tempfile.TemporaryDirectory() as tmp:
        # A cepa suite test about Gradle prints the message and fails.
        suite = ("#!/usr/bin/env python3\nimport sys\n"
                 "if len(sys.argv) > 1:\n"
                 f"    print({gradle_output(NO_TESTS)!r})\n"
                 "    sys.exit(1)\n")
        root, p, seen, led = run_checked(
            tmp, ["a1"], tests=("test_quebra.py",), args=ONE, suite_text=suite,
            env={"FAKE_MUDA": "a1=quebra.txt"})
        check("na suíte do cepa a mensagem do gradle não desculpa nada",
              status(root, "a1")["status"] == "pending", str(led))


# Gradle refusing the command line: no test ran. From memory, like NO_TESTS.
NO_TASK = """\
* What went wrong:
Task 'integrationTest' not found in project ':app'.
"""
NO_ROOT_TASK = """\
* What went wrong:
Task 'test' not found in root project 'x'.
"""
NO_PATH = """\
* What went wrong:
Cannot locate tasks that match ':app:test' as task 'test' not found in project ':app'.
"""
NO_OPTION = """\
* What went wrong:
Problem configuring task :app:test from command line.
> Unknown command-line option '--tests'.
"""
REFUSALS = {
    NO_TASK: "Task 'integrationTest' not found in project ':app'.",
    NO_ROOT_TASK: "Task 'test' not found in root project 'x'.",
    NO_PATH: "Cannot locate tasks that match ':app:test'",
    NO_OPTION: "Problem configuring task :app:test from command line. "
               "Unknown command-line option '--tests'.",
}
EXTRA = "> Could not write XML test results\n"


def test_cs5_gradle_a_refused_command_line_is_not_a_red_check():
    for block, said in REFUSALS.items():
        with tempfile.TemporaryDirectory() as tmp:
            root, p, seen, led = run_gradle(tmp, gradle_output(block), [FOO_IT])
            got = ev(led, "item_check", id="a1")
            check("linha de comando recusada: não julga, a1 é entregue",
                  status(root, "a1")["status"] == "done"
                  and not ev(led, "volta_vermelha")
                  and len(got) == 1 and got[0]["verde"] is None, str(led))
            motivo = got[0]["motivo"] if got else ""
            check("e o motivo diz o que o gradle disse",
                  motivo.startswith("skipped: ") and said in motivo, motivo)


def test_cs5_gradle_a_refusal_with_a_real_failure_returns_the_item():
    for block in (NO_TASK, NO_PATH, NO_OPTION):
        for output in (gradle_output(block + EXTRA),
                       gradle_output(block, FAILING)):
            with tempfile.TemporaryDirectory() as tmp:
                root, p, seen, led = run_gradle(tmp, output, [FOO_IT])
                check("recusa misturada com outra falha devolve o item",
                      status(root, "a1")["status"] == "pending"
                      and ev(led, "item_check", id="a1", verde=False),
                      output + str(led))


def test_cs5_gradle_only_the_excused_block_shapes_are_read_as_judging_nothing():
    judged = load_run().gradle_judged_no_test
    for block in (NO_TESTS, *REFUSALS):
        check("bloco desculpado sozinho", judged(gradle_output(block)), block)
        # The no-tests block is read by its `>` lines alone (its header varies).
        plain = () if block == NO_TESTS else ("Something broke.\n",)
        for extra in (EXTRA, "   " + EXTRA, *plain):
            check("segunda causa no mesmo bloco não é desculpada",
                  judged(gradle_output(block + extra)) is None, block + extra)
        check("falha de teste em outro bloco não é desculpada",
              judged(gradle_output(block, FAILING)) is None
              and judged(gradle_output(FAILING, block)) is None, block)
    head = "* What went wrong:\n"
    option = "> Unknown command-line option '--tests'.\n"
    problem = "Problem configuring task :app:test from command line.\n"
    for name, block in (
            ("outra opção desconhecida",
             head + problem + option.replace("--tests", "--foo")),
            ("opção recusada sob outro título", head + "Other thing from command line.\n" + option),
            ("problema na linha de comando sem o fim esperado",
             head + "Problem configuring task :app:test.\n" + option),
            ("tarefa não achada citada no meio da linha",
             head + "Build says: Task 'x' not found in project ':app'.\n"),
            ("tarefa não achada como causa de outra falha",
             head + "> Task 'x' not found in project ':app'.\n")):
        check(f"{name}: não é desculpa", judged(gradle_output(block)) is None,
              block)
    check("saída sem bloco de falha: nada a desculpar",
          judged("daemon disappeared") is None, "")
    check("cada coisa que o gradle disse, uma vez",
          judged(gradle_output(NO_TESTS, NO_TESTS, NO_TASK))
          == "No tests found for given includes; " + REFUSALS[NO_TASK], "")


def test_cs5_gradle_no_task_is_named_for_main_or_test_fixtures():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        since = git(root, "rev-parse", "HEAD").strip()
        none = ["m/src/main/java/p/FooTest.java",
                "m/src/testFixtures/java/p/FooIT.java"]
        for name in none:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        _commits(root, "no test task")
        got = mod.item_tests(root, "./gradlew build", since)
        check("FooTest em src/main e em src/testFixtures: nenhuma tarefa",
              got == ([], None), str(got))
        run = ["m/src/integrationTest/java/p/BarIT.java",
               "m/src/test/java/p/BarTest.java"]
        for name in run:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        _commits(root, "with a test task")
        files, command = mod.item_tests(root, "./gradlew build", since)
        check("os outros source sets continuam com a tarefa deles",
              files == run and command == "./gradlew :m:integrationTest --tests "
              "BarIT :m:test --tests BarTest --continue", f"{files} {command}")


def test_cs5_gradle_only_the_output_of_the_tests_command_is_read():
    with tempfile.TemporaryDirectory() as tmp:
        printed = ["* What went wrong:", "x", "> Other cause"]
        quick = "printf '%s\\n' " + " ".join(map(shlex.quote, printed)) + "\n"
        root, p, seen, led = run_gradle(
            tmp, gradle_output(NO_TESTS), [ABSTRACT], quick=quick)
        check("o que o quick-check verde imprimiu não desfaz a desculpa",
              status(root, "a1")["status"] == "done"
              and ev(led, "item_check", id="a1", verde=None), str(led))


def main():
    print("cepa-run — checagem do item vermelha\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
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
