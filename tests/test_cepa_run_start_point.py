#!/usr/bin/env python3
"""cepa-run — the starting point is checked before the first item (fb-20261208-1).

Run 2026-12-05-1222 started on a red `main` (a wrap-up commit had archived a
file a test still read) and only found out in the first item's full build, 67
minutes and one round later. Contract guarded here:

  - no record that the clone's HEAD passed the full build: the run builds it
    before the first item; red twice stops the run, naming the failed test, with
    no item started and no branch left behind;
  - a record (written by any full build the supervisor saw green) skips it, and
    commits that only touch the run's own marks keep that record valid;
  - any other change, another build command, or a moved file invalidates it;
  - red then green on the repeat is a flaky test: the run goes on;
  - `--no-verify` checks nothing; `--dry-run` only says what would happen.

No third-party deps beyond PyYAML — run with `python3 tests/test_cepa_run_start_point.py`.
"""

import importlib.machinery
import importlib.util
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, _commits, git, plan_of, status  # noqa: E402
from test_cepa_until_resume import OLD_BRANCH, orphan, previous_run  # noqa: E402
from test_cepa_until_done_hold import Run, b64, last_ones  # noqa: E402
from test_cepa_run_pair_verify import FAKE_SUITE, SUITE, ev as events_of, run as run_pair  # noqa: E402

STORE = "cepa-green-builds.json"


def repo_with_suite(tmp, ids=("a1",), red=False, suite=None):
    root = build_repo(tmp, [item(i) for i in ids])
    calls = Path(tmp) / "suite-calls"
    (root / "tests").mkdir(exist_ok=True)
    f = root / "tests" / "run-all.sh"
    f.write_text(suite or FAKE_SUITE.format(calls=str(calls)))
    f.chmod(0o755)
    if red:
        (root / "quebra.txt").write_text("x")
    _commits(root, "suite")
    return root, calls


def launch(tmp, root, *args, **kw):
    binv = fake_claude(tmp, WORKS)
    return run_until(root, binv, plan_of(root),
                     list(args) or ["--for", "2h", "--verify", SUITE],
                     start_known_green=False, **kw)


def suite_calls(calls):
    return ([json.loads(l) for l in calls.read_text().splitlines()]
            if calls.exists() else [])


def events(root, kind):
    return [e for e in ledger_of(root) if e["evento"] == kind]


def state_of(root):
    return json.loads(next((root / ".claude" / "programs" / "fila" / "until")
                           .glob("*.estado.json")).read_text())


def record(root, command=SUITE, commit=None):
    (root / ".git" / STORE).write_text(json.dumps([{
        "commit": commit or git(root, "rev-parse", "HEAD"), "command": command,
        "at": "2026-12-16T10:00:00", "seconds": 1}]))


def test_red_start_stops_before_the_first_item_and_names_the_test():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp, red=True)
        p, claude_calls = launch(tmp, root)
        check("nenhum item começa", not claude_calls and not events(root, "item_start"),
              str(claude_calls))
        check("o item continua pending", status(root, "a1")["status"] == "pending",
              str(status(root, "a1")))
        check("a tela nomeia o teste que falhou", "tests/test_q.py" in p.stdout,
              p.stdout[-1500:])
        end = events(root, "run_end")
        check("o run_end diz partida-vermelha e o teste",
              end and end[0]["motivo"] == "partida-vermelha"
              and "tests/test_q.py" in end[0]["detalhe"], str(end))
        ev = events(root, "partida_conferida")
        check("o registro grava a conferência vermelha",
              ev and ev[-1]["verde"] is False
              and ev[-1]["commit"] == events(root, "run_start")[0]["base"], str(ev))
        check("sai com 2", p.returncode == 2, f"{p.returncode} {p.stderr[-400:]}")
        check("o estado fica encerrado", state_of(root)["estado"] == "encerrado",
              str(state_of(root)))
        check("não sobra branch until/", git(root, "branch", "--list", "until/*") == "",
              git(root, "branch"))
        check("não sobra worktree", len(git(root, "worktree", "list").splitlines()) == 1,
              git(root, "worktree", "list"))
        check("a 2ª rodada repete só o arquivo que falhou",
              [c["argv"] for c in suite_calls(calls)] == [[], ["tests/test_q.py"]],
              str(suite_calls(calls)))
        check("não oferece a sessão de fechamento de um run que não rodou nada",
              "Closing session" not in p.stdout, p.stdout[-600:])


