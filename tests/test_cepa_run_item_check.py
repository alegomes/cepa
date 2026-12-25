#!/usr/bin/env python3
"""cepa-run — the supervisor's check of each `done` item
(CS-4, spec docs/spec/full-build-per-batch.md).

The test the spec names for CS-4 stays in test_cepa_run_batch_verify.py, with
the helpers of a checked run.

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_item_check`.
"""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import (  # noqa: E402
    _commits, git, plan_of, status)
from test_cepa_run_pair_verify import SUITE, ev  # noqa: E402
from test_cepa_run_batch_verify import (  # noqa: E402
    CS4_TIMEOUT, WORKS_CHANGES, run_checked)


def test_cs4_only_one_side_of_the_check_or_neither():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], tests=("test_my_tool_cli.py",),
            env={"FAKE_MUDA": "a1=bin/my-tool"})
        got = ev(led, "item_check")
        check("sem quick-check, roda só os testes casados (`-` vira `_`)",
              len(got) == 1 and got[0]["comando"] is None
              and got[0]["arquivos"] == ["tests/test_my_tool_cli.py"]
              and ["tests/test_my_tool_cli.py"] in [c["argv"] for c in seen],
              str(got) + str(seen))
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(tmp, ["a1", "a2"])
        check("sem quick-check e sem teste casado, nenhum item_check",
              not ev(led, "item_check") and status(root, "a2")["status"] == "done",
              str(led))
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick="true\n", env={"FAKE_SEM_COMMIT": "a1"})
        got = [e["id"] for e in ev(led, "item_check")]
        check("item `done` sem commit não tem checagem", got == ["a2"], str(got))
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick="true\n", env={"FAKE_TRAVADO": "a1"})
        got = [e["id"] for e in ev(led, "item_check")]
        check("item bloqueado não tem checagem", got == ["a2"], str(got))


def test_cs4_real_claude_tests_and_run_marks_are_not_matched():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="true\n",
            tests={"test_foo.py": "", "test_foo_model.py": "#!/usr/bin/env python3\n# real-claude check\n",
                   "test_queue.py": ""},
            env={"FAKE_MUDA": "a1=foo.py,a1=.claude/queues/x/queue.yaml"})
        got = ev(led, "item_check")
        check("o teste com claude de verdade e a marca da fila ficam de fora",
              len(got) == 1 and got[0]["arquivos"] == ["tests/test_foo.py"],
              str(got))


def test_cs4_red_check_is_recorded_and_the_run_goes_on():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "after-red"
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick="exit 3\n", tests=("test_foo.py",),
            env={"FAKE_MUDA": "a1=foo.py"})
        got = ev(led, "item_check", id="a1")
        check("vermelho registrado com o motivo",
              len(got) == 1 and got[0]["verde"] is False
              and got[0]["motivo"] == "exited 3", str(got))
        check("depois do quick-check vermelho os testes casados não rodam",
              ["tests/test_foo.py"] not in [c["argv"] for c in seen], str(seen))
        check("os itens seguem done, sem volta vermelha",
              all(status(root, i)["status"] == "done" for i in ("a1", "a2"))
              and not ev(led, "volta_vermelha"), str(led))
        check("a tela diz que quem decide é o build completo",
              "item check NOT green (exited 3); the full build decides" in p.stdout,
              p.stdout[-1500:])


def test_cs4_check_is_cut_at_its_ceiling():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="sleep 90\n",
            env={"CEPA_ITEM_CHECK_CEILING": "1"})
        got = ev(led, "item_check")
        check("a checagem é cortada no teto, sem verde nem vermelho",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"] == "did not finish within the window"
              and got[0]["segundos"] < 60, str(got))
        check("a tela diz que cortou, não que ficou vermelha",
              "item check of a1 cut: did not finish within the window; the full "
              "build decides" in p.stdout and "NOT green" not in p.stdout,
              p.stdout[-1500:])
        check("o item segue done", status(root, "a1")["status"] == "done",
              p.stdout[-800:])


# The window of a run is 2h + 10min of slack; with 1h held as the margin, a
# build of more than 4200s leaves the item check nothing.
TIGHT = ["--slack", "10m", "--min-reserve", "1h"]


