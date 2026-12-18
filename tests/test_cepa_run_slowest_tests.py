#!/usr/bin/env python3
"""CS-4 of docs/spec/tempos-do-run.md: the run ledger keeps the slowest test files
of each build, when the build reports them. A build that prints the
`mais lentos:` block of `tests/run-all.sh` leaves, in its `verify` event of the
`<run>.jsonl`, `mais_lentos`: the files and the seconds of each one. A build
without that block leaves the field absent and the run goes on.

Run with `python3 tests/test_cepa_run_slowest_tests.py`.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common" / "bin"))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until,
    _until_module)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
import test_cepa_until_dead_supervisor as dead  # noqa: E402
import _run_times  # noqa: E402

# The tail of a real `tests/run-all.sh` summary (tests/run-all.sh, "mais lentos:").
SUMMARY = (
    "─────────────────────────────────────────\n"
    "arquivos rodados: 3 de 3\n"
    "mais lentos:\n"
    "  412s  tests/test_cepa_until.py\n"
    "  97s  tests/test_cepa_queue.py\n"
    "  3s  tests/test_x.py\n"
    "OK\n")


def test_the_block_is_read_into_files_and_seconds_in_order():
    got = _run_times.slowest_tests("ok tests/a.py (3s)\n" + SUMMARY)
    check("três arquivos, o mais lento primeiro, com os segundos",
          got == [{"arquivo": "tests/test_cepa_until.py", "segundos": 412},
                  {"arquivo": "tests/test_cepa_queue.py", "segundos": 97},
                  {"arquivo": "tests/test_x.py", "segundos": 3}], str(got))
    check("sem o bloco: nada (None)", _run_times.slowest_tests("BUILD SUCCESS\n") is None)
    check("bloco vazio: nada (None)",
          _run_times.slowest_tests("mais lentos:\ncom falha: 1\n") is None)
    check("texto que não é texto: nada, sem exceção", _run_times.slowest_tests(None) is None)
    two = _run_times.slowest_tests("mais lentos:\n  9s  tests/old.py\n" + SUMMARY)
    check("dois blocos no trecho: vale o último",
          [f["arquivo"] for f in two or []][0] == "tests/test_cepa_until.py", str(two))


def run_with(tmp, verify):
    root = build_repo(tmp, [item("a1")])
    binv = fake_claude(tmp, WORKS)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", verify, "--no-analysis"],
                     extra_env={"COLUMNS": "100"})
    builds = [e for e in ledger_of(root) if e.get("evento") == "verify"]
    return p, builds


def test_a_build_with_the_block_leaves_the_files_and_seconds_in_the_ledger():
    with tempfile.TemporaryDirectory() as tmp:
        summary = Path(tmp) / "summary.txt"
        summary.write_text(SUMMARY, encoding="utf-8")
        p, builds = run_with(tmp, f"cat {summary}")
        check("um build do a1 no registro", len(builds) == 1, str(builds))
        b = builds[0] if builds else {}
        check("o evento verify traz os arquivos e os segundos de cada um",
              b.get("mais_lentos") == [
                  {"arquivo": "tests/test_cepa_until.py", "segundos": 412},
                  {"arquivo": "tests/test_cepa_queue.py", "segundos": 97},
                  {"arquivo": "tests/test_x.py", "segundos": 3}], str(b))
        check("o run termina com saída 0", p.returncode == 0, (p.stdout + p.stderr)[-1500:])


def test_a_build_without_the_block_leaves_the_field_absent_and_the_run_goes_on():
    with tempfile.TemporaryDirectory() as tmp:
        p, builds = run_with(tmp, "echo BUILD SUCCESS")
        check("um build do a1 no registro", len(builds) == 1, str(builds))
        b = builds[0] if builds else {}
        check("o build verde ficou registrado", b.get("verde") is True, str(b))
        check("sem o bloco, o campo fica ausente", "mais_lentos" not in b, str(b))
        check("o run termina com saída 0", p.returncode == 0, (p.stdout + p.stderr)[-1500:])


def test_the_block_of_an_earlier_build_never_goes_to_a_later_one():
    # Red then green on the same code: the first build prints the block, the
    # repeat does not. The repeat's event must not inherit the first one's files.
    with tempfile.TemporaryDirectory() as tmp:
        summary = Path(tmp) / "summary.txt"
        summary.write_text(SUMMARY, encoding="utf-8")
        cont = Path(tmp) / "n-verify"
        verify = (f"n=$(cat {cont} 2>/dev/null || echo 0); echo $((n+1)) > {cont}; "
                  f"if [ $n -eq 0 ]; then cat {summary}; exit 1; fi; echo BUILD SUCCESS")
        p, builds = run_with(tmp, verify)
        check("dois builds do a1: o vermelho e a repetição", len(builds) >= 2, str(builds))
        if len(builds) >= 2:
            check("o vermelho traz o bloco dele", bool(builds[0].get("mais_lentos")),
                  str(builds[0]))
            check("a repetição, sem bloco, não herda o do build anterior",
                  "mais_lentos" not in builds[1], str(builds[1]))


def test_the_closing_build_of_a_dead_run_also_records_the_slowest_files():
    # `cepa run close-dead` runs the full build in its own command and writes its
    # own `verify` event (`fechamento`): it must carry the block too.
    with tempfile.TemporaryDirectory() as tmp:
        summary = Path(tmp) / "summary.txt"
        summary.write_text(SUMMARY, encoding="utf-8")
        saved = dead.VERIFY
        dead.VERIFY = f"cat {summary}"
        try:
            root, start = dead.night_that_died(tmp)
        finally:
            dead.VERIFY = saved
        p = dead.closes(root, dead.run_of(start), "--yes")
        check("o close-dead sai 0 com o build verde", p.returncode == 0,
              p.stdout + p.stderr)
        closing = [e for e in ledger_of(root)
                   if e.get("evento") == "verify" and e.get("fechamento")]
        check("um build de fechamento no registro", len(closing) == 1, str(closing))
        check("...com os arquivos mais lentos e os segundos",
              bool(closing) and closing[0].get("mais_lentos") == _run_times.slowest_tests(SUMMARY),
              str(closing))


def test_the_slowest_files_go_to_one_event_and_a_build_that_never_ran_reports_none():
    run = _until_module()
    run._LAST_BUILD["mais_lentos"] = [{"arquivo": "tests/a.py", "segundos": 5}]
    first = run.take_slowest({"evento": "verify", "segundos": 5})
    second = run.take_slowest({"evento": "verify", "segundos": 5})
    check("o primeiro evento do build leva os arquivos",
          first.get("mais_lentos") == [{"arquivo": "tests/a.py", "segundos": 5}], str(first))
    check("um segundo evento não leva os mesmos arquivos de novo",
          "mais_lentos" not in second, str(second))
    run._LAST_BUILD["mais_lentos"] = [{"arquivo": "tests/a.py", "segundos": 5}]
    nobuild = run.take_slowest({"evento": "verify", "verde": True, "par": "a2"})
    check("um evento sem `segundos` (não rodou build) não leva arquivos",
          "mais_lentos" not in nobuild, str(nobuild))
    with tempfile.TemporaryDirectory() as tmp:
        # A build left its files unclaimed; then a pair check cannot even open its
        # worktree (not a git repo): its event must not report the old files.
        run._LAST_BUILD["mais_lentos"] = [{"arquivo": "tests/old.py", "segundos": 9}]
        green, sec, reason = run.verify_at(tmp, "deadbeef", "true", 60,
                                           str(Path(tmp) / "x.log"))
        ev = run.take_slowest({"evento": "verify", "segundos": int(sec)})
        check("o build que nem abriu a árvore não rodou", green is False
              and run.NO_WORKTREE in (reason or ""), str((green, reason)))
        check("...e não herda os arquivos do build anterior",
              "mais_lentos" not in ev, str(ev))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