def test_red_start_is_never_recorded_as_green():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp, red=True)
        launch(tmp, root)
        _, claude_calls = launch(tmp, root)
        check("a 2ª largada confere de novo e para de novo",
              not claude_calls and len(suite_calls(calls)) == 4, str(suite_calls(calls)))


def test_unknown_build_names_the_failure_line():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        p, claude_calls = launch(tmp, root, "--for", "2h", "--verify",
                                 "echo 'FAILED tests/test_z.py::test_w - boom'; exit 1")
        check("build desconhecido: para e mostra a linha do teste",
              not claude_calls and "tests/test_z.py::test_w" in
              events(root, "run_end")[0]["detalhe"], p.stdout[-800:])


def test_green_start_runs_the_item_and_the_next_run_skips_the_check():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        p, claude_calls = launch(tmp, root)
        check("partida verde: o item roda e fecha",
              len(claude_calls) == 1 and status(root, "a1")["status"] == "done",
              p.stdout[-800:])
        seen = suite_calls(calls)
        check("a 1ª bateria roda sem o código do item",
              len(seen) == 2 and seen[0]["files"] == [] and seen[1]["files"] == ["a1.txt"],
              str(seen))
        check("a bateria da partida roda fora do clone",
              seen and Path(seen[0]["cwd"]).resolve() != root.resolve(), str(seen))
        # The run's own commit (queue marks and records) sits on top of the base now.
        check("o clone andou só com as marcas do run",
              git(root, "rev-parse", "HEAD") != events(root, "run_start")[0]["base"])
        # The run id has minute precision: the 2nd launch needs the name free.
        start = events(root, "run_start")[0]
        git(root, "worktree", "remove", "--force", start["arvore"])
        git(root, "branch", "-D", start["branch"])
        p = plan_of(root)
        p.write_text(p.read_text().replace("status: done", "status: pending"))
        _commits(root, "requeue")
        launch(tmp, root)
        seen = suite_calls(calls)
        check("a 2ª largada usa o registro: só a bateria do item",
              len(seen) == 3 and seen[2]["files"] == ["a1.txt"], str(seen))


def test_the_item_build_records_its_commit():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        launch(tmp, root)
        branch = events(root, "run_start")[0]["branch"]
        tip = git(root, "rev-parse", branch)
        kept = json.loads((root / ".git" / STORE).read_text())
        check("o commit do item verde entra no registro",
              tip in [e["commit"] for e in kept], f"{tip} {kept}")


def test_landing_records_the_merge():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        binv = fake_claude(tmp, WORKS)
        launch(tmp, root)
        run_id = events(root, "run_start")[0]["branch"].split("/", 1)[1]
        env = {**os.environ, "PATH": f"{binv}:{os.environ['PATH']}"}
        q = subprocess.run([sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
                            "--yes", "--repo", str(root)], capture_output=True,
                           text=True, env=env, timeout=120, cwd=str(root))
        merge = git(root, "log", "--merges", "-1", "--format=%H")
        kept = [e["commit"] for e in json.loads((root / ".git" / STORE).read_text())]
        check("o merge pousado com build verde entra no registro",
              merge and merge in kept, f"{q.returncode} {q.stdout[-800:]} {q.stderr[-400:]}")


def _checked(change=None, command=SUITE, move=False):
    """True when the launch built the starting point, given a record made
    before `change` was committed."""
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        (root / "doc.md").write_text("x\n" * 20)
        _commits(root, "doc")
        record(root, command)
        if change:
            f = root / change
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("y")
            _commits(root, "change")
        if move:
            dest = root / ".claude" / "programs" / "fila" / "until"
            dest.mkdir(parents=True, exist_ok=True)
            git(root, "mv", "doc.md", str(dest / "doc.md"))
            _commits(root, "move")
        launch(tmp, root)
        return any(c["files"] == [] for c in suite_calls(calls))