def test_cs4_check_is_skipped_when_the_full_build_needs_the_window():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "quick-calls"
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick=f"echo q >> {mark}\n", build_sec=5000,
            args=TIGHT)
        got = ev(led, "item_check", id="a1")
        check("a checagem pulada fica registrada, sem verde nem vermelho",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["segundos"] == 0
              and got[0]["reservado_build"] == 5000 + 3600
              and got[0]["motivo"].startswith("skipped: ")
              and "full build" in got[0]["motivo"],
              p.stdout[-1500:] + str(led))
        check("e a tela diz que pulou",
              "item check of a1 skipped" in p.stdout, p.stdout[-1500:])
        check("o item segue done, com o build completo",
              status(root, "a1")["status"] == "done"
              and ev(led, "verify", id="a1"), str(led))
        # a1's full build was measured here (seconds): it replaces the record.
        got = ev(led, "item_check", id="a2")
        check("a2 reserva o último build medido no run, não o do registro",
              len(got) == 1 and got[0]["verde"] is True
              and got[0]["reservado_build"] < 5000 + 3600
              and mark.exists() and mark.read_text().split() == ["q"], str(got))


def test_cs4_check_is_cut_to_leave_the_full_build_its_time():
    with tempfile.TemporaryDirectory() as tmp:
        # A window of 7800 - 3600 - 4140 = 60s, counted from the launch.
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="sleep 90\n", build_sec=4140, args=TIGHT)
        got = ev(led, "item_check")
        check("a checagem lenta é cortada no que sobra depois da reserva",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"] == "did not finish within the window"
              and got[0]["segundos"] < 80, str(got) + p.stdout[-800:])


def test_cs4_window_of_the_item_check():
    window = load_run().item_check_window
    check("o que sobra menos um build e a margem",
          window(10000, 600, 2700) == (6700, 3300), str(window(10000, 600, 2700)))
    check("sem build medido, só a margem",
          window(10000, None, 2700) == (7300, 2700),
          str(window(10000, None, 2700)))
    check("run sem prazo não tem limite nem guarda nada",
          window(None, 600, 2700) == (None, 0), str(window(None, 600, 2700)))


# A 2h run whose starting point is built now, by `suite`: the margin held is
# asserted from the event, not from what is left of a short window.
def run_held(tmp, args, suite="#!/bin/sh\n"):
    root = build_repo(tmp, [item("a1")])
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "run-all.sh").write_text(suite)
    (root / "tests" / "run-all.sh").chmod(0o755)
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "quick-check").write_text("true\n")
    _commits(root, "suite")
    binv = fake_claude(tmp, WORKS_CHANGES)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--min-reserve", "10m", *args],
                     start_known_green=False, timeout=CS4_TIMEOUT)
    return p, ledger_of(root)


def test_cs4_the_starting_point_build_run_now_is_reserved():
    with tempfile.TemporaryDirectory() as tmp:
        p, led = run_held(tmp, ["--verify", SUITE], suite="#!/bin/sh\nsleep 3\n")
        got = ev(led, "item_check")
        # At least: load only makes the build longer.
        check("o build da partida, rodado agora, é reservado com a margem",
              len(got) == 1 and got[0]["reservado_build"] >= 600 + 3,
              str(got) + p.stdout[-1500:])


def test_cs4_no_verify_holds_nothing_back():
    with tempfile.TemporaryDirectory() as tmp:
        p, led = run_held(tmp, ["--no-verify"])
        got = ev(led, "item_check")
        check("sem --verify a checagem não guarda nem build nem margem",
              len(got) == 1 and got[0]["verde"] is True
              and got[0]["reservado_build"] == 0,
              str(got) + p.stdout[-1500:])


def load_run():
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    path = Path(__file__).resolve().parent.parent / "common" / "bin" / "cepa-run"
    loader = SourceFileLoader("cepa_run_under_test", str(path))
    module = module_from_spec(spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


def test_cs4_gradle_and_maven_match_test_classes():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        tests = ["app/src/test/java/p/FooTest.java",
                 "app/src/integrationTest/java/p/FooIT.java",
                 "app/src/test/java/p/BarTest.java",
                 "app/src/test/java/p/FooTestHelper.java",
                 # a suite test by the same name: only the cepa suite runs it
                 "tests/test_Foo.py"]
        for name in tests:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        _commits(root, "tests")
        since = git(root, "rev-parse", "HEAD").strip()
        (root / "app/src/main/java/p").mkdir(parents=True)
        (root / "app/src/main/java/p/Foo.java").write_text("x")
        _commits(root, "change")
        matched = ["app/src/integrationTest/java/p/FooIT.java",
                   "app/src/test/java/p/FooTest.java"]
        files, command = mod.item_tests(root, "./mvnw -B clean verify", since)
        check("maven: FooTest e FooIT, só elas",
              files == matched and command.startswith(
                  "./mvnw -B clean verify -Dtest=FooIT,FooTest "),
              f"{files} {command}")
        files, command = mod.item_tests(root, "./gradlew build", since)
        check("gradle: cada classe na tarefa do seu source set",
              files == matched and command ==
              "./gradlew :app:integrationTest --tests FooIT "
              ":app:test --tests FooTest", f"{files} {command}")
        got = mod.item_tests(root, "./gradlew build --tests X", since)
        check("comando que não dá para estreitar não roda o build inteiro",
              got == ([], None), str(got))
        check("build desconhecido não casa teste",
              mod.item_tests(root, "make test", since) == ([], None), "")
        since = git(root, "rev-parse", "HEAD").strip()
        (root / tests[2]).write_text("y")
        _commits(root, "change a test")
        files, _ = mod.item_tests(root, "./mvnw -B clean verify", since)
        check("a classe de teste mudada roda", files == [tests[2]], str(files))


def test_cs4_item_check_output_is_not_a_round_in_the_digest():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(tmp, ["a1"], quick="echo oi\n")
        record = next((root / ".claude/programs/fila/until").glob("*.jsonl"))
        digest = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parent.parent
                                 / "common/bin/_run_digest.py"), str(record)],
            capture_output=True, text=True, env=dict(os.environ))
        check("a checagem rodou e imprimiu no .log",
              "· item_check · echo oi" in record.with_suffix(".log").read_text(),
              record.with_suffix(".log").read_text()[-800:])
        check("nem como build completo do supervisor",
              "· verify · echo oi" not in digest.stdout, digest.stdout[-1500:])
        check("o resumo lê o registro", "item_check" in digest.stdout,
              digest.stdout[-800:] + digest.stderr[-800:])
        check("a saída da checagem não conta como rodada de item",
              "rodadas no `.log`" not in digest.stdout, digest.stdout[:1500])


# With no deadline there is no window to take the smaller of.
def test_cs4_a_run_with_no_deadline_checks_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="true\n", window=("--to-the-end",))
        got = ev(led, "item_check")
        check("run sem prazo grava o item_check verde",
              len(got) == 1 and got[0]["verde"] is True,
              str(got) + p.stdout[-800:] + p.stderr[-1500:])
        check("e sai com 0", p.returncode == 0,
              f"{p.returncode}: {p.stderr[-1500:]}")
        check("a tela diz o que vai rodar e que ficou verde",
              "item check of a1: true" in p.stdout
              and "item check green (" in p.stdout, p.stdout[-1500:])


# The 1st attempt of a1 commits foo.py and leaves the item open; the 2nd closes
# it `done` with a commit of its own.
WORKS_FOO_THEN_DONE = WORKS_CHANGES.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == 'a1' and not os.path.exists('foo.py'):\n"
    "    import subprocess as _sp\n"
    "    open('foo.py', 'w').write('x')\n"
    "    _sp.run(['git', 'add', '-A'], check=True)\n"
    "    _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "             'commit', '-qm', 'foo'], check=True)\n"
    "    sys.exit(0)\n", 1)


def test_cs4_item_done_on_the_second_attempt_checks_both_attempts():
    with tempfile.TemporaryDirectory() as tmp:
        head = Path(tmp) / "checked-head"
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick=f"git rev-parse HEAD > {head}\n",
            tests=("test_foo.py",), body=WORKS_FOO_THEN_DONE)
        check("a1 rodou duas vezes", len(ev(led, "item_start", id="a1")) == 2,
              str(led))
        got = ev(led, "item_check", id="a1")
        got = got[0] if got else {}
        check("o teste do que a 1a tentativa mudou entra",
              got.get("arquivos") == ["tests/test_foo.py"],
              str(got) + p.stdout[-800:])
        check("o evento traz o comando dos testes",
              got.get("comando_testes") == f"{SUITE} tests/test_foo.py",
              str(got))
        check("e o commit em que a checagem rodou",
              head.exists() and got.get("commit") == head.read_text().strip(),
              str(got))