def test_what_keeps_and_what_breaks_the_record():
    check("registro do próprio commit: não confere", not _checked())
    check("marcas do run por cima: não confere",
          not _checked(".claude/programs/fila/until/2026-01-01-0000.review.md"))
    check("outro arquivo mudou: confere", _checked("docs/spec/x.md"))
    check("outro arquivo dentro da pasta da fila: confere",
          _checked(".claude/queues/fila/notes.txt"))
    check("registro de outro comando: confere", _checked(command="./mvnw verify"))
    check("arquivo movido para a pasta do run: confere", _checked(move=True))


def test_broken_record_file_means_no_record():
    for text in ("not json", '{"a": 1}', '[1, {"commit": 3}]',
                 '[{"commit": "deadbeef", "command": "tests/run-all.sh"}]'):
        with tempfile.TemporaryDirectory() as tmp:
            root, calls = repo_with_suite(tmp)
            (root / ".git" / STORE).write_text(text)
            p, claude_calls = launch(tmp, root)
            check(f"registro ilegível ({text[:20]}): confere e segue",
                  len(suite_calls(calls)) == 2 and len(claude_calls) == 1,
                  f"{suite_calls(calls)} {p.stderr[-400:]}")


def test_flaky_start_goes_on():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "once"
        calls = Path(tmp) / "suite-calls"
        suite = FAKE_SUITE.format(calls=str(calls)).replace(
            "broken = Path('quebra.txt').exists()\n",
            f"broken = not Path({str(mark)!r}).exists()\n"
            f"Path({str(mark)!r}).write_text('x')\n", 1)
        root, calls = repo_with_suite(tmp, suite=suite)
        p, claude_calls = launch(tmp, root)
        check("vermelho e depois verde: o run segue", len(claude_calls) == 1,
              p.stdout[-800:])
        check("os dois builds ficam no registro",
              [e["verde"] for e in events(root, "partida_conferida")] == [False, True],
              str(events(root, "partida_conferida")))