def test_cs4_accented_renamed_and_kotlin_files_are_matched():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        # git's defaults, whatever the machine's global config says.
        git(root, "config", "core.quotepath", "true")
        git(root, "config", "diff.renames", "true")
        for name in ("tests/test_ação.py", "tests/test_velho.py",
                     "app/src/test/kotlin/p/ZedTest.kt", "velho.py"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("conteudo igual\n")
        _commits(root, "tests")
        since = git(root, "rev-parse", "HEAD")
        (root / "ação.py").write_text("x")
        git(root, "mv", "velho.py", "novo.py")
        (root / "app/src/main/kotlin/p").mkdir(parents=True)
        (root / "app/src/main/kotlin/p/Zed.kt").write_text("x")
        _commits(root, "change")
        files, _ = mod.item_tests(root, SUITE, since)
        check("nome acentuado casa o teste", "tests/test_ação.py" in files,
              str(files))
        check("o nome antigo de um arquivo renomeado casa o teste",
              "tests/test_velho.py" in files, str(files))
        files, _ = mod.item_tests(root, "./mvnw -B clean verify", since)
        check("classe Kotlin casa o teste Kotlin",
              files == ["app/src/test/kotlin/p/ZedTest.kt"], str(files))


def test_cs4_only_source_files_under_src_and_each_class_once():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        tests = ["app/src/test/java/p/FooTest.java",
                 "app/src/test/java/q/FooTest.java"]
        others = ["app/src/test/resources/FooTest.xml", "tools/FooTest.java",
                  # directly under src/: no source set, so no gradle task
                  "app/src/FooTest.java"]
        for name in tests + others:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        _commits(root, "tests")
        since = git(root, "rev-parse", "HEAD")
        (root / "app/src/main/java/p").mkdir(parents=True)
        (root / "app/src/main/java/p/Foo.java").write_text("x")
        _commits(root, "change")
        files, command = mod.item_tests(root, "./gradlew build", since)
        check("só classe de teste com extensão de fonte e dentro de src/",
              files == tests, str(files))
        check("o nome repetido em dois pacotes vai uma vez no comando",
              command == "./gradlew :app:test --tests FooTest", str(command))


def test_cs4_a_gradle_path_with_a_space_is_not_narrowed():
    """`repeat_command` splits "task class" at the first space: a module or
    source set folder with a space would give a task that does not exist, and
    the check would be red with no failing test. Such a class is left to the
    full build."""
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        spaced = ["app x/src/test/java/FooTest.java",
                  "lib/src/my test/java/FooTest.java"]
        for name in spaced + ["app/src/test/java/FooTest.java"]:
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            (root / name).write_text("x")
        _commits(root, "tests")
        since = git(root, "rev-parse", "HEAD")
        (root / "app/src/main/java").mkdir(parents=True)
        (root / "app/src/main/java/Foo.java").write_text("x")
        _commits(root, "change")
        files, command = mod.item_tests(root, "./gradlew build", since)
        check("a classe em pasta com espaço fica de fora, a outra entra",
              files == ["app/src/test/java/FooTest.java"]
              and command == "./gradlew :app:test --tests FooTest",
              f"{files} {command}")
        for name in ("app/src/test/java/FooTest.java",):
            (root / name).unlink()
        _commits(root, "only spaced left")
        got = mod.item_tests(root, "./gradlew build", since)
        check("só pasta com espaço: nenhum teste escolhido, nenhum comando",
              got == ([], None), str(got))


def test_cs4_default_ceiling_and_a_quick_check_that_is_not_utf8():
    mod = load_run()
    kept = {k: os.environ.pop(k) for k in list(os.environ)
            if k.endswith("ITEM_CHECK_CEILING")}
    try:
        check("o teto padrão da checagem é 900 s",
              mod.item_check_ceiling() == 900, str(mod.item_check_ceiling()))
    finally:
        os.environ.update(kept)
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / ".claude").mkdir()
        (Path(tmp) / ".claude" / "quick-check").write_bytes(b"echo \xff\n")
        try:
            got = mod.quick_check_command(tmp)
        except UnicodeDecodeError as e:
            got = e
        check("quick-check que não é UTF-8 não dá comando", got is None, str(got))


# The tests take 15s only when asked by name; the full build is instant.
SLOW_TESTS_SUITE = "#!/bin/sh\nif [ $# -gt 0 ]; then sleep 15; fi\n"


def test_cs4_the_ceiling_is_one_for_the_whole_check():
    """10s of quick-check and 15s of tests under a ceiling of 20s: each fits on
    its own, the two do not. Load only makes the commands longer."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="sleep 10\n", tests=("test_foo.py",),
            env={"FAKE_MUDA": "a1=foo.py", "CEPA_ITEM_CHECK_CEILING": "20"},
            suite_text=SLOW_TESTS_SUITE)
        got = ev(led, "item_check")
        check("o segundo comando fica só com o que sobrou do teto",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"] == "did not finish within the window",
              str(got) + p.stdout[-800:])


# The quick-check of the test below: waits for the run state to show the check,
# then interrupts the supervisor while it is still running.
PROBE = """import json, os, signal, sys, time
from pathlib import Path
out = Path(sys.argv[2])
seen = {}
end = time.monotonic() + 90
while time.monotonic() < end:
    for f in Path(sys.argv[1]).glob('*.estado.json'):
        seen = json.loads(f.read_text())
    if seen.get('fase') == 'item_check':
        break
    time.sleep(0.2)
out.write_text(json.dumps({'fase': seen.get('fase'), 'item': seen.get('item'),
                           'pid': os.getpid()}))
if seen.get('fase') != 'item_check' or seen.get('pid', 0) <= 1:
    sys.exit(1)