def test_inherited_work_is_not_the_starting_point():
    """A half-done item inherited from the previous run may be red; what must be
    green is the clone's HEAD, without the inheritance."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [orphan("a1")])
        calls = Path(tmp) / "suite-calls"
        (root / "tests").mkdir()
        f = root / "tests" / "run-all.sh"
        f.write_text(FAKE_SUITE.format(calls=str(calls)))
        f.chmod(0o755)
        _commits(root, "suite")
        previous_run(root)
        old = Path(tmp) / "old"
        git(root, "worktree", "add", "-q", str(old), OLD_BRANCH)
        (old / "quebra.txt").write_text("x")
        _commits(old, "half red")
        git(root, "worktree", "remove", "--force", str(old))
        p, claude_calls = launch(tmp, root)
        check("a run herdou o trabalho pela metade", f"inherits: `{OLD_BRANCH}`" in p.stdout,
              f"{p.stdout[:1500]} {p.stderr[-400:]}")
        first = suite_calls(calls)[:1]
        check("a partida conferida é o clone, sem o trabalho herdado",
              first and first[0]["red"] is False and first[0]["files"] == [], str(first))
        check("...e o item herdado roda", len(claude_calls) >= 1, p.stdout[-600:])


def test_no_verify_checks_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp, red=True)
        p, claude_calls = launch(tmp, root, "--for", "2h", "--no-verify")
        check("--no-verify: não confere, o item roda",
              not suite_calls(calls) and len(claude_calls) == 1, p.stdout[-600:])


def test_dry_run_says_what_the_launch_would_do():
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        args = ["--for", "2h", "--verify", SUITE, "--dry-run"]
        p, _ = launch(tmp, root, *args)
        check("--dry-run sem registro: avisa que a bateria roda antes",
              "before the first item" in p.stdout and not suite_calls(calls), p.stdout)
        record(root)
        p, _ = launch(tmp, root, *args)
        check("--dry-run com registro: diz que já passou",
              "already passed" in p.stdout and not suite_calls(calls), p.stdout)


def test_signal_during_the_check_closes_the_run_cleanly():
    with tempfile.TemporaryDirectory() as tmp:
        calls = Path(tmp) / "suite-calls"
        slow = FAKE_SUITE.format(calls=str(calls)) + "import time\ntime.sleep(60)\n"
        root, calls = repo_with_suite(tmp, suite=slow)
        binv = fake_claude(tmp, WORKS)
        env = {**os.environ, "PATH": f"{binv}:{os.environ['PATH']}",
               "FAKE_PLANO": str(plan_of(root)), "CEPA_RUN_READER": "off",
               "FAKE_CHAMADAS": str(Path(tmp) / "chamadas.jsonl"),
               "CEPA_WORKTREE_HOME": str(Path(tmp) / "worktrees"),
               "CEPA_RUN_SIGTERM_GRACE": "1"}
        proc = subprocess.Popen(
            [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root), "--for", "2h",
             "--verify", SUITE, "--no-analysis"], env=env, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        limit = time.time() + 60
        while not calls.exists() and time.time() < limit:
            time.sleep(0.2)
        proc.send_signal(signal.SIGTERM)
        out, err = proc.communicate(timeout=60)
        check("SIGTERM na conferência: sai com 143, sem traceback",
              proc.returncode == 143 and "Traceback" not in err,
              f"{proc.returncode} {err[-800:]}")
        check("...e diz que era a conferência da partida",
              "starting point" in err, err[-600:])
        ev = events(root, "run_interrompido")
        check("...com a fase no registro", ev and ev[0]["fase"] == "partida"
              and ev[0]["id"] is None, str(ev))


def test_check_cut_by_the_window_is_not_a_red():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        p, claude_calls = launch(tmp, root, "--for", "0.1m", "--min-reserve", "0.01m",
                                 "--slack", "0.02m", "--verify", "sleep 60")
        end = events(root, "run_end")
        check("janela acabou na conferência: termina por prazo, sem item",
              end and end[0]["motivo"] == "prazo" and not claude_calls,
              f"{end} {p.stdout[-600:]}")
        ev = events(root, "partida_conferida")
        check("...sem repetir o build nem registrar verde",
              len(ev) == 1 and not (root / ".git" / STORE).exists(), str(ev))


def test_red_start_goes_to_needs_you_on_the_desktop_panel():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, extra=("--verify", "echo 'FAILED tests/test_z.py::t - boom'; exit 1"))
        try:
            r.until("state=blocked:kind=question")
            code = None if r.proc.poll() is None else r.proc.returncode
            status_line, title = last_ones(r.out)
            check("o painel fica em Needs you, com a causa",
                  status_line == "state=blocked:kind=question:app=cepa-until:msg="
                  + b64("the starting point is red: fix it and start again"),
                  f"{code} {status_line!r} {r.out[-500:]!r}")
            check("no terminal: a sessão de fechamento não abre",
                  "closing session" not in r.out.lower(), r.out[-600:])
        finally:
            r.close()


def test_red_then_a_repeat_cut_by_the_window_still_stops():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        mark = Path(tmp) / "once"
        p, claude_calls = launch(
            tmp, root, "--for", "0.1m", "--min-reserve", "0.01m", "--slack", "0.05m",
            "--verify", f"if [ -f {mark} ]; then sleep 60; fi; touch {mark}; "
                        "echo 'FAILED tests/test_z.py::t - boom'; exit 1")
        end = events(root, "run_end")
        check("vermelho e repetição cortada: para como partida-vermelha",
              end and end[0]["motivo"] == "partida-vermelha" and not claude_calls,
              str(end))
        check("...nomeando o teste da 1ª rodada",
              end and "tests/test_z.py::t" in end[0]["detalhe"]
              and "failed once and the repeat did not finish" in end[0]["detalhe"],
              str(end))
        check("...e o painel do fim mostra a falha da 1ª rodada",
              "starting point: 1 test(s) failed" in p.stdout, p.stdout[-900:])


def maven_start(tmp, plays, *window):
    """A launch whose starting point is built by a fake `mvnw`: the Nth call does
    `plays[N-1]` (a red output to print, "" for green, None to hang)."""
    root = build_repo(tmp, [item("a1")])
    calls = Path(tmp) / "mvn-calls"
    f = root / "mvnw"
    f.write_text(
        "#!/usr/bin/env python3\nimport json, sys, time\nfrom pathlib import Path\n"
        f"calls, plays = Path({str(calls)!r}), {plays!r}\n"
        "n = len(calls.read_text().splitlines()) if calls.exists() else 0\n"
        "with calls.open('a') as f:\n    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "play = plays[n] if n < len(plays) else ''\n"
        "if play is None:\n    time.sleep(60)\n"
        "print(play)\nsys.exit(1 if play else 0)\n")
    f.chmod(0o755)
    _commits(root, "mvnw")
    p, claude_calls = launch(tmp, root, *(window or ("--for", "2h")),
                             "--verify", "./mvnw -B verify")
    argvs = [json.loads(l) for l in calls.read_text().splitlines()]
    return root, p, claude_calls, argvs


MVN_RED = "[ERROR] Failures:\n[ERROR]   {0}.bad:6 expected: <1> but was: <2>\n[ERROR] BUILD FAILURE"


def test_a_build_that_stops_early_is_covered_by_a_third_round():
    """Maven and Gradle stop at the first red module: green on the failed tests says
    nothing about the modules that never ran."""
    foo, bar = MVN_RED.format("FooTest"), MVN_RED.format("BarTest")
    with tempfile.TemporaryDirectory() as tmp:
        root, p, claude_calls, argvs = maven_start(tmp, [foo, "", bar])
        end = events(root, "run_end")[0]
        check("a 3ª rodada é o build inteiro",
              len(argvs) == 3 and "-Dtest=FooTest" in argvs[1]
              and argvs[2] == ["-B", "verify"], str(argvs))
        check("vermelho na 3ª: para, nomeando só o teste dela",
              end["motivo"] == "partida-vermelha" and "BarTest" in end["detalhe"]
              and "FooTest" not in end["detalhe"] and not claude_calls, str(end))
        check("...e o painel do fim mostra a falha da 3ª",
              "BarTest.bad" in p.stdout and "FooTest.bad" not in p.stdout,
              p.stdout[-900:])
    with tempfile.TemporaryDirectory() as tmp:
        root, p, claude_calls, argvs = maven_start(tmp, [foo, "", ""])
        base = events(root, "run_start")[0]["base"]
        kept = [e["commit"] for e in json.loads((root / ".git" / STORE).read_text())]
        check("verde na 3ª: o item roda e a partida entra no registro",
              len(claude_calls) == 1 and base in kept, f"{argvs} {kept}")
    with tempfile.TemporaryDirectory() as tmp:
        root, p, claude_calls, argvs = maven_start(
            tmp, [foo, "", None], "--for", "0.1m", "--min-reserve", "0.01m",
            "--slack", "0.05m")
        end = events(root, "run_end")[0]
        check("3ª cortada pela janela: não é vermelho, termina por prazo",
              len(argvs) == 3 and end["motivo"] == "prazo", f"{argvs} {end}")


def test_no_folder_for_the_throwaway_worktree_does_not_kill_the_run():
    mod = cepa_run_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [])
        blocked = Path(tmp) / "a-file"
        blocked.write_text("x")
        mod.E = {**os.environ, mod.ENV_WORKTREE_HOME: str(blocked)}
        try:
            got = mod.verify_at(root, git(root, "rev-parse", "HEAD"), "true", 10,
                                Path(tmp) / "log")
        except OSError as e:
            got = e
        check("pasta que não pode ser criada: volta o motivo, não uma exceção",
              isinstance(got, tuple) and got[0] is False
              and got[2].startswith(mod.NO_WORKTREE), repr(got))


def test_no_room_for_the_throwaway_worktree_is_not_a_red():
    """The build never ran, so the run goes on as it did before the check."""
    with tempfile.TemporaryDirectory() as tmp:
        root, calls = repo_with_suite(tmp)
        # The throwaway worktree's checkout fails; the run's own worktree does not.
        hook = root / ".git" / "hooks" / "post-checkout"
        hook.parent.mkdir(exist_ok=True)
        hook.write_text("#!/bin/sh\ncase \"$PWD\" in *cepa-pair-*) exit 1;; esac\n")
        hook.chmod(0o755)
        p, claude_calls = launch(tmp, root)
        got = events(root, "partida_conferida")
        check("a worktree descartável não abriu (o cenário vale)",
              len(got) == 1 and "could not open a worktree" in str(got[0]["motivo"]),
              str(got))
        check("...a tela diz que não conferiu e o item roda",
              "starting point not checked" in p.stdout and len(claude_calls) == 1,
              p.stdout[-800:])


def test_red_start_does_not_wait_for_an_answer():
    """On a terminal the end asks about what waits for the owner; a run that did
    not start has nothing to ask and must not hold the screen."""
    with tempfile.TemporaryDirectory() as tmp:
        waits = item("a2", human_pending="valide na tela")
        r = Run(tmp, items=[item("a1"), waits],
                extra=("--no-pre-read", "--no-auto-land", "--verify", "exit 1"),
                auto_land=False)
        try:
            check("partida vermelha com item esperando o dono: chega ao fim sem resposta",
                  r.until("Not started:", timeout=40), r.out[-900:])
        finally:
            r.close()


def test_a_deferred_item_records_its_commit():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_pair(tmp, ["a1", "a2"])
        mid = events_of(led, "verify_adiado", id="a2")
        kept = [e["commit"] for e in json.loads((root / ".git" / STORE).read_text())]
        check("o item adiado, verde no fim do run, entra no registro",
              mid and mid[0]["commit"] in kept, f"{mid} {kept}")


def cepa_run_module():
    loader = importlib.machinery.SourceFileLoader(
        "cepa_run_start", str(CEPA_UNTIL.parent / "cepa-run"))
    spec = importlib.util.spec_from_loader("cepa_run_start", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_the_record_file():
    mod = cepa_run_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [])
        store = root / ".git" / STORE
        read = lambda: json.loads(store.read_text())  # noqa: E731
        mod.record_green(root, "c1", "x", 1)
        mod.record_green(root, "c2", "x", 1)
        mod.record_green(root, "c1", "x", 9)
        check("o mesmo commit e comando ficam uma vez, no fim",
              [(e["commit"], e["seconds"]) for e in read()] == [("c2", 1), ("c1", 9)],
              str(read()))
        for n in range(mod.GREEN_BUILDS_KEPT + 5):
            mod.record_green(root, f"n{n}", "x", 1)
        check("o registro guarda só os mais novos",
              len(read()) == mod.GREEN_BUILDS_KEPT
              and read()[-1]["commit"] == f"n{mod.GREEN_BUILDS_KEPT + 4}", str(len(read())))
        store.write_text('[{"commit": "c1"}, {"commit": "c1", "command": 3}]')
        check("entrada sem comando legível não conta",
              mod.green_on_record(root, "c1", "x") is None
              and mod._green_builds(store) == [], str(mod._green_builds(store)))
        # A git that fails without a word must not read as "no file changed".
        store.write_text('[{"commit": "c1", "command": "x"}]')
        real = mod.git
        mod.git = lambda args, *a, **k: (1, "") if args[0] == "diff" else real(args, *a, **k)
        check("git que falha calado na comparação não vale como registro",
              mod.green_on_record(root, "c2", "x") is None)


def main():
    print("cepa-run — ponto de partida conferido\n")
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