os.kill(seen['pid'], signal.SIGTERM)
time.sleep(120)
"""


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cs4_the_run_shows_the_check_and_an_interrupt_ends_it():
    with tempfile.TemporaryDirectory() as tmp:
        probe, out = Path(tmp) / "probe.py", Path(tmp) / "probe.json"
        probe.write_text(PROBE)
        records = Path(tmp) / "repo" / ".claude" / "programs" / "fila" / "until"
        quick = shlex.join([sys.executable, str(probe), str(records), str(out)])
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick=quick + "\n",
            env={"CEPA_RUN_HEARTBEAT": "0.2"})
        got = json.loads(out.read_text()) if out.exists() else {}
        pid = got.get("pid")
        check("o estado do run mostra a fase item_check do item a1",
              got.get("fase") == "item_check" and got.get("item") == "a1",
              str(got) + p.stdout[-800:])
        stop = ev(led, "run_interrompido")
        check("a interrupção sabe qual é o processo da checagem",
              len(stop) == 1 and stop[0]["fase"] == "item_check"
              and stop[0]["pid_filho"] and stop[0]["filho_encerrado"] is True,
              str(stop) + p.stderr[-800:])
        end = time.monotonic() + 20
        while pid and alive(pid) and time.monotonic() < end:
            time.sleep(0.2)
        left = bool(pid) and alive(pid)
        check("e o processo da checagem morre com o run",
              bool(pid) and not left, str(got))
        if left:
            os.kill(pid, signal.SIGKILL)


def test_cs4_a_ceiling_of_zero_or_less_is_the_default():
    mod = load_run()
    name = "CEPA_ITEM_CHECK_CEILING"
    kept = os.environ.get(name)
    try:
        for raw in ("0", "-5"):
            os.environ[name] = raw
            check(f"teto {raw} vale o padrão de 900 s",
                  mod.item_check_ceiling() == 900, str(mod.item_check_ceiling()))
    finally:
        if kept is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = kept


def test_cs4_quick_check_skips_indented_comments_and_strips_the_command():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / ".claude").mkdir()
        (Path(tmp) / ".claude" / "quick-check").write_text("  # x\n  cmd -a  \n")
        got = mod.quick_check_command(tmp)
        check("comentário indentado fica de fora e o comando vem sem as bordas",
              got == "cmd -a", repr(got))


# `git` here hands back stdout and stderr together, so the output of a failed
# call may read as file names: only the exit code says it is not a list.
def test_cs4_a_failed_git_call_selects_no_test():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "tests").mkdir()
        (Path(tmp) / "tests" / "test_foo.py").write_text("")
        mod.git = lambda args, cwd: (128, "foo.py")
        got = mod.item_tests(tmp, SUITE, "abc")
        check("`git diff` que falha não casa teste", got == ([], None), str(got))
        mod.git = lambda args, cwd: (
            (128, "app/src/test/java/p/FooTest.java") if "ls-files" in args
            else (0, "app/src/main/java/p/Foo.java"))
        got = mod.item_tests(tmp, "./gradlew build", "abc")
        check("`git ls-files` que falha não casa teste", got == ([], None),
              str(got))


def test_cs4_a_test_file_that_is_not_utf8_still_runs():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        (root / "tests").mkdir()
        (root / "tests" / "test_foo.py").write_bytes(b"# \xff\n")
        _commits(root, "test")
        since = git(root, "rev-parse", "HEAD")
        (root / "foo.py").write_text("x")
        _commits(root, "change")
        try:
            files, _ = mod.item_tests(root, SUITE, since)
        except UnicodeDecodeError as e:
            files = e
        check("teste que não é UTF-8 é casado, sem derrubar o supervisor",
              files == ["tests/test_foo.py"], str(files))


def test_cs4_an_accented_test_class_is_matched():
    mod = load_run()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        git(root, "config", "core.quotepath", "true")
        test = "app/src/test/java/p/AçãoTest.java"
        (root / test).parent.mkdir(parents=True)
        (root / test).write_text("x")
        _commits(root, "test")
        since = git(root, "rev-parse", "HEAD")
        (root / "app/src/main/java/p").mkdir(parents=True)
        (root / "app/src/main/java/p/Ação.java").write_text("x")
        _commits(root, "change")
        files, _ = mod.item_tests(root, "./mvnw -B clean verify", since)
        check("classe de teste com nome acentuado roda", files == [test],
              str(files))


def test_cs4_the_skip_reason_quotes_the_window_the_build_and_the_reserve():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="true\n", build_sec=5000, args=TIGHT)
        got = ev(led, "item_check")
        reason = got[0]["motivo"] if got else ""
        found = re.fullmatch(
            r"skipped: (\d+)s left in the run, held for the full build "
            r"\(5000s\) and the reserve \(3600s\)", reason)
        check("o motivo traz o que resta, o build e a reserva",
              bool(found) and 7000 < int(found.group(1)) <= 7800, reason)


def test_cs4_window_gone_after_the_first_command_is_a_cut():
    """The quick-check freezes the supervisor, ends at once and wakes it after
    the 45s the check had (7800 - 3600 - 4155): the command is green and there
    is no window left for the tests."""
    with tempfile.TemporaryDirectory() as tmp:
        quick = ("(sleep 50; kill -CONT $PPID) >/dev/null 2>&1 & "
                 "kill -STOP $PPID\n")
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick=quick, tests=("test_foo.py",),
            env={"FAKE_MUDA": "a1=foo.py"}, build_sec=4155, args=TIGHT)
        got = ev(led, "item_check")
        check("o segundo comando não roda e a checagem é um corte, não um pulo",
              len(got) == 1 and got[0]["verde"] is None
              and got[0]["motivo"] == "did not finish within the window"
              and got[0]["segundos"] >= 45
              and ["tests/test_foo.py"] not in [c["argv"] for c in seen],
              str(got) + str(seen) + p.stdout[-800:])


def test_cs4_a_finished_check_leaves_no_child_in_the_run_state():
    """The first `git` the supervisor calls after the quick-check ended
    interrupts it: nothing is running by then."""
    with tempfile.TemporaryDirectory() as tmp:
        flag = Path(tmp) / "checked"
        wrapper = Path(tmp) / "bin" / "git"
        wrapper.parent.mkdir()
        wrapper.write_text(
            "#!/bin/sh\n"
            f"if rm {shlex.quote(str(flag))} 2>/dev/null; then "
            "kill -TERM $PPID; fi\n"
            f"exec {shlex.quote(shutil.which('git'))} \"$@\"\n")
        wrapper.chmod(0o755)
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick=f"touch {shlex.quote(str(flag))}\n")
        stop = ev(led, "run_interrompido")
        check("a interrupção depois da checagem não acha processo filho",
              len(stop) == 1 and stop[0]["fase"] == "item_check"
              and stop[0]["pid_filho"] is None, str(stop) + p.stderr[-800:])


def test_cs4_a_green_record_with_no_number_of_seconds_reserves_no_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1"], quick="true\n", build_sec="5000", args=TIGHT)
        got = ev(led, "item_check")
        check("segundos que não são número não entram na reserva",
              len(got) == 1 and got[0]["verde"] is True
              and got[0]["reservado_build"] == 3600,
              str(got) + p.stderr[-1500:])


def main():
    print("cepa-run — checagem do item\n")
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
