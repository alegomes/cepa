#!/usr/bin/env python3
"""cepa-run — the full build runs once per batch of `done` items
(spec docs/spec/full-build-per-batch.md).

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_batch_verify`.
"""

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import (  # noqa: E402
    _commits, git, plan_of, state_of, status)
from test_cepa_run_pair_verify import (  # noqa: E402
    FAKE_SUITE, SUITE, WORKS_ODD, ev, run, run_odd)
import test_cepa_run_java_builds as java  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common" / "bin"))
from _run_times import delivered_items  # noqa: E402

FIVE = ["a1", "a2", "a3", "a4", "a5"]


def mids(led):
    return [(e["id"], e["verde"]) for e in ev(led, "verify", no_meio=True)]


def left_builds(led):
    """The full builds of a batch's last commit, run in a throwaway tree."""
    return [(e["id"], e["verde"]) for e in ev(led, "verify", adiado=True)
            if not e.get("repeticao")]


def test_red_inside_the_batch_takes_off_the_culprit_and_what_came_after():
    with tempfile.TemporaryDirectory() as tmp:
        # 7 items: a4's second try lands in a batch that closes with a5 redone.
        root, p, seen, led = run(tmp, FIVE + ["a6", "a7"], breaks="a4")
        check("a busca para no primeiro commit vermelho, na ordem",
              mids(led)[:3] == [("a2", True), ("a3", True), ("a4", False)],
              str(mids(led)))
        check("o que sobrou (a2, a3) ganha um build completo no commit de a3",
              left_builds(led)[:1] == [("a3", True)], str(left_builds(led)))
        check("só a4 tem volta vermelha",
              ev(led, "volta_vermelha", id="a4")
              and not [i for i in ("a2", "a3", "a5")
                       if ev(led, "volta_vermelha", id=i)], str(led))
        check("o registro diz que a5 saiu junto com a4",
              ev(led, "verify", id="a5", verde=False, fora_com="a4"), str(led))
        check("a2, a3 e a5 terminam done (a5 refeito)",
              all(status(root, i)["status"] == "done"
                  for i in ("a2", "a3", "a5")), p.stdout[-1200:])
        check("a4 não fica done", status(root, "a4")["status"] != "done",
              str(status(root, "a4")))


def test_red_on_the_closing_item_gives_the_rest_of_the_batch_a_full_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run(tmp, FIVE, breaks="a5")
        check("os três commits anteriores são verdes",
              mids(led)[:3] == [("a2", True), ("a3", True), ("a4", True)],
              str(mids(led)))
        check("depois de tirar a5, build completo no commit de a4",
              left_builds(led)[:1] == [("a4", True)], str(left_builds(led)))
        check("a2, a3 e a4 done; a5 não",
              all(status(root, i)["status"] == "done"
                  for i in ("a2", "a3", "a4"))
              and status(root, "a5")["status"] != "done", p.stdout[-1200:])


def test_batch_still_open_at_the_end_blames_the_item_in_the_middle():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run(tmp, ["a1", "a2", "a3", "a4"], breaks="a3")
        check("a3 tem volta vermelha e a4 não",
              ev(led, "volta_vermelha", id="a3")
              and not ev(led, "volta_vermelha", id="a4"), str(led))
        check("a4 volta a pending sem culpa",
              status(root, "a4")["status"] == "pending",
              str(status(root, "a4")))
        check("a2 é conferido sozinho depois e fica",
              left_builds(led) == [("a4", False), ("a2", True)]
              and status(root, "a2")["status"] == "done", str(led))
        branch = ev(led, "run_start")[0]["branch"]
        log = subprocess.run(["git", "log", "--format=%s", branch], cwd=root,
                             capture_output=True, text=True).stdout.split()
        check("a3 e a4 saem da branch do run, a2 fica",
              "a2" in log and "a3" not in log and "a4" not in log, str(log))


# Each tree fails `test_q.py` with `quebra.txt` and `test_z.py` with `z.txt`;
# with arguments, only the tests asked for run.
TWO_TESTS_SUITE = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    "from pathlib import Path\n"
    "red = [t for t, f in (('tests/test_q.py', 'quebra.txt'),\n"
    "                      ('tests/test_z.py', 'z.txt'))\n"
    "       if Path(f).exists() and (not sys.argv[1:] or t in sys.argv[1:])]\n"
    "if red:\n"
    "    print('com falha: %d' % len(red))\n"
    "    for t in red:\n"
    "        print('  - ' + t)\n"
    "    sys.exit(1)\n")

# a2 breaks test_z; a4 fixes it and breaks test_q.
WORKS_Z = WORKS_ODD.replace(
    "subprocess.run(['git', 'add', '-A'], check=True)\n",
    "if ident == 'a2':\n"
    "    open('z.txt', 'w').write('x')\n"
    "if ident == 'a4' and os.path.exists('z.txt'):\n"
    "    os.remove('z.txt')\n"
    "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def test_what_is_left_red_is_searched_again():
    """a2 breaks a test that a4 fixes: the batch's last commit only shows a4's
    red, and the full build over what is left is what finds a2's."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(i) for i in FIVE])
        (root / "tests").mkdir(exist_ok=True)
        suite = root / "tests" / "run-all.sh"
        suite.write_text(TWO_TESTS_SUITE)
        suite.chmod(0o755)
        _commits(root, "suite")
        binv = fake_claude(tmp, WORKS_Z)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", SUITE],
                         extra_env={"FAKE_QUEBRA": "a4"})
        led = ledger_of(root)
        check("o que sobrou de a4 vem vermelho no commit de a3",
              left_builds(led)[:1] == [("a3", False)], str(left_builds(led)))
        check("a2 também leva volta vermelha",
              ev(led, "volta_vermelha", id="a2"), str(led))
        check("a3 volta sem culpa", not ev(led, "volta_vermelha", id="a3"),
              str(led))


def test_item_that_does_not_close_done_neither_closes_nor_fills_the_batch():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_odd(
            tmp, ["a1", "a2", "a3", "a4", "a5", "a6"], FAKE_BLOQUEIA="a3")
        check("o lote é a2, a4, a5 e a6",
              [(e["id"], e["lote"]) for e in ev(led, "verify_adiado")] ==
              [("a2", 1), ("a4", 2), ("a5", 3)],
              str(ev(led, "verify_adiado")))
        check("2 builds completos", len(seen) == 2, str(seen))


WORKS_EMPTY = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_VAZIO'):\n"
    "    marca(ident, status='done', evidence='nada a commitar')\n"
    "    sys.exit(0)\n", 1)


def test_done_without_commit_inside_the_batch_does_not_stop_the_undo():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(i) for i in
                                ("a1", "a2", "a3", "a4", "a5", "a6")])
        calls = Path(tmp) / "suite-calls"
        (root / "tests").mkdir(exist_ok=True)
        suite = root / "tests" / "run-all.sh"
        from test_cepa_run_pair_verify import FAKE_SUITE
        suite.write_text(FAKE_SUITE.format(calls=str(calls)))
        suite.chmod(0o755)
        _commits(root, "suite")
        binv = fake_claude(tmp, WORKS_EMPTY)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", SUITE],
                         extra_env={"FAKE_QUEBRA": "a2", "FAKE_VAZIO": "a3"})
        led = ledger_of(root)
        ends = ev(led, "run_end")
        check("o run não para por commit que não saiu",
              ends and ends[0]["motivo"] != "verify-vermelho", str(ends))
        check("a2 sai da branch com volta vermelha",
              ev(led, "volta_vermelha", id="a2"), str(led))
        check("a4 termina done", status(root, "a4")["status"] == "done",
              str(status(root, "a4")))


def test_branch_switch_leaves_every_item_of_the_open_batch_unchecked():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_odd(tmp, ["a1", "a2", "a3", "a4"],
                                     FAKE_TROCA="a4")
        check("a2 e a3 gravados como sem conferir",
              [e["id"] for e in ev(led, "verify_adiado_sem_conferir")] ==
              ["a2", "a3"], str(led))
        check("o resumo cita cada um uma vez, como preso",
              all(p.stdout.count(f"- {i}: delivered, but its deferred full "
                                 "build did not run") == 1
                  for i in ("a2", "a3")), p.stdout[-2500:])
        # a4 switched the branch without closing `done`: it is not a delivery.
        ends = ev(led, "run_end")
        check("só a1 conta no run_end",
              ends and ends[0]["entregues"] == 1, str(ends))
        check("a linha Delivered do resumo conta 1",
              "Delivered: 1 item(s)" in p.stdout.splitlines(),
              p.stdout[-1500:])
        check("o cabeçalho do resumo conta 1",
              "1 delivered" in p.stdout, p.stdout[-2500:])
        check("`cepa run times` conta o mesmo",
              delivered_items(led) == 1, str(delivered_items(led)))


def test_all_queues_never_built_event_names_each_items_queue():
    """`CS-1` exists in queues `a` and `b`, both in the open batch when the
    agent of `z1` switches the branch."""
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {"a": [item("a1"), item("CS-1")],
                                     "b": [item("CS-1"), item("z1")]})
        (root / "tests").mkdir(exist_ok=True)
        f = root / "tests" / "run-all.sh"
        f.write_text(FAKE_SUITE.format(calls=str(Path(tmp) / "suite-calls")))
        f.chmod(0o755)
        _commits(root, "suite")
        body = al.DONE_IN_ITS_QUEUE.replace(
            "subprocess.run(cp + ['start'",
            "if ident == 'z1':\n"
            "    subprocess.run(['git', 'checkout', '-qb', 'outra'], check=True)\n"
            "    sys.exit(0)\n"
            "subprocess.run(cp + ['start'", 1)
        p, _ = al._run(tmp, root, ["--all", "--for", "1h", "--verify", SUITE,
                                   "--no-analysis"], claude_body=body)
        led = [json.loads(l) for l in next(
            (root / ".claude" / "queues" / "_all" / "until").glob("*.jsonl"))
            .read_text().splitlines()]
        off = [(e.get("fila"), e["id"])
               for e in ev(led, "verify_adiado_sem_conferir")]
        check("cada evento sem conferir leva a fila do próprio item",
              off == [("a", "CS-1"), ("b", "CS-1")],
              f"{off} {p.stdout[-1500:]}")
        check("`cepa run times` conta só a1", delivered_items(led) == 1,
              str(delivered_items(led)))


def test_commit_verified_whole_during_the_search_is_not_built_again():
    """Maven stops at the first red module, so a green commit of the search gets
    the whole build there; what is left is then already verified."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = java.run(tmp, ["a1", "a2", "a3"], "mvnw",
                                      "./mvnw -B clean verify", java.MAVEN_RED,
                                      breaks="a3")
        whole = [c["argv"] for c in seen if c["files"] == ["a1.txt", "a2.txt"]
                 and c["argv"] == ["-B", "clean", "verify"]]
        check("um só build inteiro no commit de a2", len(whole) == 1, str(seen))


def test_cs1_five_green_items_run_two_full_builds():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run(tmp, FIVE)
        check("5 itens done", all(status(root, i)["status"] == "done"
                                  for i in FIVE), p.stdout[-800:])
        check("o build completo rodou 2 vezes para 5 itens", len(seen) == 2,
              f"{len(seen)}: {seen}")
        check("a 2ª rodada tem os commits dos 4 itens do lote",
              len(seen) == 2 and {f"{i}.txt" for i in FIVE} <= set(seen[1]["files"]),
              str(seen))
        check("a2, a3 e a4 adiados nas posições 1, 2 e 3 do lote",
              [(e["id"], e.get("lote")) for e in ev(led, "verify_adiado")] ==
              [("a2", 1), ("a3", 2), ("a4", 3)], str(ev(led, "verify_adiado")))
        check("o registro dá a2, a3 e a4 verdes junto com a5",
              all(ev(led, "verify", id=i, verde=True, par="a5")
                  for i in ("a2", "a3", "a4")), str(ev(led, "verify")))


def run_sized(tmp, size):
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in FIVE])
    calls = Path(tmp) / "suite-calls"
    (root / "tests").mkdir(exist_ok=True)
    suite = root / "tests" / "run-all.sh"
    suite.write_text(FAKE_SUITE.format(calls=str(calls)))
    suite.chmod(0o755)
    _commits(root, "suite")
    binv = fake_claude(tmp, WORKS_ODD)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE, "--batch", size])
    seen = calls.read_text().splitlines() if calls.exists() else []
    return root, p, seen, ledger_of(root)


def test_cs2_batch_option_sets_how_many_items_one_build_checks():
    for size, builds, deferred in (("1", 5, []),
                                   ("2", 3, [("a2", 1), ("a4", 1)])):
        with tempfile.TemporaryDirectory() as tmp:
            root, p, seen, led = run_sized(tmp, size)
            check(f"--batch {size}: 5 itens done",
                  all(status(root, i)["status"] == "done" for i in FIVE),
                  p.stdout[-800:] + p.stderr[-800:])
            check(f"--batch {size}: {builds} builds completos",
                  len(seen) == builds, f"{len(seen)}: {seen}")
            got = [(e["id"], e["lote"]) for e in ev(led, "verify_adiado")]
            check(f"--batch {size}: adiados {deferred}", got == deferred,
                  str(got))
            if deferred:
                check(f"--batch {size}: a tela diz o tamanho do lote",
                      f"item 1 of a batch of {size} " in p.stdout,
                      p.stdout[-1500:])


def test_cs3_batch_below_one_or_not_a_number_is_refused_before_the_run():
    for value in ("0", "-1", "abc", "1.5", ""):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1")])
            binv = fake_claude(tmp, WORKS_ODD)
            before = git(root, "for-each-ref")
            p, calls = run_until(root, binv, plan_of(root),
                                 ["--for", "2h", "--batch", value])
            tag = f"--batch {value!r}"
            check(f"{tag}: sai com 2", p.returncode == 2,
                  f"saiu {p.returncode}: {p.stdout[-500:]}")
            # The usage text also cites --batch: only the error line counts.
            error = [l for l in p.stderr.splitlines() if l.startswith("✗ ")]
            check(f"{tag}: a recusa cita --batch, o valor e o que é aceito",
                  len(error) == 1 and "argument --batch:" in error[0]
                  and repr(value) in error[0]
                  and "whole number from 1 up (1 = one full build per item)"
                  in error[0], p.stderr[-500:])
            check(f"{tag}: nenhum registro de run",
                  not (plan_of(root).parent / "until").exists(),
                  str(ledger_of(root))[:500])
            check(f"{tag}: nenhuma branch nem worktree de run",
                  git(root, "for-each-ref") == before
                  and not (Path(tmp) / "worktrees").exists(),
                  git(root, "for-each-ref"))
            check(f"{tag}: item intocado e claude não chamado",
                  status(root, "a1")["status"] == "pending" and not calls,
                  f"{status(root, 'a1')} {calls}")


def test_cs3_help_says_a_batch_below_one_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        p, _ = run_until(root, fake_claude(tmp, "pass"), plan_of(root),
                         ["--help"])
        text = " ".join(p.stdout.split())
        check("o --help diz que --batch abaixo de 1 é recusado",
              "a value below 1 is refused" in text, text)


# The item named in FAKE_TRAVA creates a ref under the name of a2's side branch,
# so git cannot create that branch and the undo of a2 fails.
WORKS_NO_UNDO = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_TRAVA'):\n"
    "    import subprocess as _sp\n"
    "    cur = _sp.run(['git', 'branch', '--show-current'], capture_output=True,\n"
    "                  text=True, check=True).stdout.strip()\n"
    "    _sp.run(['git', 'branch', cur + '-vermelho-a2/x'], check=True)\n", 1)


def run_no_undo(tmp, ids, lock):
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    (root / "tests").mkdir(exist_ok=True)
    suite = root / "tests" / "run-all.sh"
    suite.write_text(FAKE_SUITE.format(calls=str(Path(tmp) / "suite-calls")))
    suite.chmod(0o755)
    _commits(root, "suite")
    binv = fake_claude(tmp, WORKS_NO_UNDO)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE],
                     extra_env={"FAKE_QUEBRA": "a2", "FAKE_TRAVA": lock})
    return root, p, ledger_of(root)


def test_undo_failure_inside_the_batch_stops_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_no_undo(tmp, FIVE + ["a6"], "a5")
        ends = ev(led, "run_end")
        check("o run para por vermelho que não deu para desfazer",
              ends and ends[0]["motivo"] == "verify-vermelho", str(ends))
        check("os itens depois de a2 não voltam para pending",
              all(status(root, i)["status"] == "done"
                  for i in ("a3", "a4", "a5")), p.stdout[-1500:])
        check("o resumo dá a5 como travado por isso",
              "- a5: red build after a2 and I could not undo" in p.stdout,
              p.stdout[-2500:])
        check("a6 não começa", not ev(led, "item_start", id="a6"), str(led))


def test_undo_failure_at_the_end_of_the_queue_is_recorded():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_no_undo(tmp, ["a1", "a2", "a3"], "a3")
        check("o registro grava verify_adiado_sem_desfazer",
              ev(led, "verify_adiado_sem_desfazer"), str(led))


def branch_log(root, led):
    branch = ev(led, "run_start")[0]["branch"]
    return subprocess.run(["git", "log", "--format=%s", branch], cwd=root,
                          capture_output=True, text=True).stdout.split()


# The 1st attempt of a3 commits and leaves the item open; the 2nd closes it
# `done` with no commit of its own.
WORKS_TWO_TRIES = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == 'a3':\n"
    "    if os.path.exists('a3.txt'):\n"
    "        marca(ident, status='done', evidence='ok')\n"
    "    else:\n"
    "        import subprocess as _sp\n"
    "        open('a3.txt', 'w').write('feito')\n"
    "        _sp.run(['git', 'add', '-A'], check=True)\n"
    "        _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "                 'commit', '-qm', 'a3'], check=True)\n"
    "    sys.exit(0)\n", 1)


def run_with(tmp, ids, body, suite=None, args=(), **env):
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    (root / "tests").mkdir(exist_ok=True)
    f = root / "tests" / "run-all.sh"
    f.write_text(suite or FAKE_SUITE.format(calls=str(Path(tmp) / "suite-calls")))
    f.chmod(0o755)
    _commits(root, "suite")
    binv = fake_claude(tmp, body)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE, *args], extra_env=env)
    return root, p, ledger_of(root)


def test_done_on_a_later_attempt_without_commit_still_blocks_the_undo():
    """a3 committed on its 1st attempt and closed `done` on the 2nd with no new
    commit: its work is on the branch, so a2's undo must not reset over it."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["a1", "a2", "a3"], WORKS_TWO_TRIES,
                                FAKE_QUEBRA="a2")
        check("a3 fechou done sem commit na 2a tentativa",
              ev(led, "done_sem_commit", id="a3"), str(led))
        log = branch_log(root, led)
        check("o commit de a3 continua na branch do run", "a3" in log, str(log))
        check("o undo recusado fica registrado",
              ev(led, "verify_adiado_sem_desfazer"), str(led))


# The item named in FAKE_TRAVA creates a ref under the name of the side branch
# of FAKE_PRESO, so the undo of that one fails.
def locked(body):
    return body.replace(
        "ident = primeiro_pendente()\n",
        "ident = primeiro_pendente()\n"
        "if ident == os.environ.get('FAKE_TRAVA'):\n"
        "    import subprocess as _sp\n"
        "    cur = _sp.run(['git', 'branch', '--show-current'], capture_output=True,\n"
        "                  text=True, check=True).stdout.strip()\n"
        "    _sp.run(['git', 'branch', cur + '-vermelho-'\n"
        "             + os.environ['FAKE_PRESO'] + '/x'], check=True)\n", 1)


def unchecked(led):
    return [e["id"] for e in ev(led, "verify_adiado_sem_conferir")]


def test_undo_failure_records_the_items_before_the_culprit_as_unchecked():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["a1", "a2", "a3"], locked(WORKS_ODD),
                                FAKE_QUEBRA="a3", FAKE_TRAVA="a3",
                                FAKE_PRESO="a3")
        check("a2 gravado como sem conferir", unchecked(led) == ["a2"], str(led))
        check("...com o motivo",
              ev(led, "verify_adiado_sem_conferir", motivo="verify-vermelho"),
              str(led))
        check("o resumo diz que a2 ficou sem build completo",
              "- a2: delivered, but its deferred full build did not run"
              in p.stdout, p.stdout[-2000:])
        ends = ev(led, "run_end")
        check("só a1 conta como entregue",
              ends and ends[0]["entregues"] == 1, str(ends))
        check("`cepa run times` conta o mesmo que o run_end",
              ends and delivered_items(led) == ends[0]["entregues"],
              f"{delivered_items(led)} {ends}")
        check("o run_end conta 2 travados",
              [e["travados"] for e in ends] == [2], str(ends))
        check("o stdout diz que 2 itens travaram",
              "Stuck: 2 item(s)" in p.stdout.splitlines(), p.stdout[-1500:])


def test_no_undo_after_a_failed_undo_of_an_item_inside_the_batch():
    """a4 breaks test_q and cannot be undone; a2 breaks test_z (fixed by a4), so
    a build over a2..a3 would be red and reset over a4 and a5."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(
            tmp, FIVE, locked(WORKS_Z), suite=TWO_TESTS_SUITE,
            FAKE_QUEBRA="a4", FAKE_TRAVA="a5", FAKE_PRESO="a4")
        log = branch_log(root, led)
        check("a4 e a5 continuam na branch do run",
              "a4" in log and "a5" in log, str(log))
        check("a2 e a3 gravados como sem conferir",
              unchecked(led) == ["a2", "a3"], str(led))


def test_no_undo_after_a_failed_undo_of_the_closing_item():
    """a5 breaks test_q and cannot be undone; a2 breaks test_z (fixed by a5)."""
    works = WORKS_Z.replace("ident == 'a4' and", "ident == 'a5' and", 1)
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(
            tmp, FIVE, locked(works), suite=TWO_TESTS_SUITE,
            FAKE_QUEBRA="a5", FAKE_TRAVA="a5", FAKE_PRESO="a5")
        log = branch_log(root, led)
        check("a5 continua na branch do run", "a5" in log, str(log))
        check("a2, a3 e a4 gravados como sem conferir",
              unchecked(led) == ["a2", "a3", "a4"], str(led))
        ends = ev(led, "run_end")
        check("só a1 conta como entregue",
              ends and ends[0]["entregues"] == 1, str(ends))


# a3b (listed after a3) opens a human route on its 1st try, and a2's 2nd try
# closes it. On its 2nd try a3b commits and closes `blocked`. a2 breaks the
# suite only the 1st time.
WORKS_COMES_BACK = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "marcas = os.environ['FAKE_CHAMADAS'] + '.'\n"
    "def primeira(nome):\n"
    "    if os.path.exists(marcas + nome):\n"
    "        return False\n"
    "    open(marcas + nome, 'w').write('x')\n"
    "    return True\n"
    "if ident == 'a3b' and primeira('a3b'):\n"
    "    marca(ident, human_pending='esperar', route_kind='external-block',\n"
    "          owner_question='Pronto? Recomendo sim.')\n"
    "    sys.exit(0)\n"
    "if ident == 'a2':\n"
    "    if primeira('a2'):\n"
    "        os.environ['FAKE_QUEBRA'] = 'a2'\n"
    "    else:\n"
    "        marca('a3b', human_pending=None)\n"
    "bloqueia = ident == 'a3b'\n", 1).replace(
    "marca(ident, status='done', evidence='ok')",
    "marca(ident, status='blocked' if bloqueia else 'done', evidence='ok')")


def test_undo_of_an_older_item_still_sees_what_was_delivered_after_a_return():
    """a3b first ran with 3 items delivered. The batch check then returns a2 and
    a3, and both are delivered again: a3b's undo must still see them."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(
            tmp, ["a1", "a2", "a3", "a3b", "a4", "a5"], WORKS_COMES_BACK)
        check("a3b voltou depois de a2 e a3 refeitos",
              len(ev(led, "item_start", id="a3b")) == 2, str(led))
        log = branch_log(root, led)
        check("a2 e a3 continuam na branch do run",
              "a2" in log and "a3" in log, str(log))


# x opens a human route on its 1st try; a3 closes `done` with no commit; b
# reopens a3, which now commits and lets x go on; x then breaks the suite.
WORKS_EMPTY_THEN_COMMITS = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "marcas = os.environ['FAKE_CHAMADAS'] + '.'\n"
    "def primeira(nome):\n"
    "    if os.path.exists(marcas + nome):\n"
    "        return False\n"
    "    open(marcas + nome, 'w').write('x')\n"
    "    return True\n"
    "if ident == 'x' and primeira('x'):\n"
    "    marca(ident, human_pending='esperar', route_kind='external-block',\n"
    "          owner_question='Pronto? Recomendo sim.')\n"
    "    sys.exit(0)\n"
    "if ident == 'a3':\n"
    "    if primeira('a3'):\n"
    "        marca(ident, status='done', evidence='nada a commitar')\n"
    "        sys.exit(0)\n"
    "    marca('x', human_pending=None)\n"
    "if ident == 'b':\n"
    "    marca('a3', status='pending')\n"
    "    marca(ident, status='blocked', evidence='ok')\n"
    "    sys.exit(0)\n", 1)


def test_item_that_commits_after_an_empty_done_blocks_the_undo():
    """a3 closed `done` with no commit, was reopened and committed: the undo of
    x, older than that commit, must not reset over it."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["x", "a3", "b"], WORKS_EMPTY_THEN_COMMITS,
                                FAKE_QUEBRA="x")
        check("a3 fechou done sem commit e depois rodou de novo",
              ev(led, "done_sem_commit", id="a3")
              and len(ev(led, "item_start", id="a3")) == 2, str(led))
        log = branch_log(root, led)
        check("o commit de a3 refeito continua na branch do run", "a3" in log,
              str(log))


# a3 reopens a2 while a2 waits for the batch's build; a2's 2nd try commits again.
WORKS_REOPENS = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == 'a3':\n"
    "    marca('a2', status='pending')\n"
    "if ident == 'a2' and os.path.exists('a2.txt'):\n"
    "    import subprocess as _sp\n"
    "    open('a2.txt', 'a').write(' de novo')\n"
    "    _sp.run(['git', 'add', '-A'], check=True)\n"
    "    _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "             'commit', '-qm', 'a2'], check=True)\n"
    "    marca(ident, status='done', evidence='ok')\n"
    "    sys.exit(0)\n", 1)


def test_reopened_item_closes_the_batch_it_waits_in_and_counts_once():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["a1", "a2", "a3", "a4"], WORKS_REOPENS)
        check("a2 rodou de novo enquanto esperava o build do lote",
              len(ev(led, "item_start", id="a2")) == 2, str(led))
        deferred = [(e["id"], e["lote"]) for e in ev(led, "verify_adiado")]
        check("a2 não é adiado duas vezes; a4 abre um lote novo",
              deferred == [("a2", 1), ("a3", 2), ("a4", 1)], str(deferred))
        builds = [(e["id"], e.get("par")) for e in ev(led, "verify")]
        check("a volta de a2 fecha o lote, e a2 aparece uma vez só",
              builds == [("a1", None), ("a2", "a3"), ("a3", "a2"), ("a4", None)],
              str(builds))


# Fake Maven build. Whole build: the 2nd call is red on the flaky XTest; after
# it, red on YTest while `quebra.txt` is in the tree. Narrow build: YTest the
# same way, and XTest flakes again on any call after the 3rd.
FAKE_TWO_REDS = (
    "#!/usr/bin/env python3\n"
    "import json, sys\n"
    "from pathlib import Path\n"
    "calls = Path({calls!r})\n"
    "n = len(calls.read_text().splitlines()) + 1 if calls.exists() else 1\n"
    "with calls.open('a') as f:\n"
    "    f.write(json.dumps({{'argv': sys.argv[1:],\n"
    "                        'files': sorted(p.name for p in Path('.').glob('a*.txt'))}}) + '\\n')\n"
    "only = [a[7:].split(',') for a in sys.argv if a.startswith('-Dtest=')]\n"
    "broken = Path('quebra.txt').exists()\n"
    "red = None\n"
    "if only:\n"
    "    if 'XTest' in only[0] and n > 3:\n"
    "        red = 'XTest'\n"
    "    elif 'YTest' in only[0] and broken:\n"
    "        red = 'YTest'\n"
    "elif n == 2:\n"
    "    red = 'XTest'\n"
    "elif broken:\n"
    "    red = 'YTest'\n"
    "if red:\n"
    "    print('[ERROR] Failures:\\n[ERROR]   %s.a:3 x\\n[ERROR] BUILD FAILURE' % red)\n"
    "    sys.exit(1)\n"
    "print('BUILD SUCCESS')\n")


def test_culprit_search_uses_the_tests_of_the_red_covering_build():
    """The batch's build fails XTest, XTest then passes, and the whole build
    fails YTest (a3's): the search must run YTest, not the flaky XTest."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(i) for i in ("a1", "a2", "a3")])
        calls = Path(tmp) / "build-calls"
        tool = root / "mvnw"
        tool.write_text(FAKE_TWO_REDS.format(calls=str(calls)))
        tool.chmod(0o755)
        _commits(root, "build tool")
        binv = fake_claude(tmp, WORKS_ODD)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", "./mvnw -B clean verify"],
                         extra_env={"FAKE_QUEBRA": "a3"})
        led = ledger_of(root)
        mid = [e.get("arquivos") for e in ev(led, "verify", id="a2", no_meio=True)
               if not e.get("cobre_o_resto")]
        check("a busca roda o teste do último vermelho",
              mid[:1] == [["YTest"]], f"{mid} {p.stdout[-800:]}")
        check("a2 é inocente: fica done e sem volta vermelha",
              status(root, "a2")["status"] == "done"
              and not ev(led, "volta_vermelha", id="a2"), str(led))
        check("a3 sai com volta vermelha",
              ev(led, "volta_vermelha", id="a3"), str(led))


# WORKS_ODD, but each item named in FAKE_MUDA ("a1=foo.py,a2=x/y.py") also
# commits that file; the one named in FAKE_SEM_COMMIT closes `done` with no
# commit at all, and the one in FAKE_TRAVADO commits and then ends `blocked`.
WORKS_CHANGES = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_SEM_COMMIT'):\n"
    "    marca(ident, status='done', evidence='ok')\n"
    "    sys.exit(0)\n"
    "for pair in filter(None, os.environ.get('FAKE_MUDA', '').split(',')):\n"
    "    who, path = pair.split('=')\n"
    "    if who == ident:\n"
    "        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)\n"
    "        open(path, 'w').write(ident)\n", 1) + (
    "if ident == os.environ.get('FAKE_TRAVADO'):\n"
    "    marca(ident, status='blocked', evidence='condicao de fora')\n")


# Hang guard only: no CS-4 assertion depends on how fast a run goes.
CS4_TIMEOUT = 300


def run_checked(tmp, ids, quick=None, tests=(), env=None, build_sec=None,
                args=(), body=None, suite_text=None, window=("--for", "2h")):
    """A run over a repo whose `.claude/quick-check` is `quick` (None = no
    file) and that has the test files `tests` ({name: content} or names).
    `build_sec`: the record says the clone's HEAD passed in that many seconds."""
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    calls = Path(tmp) / "suite-calls"
    (root / "tests").mkdir(exist_ok=True)
    suite = root / "tests" / "run-all.sh"
    suite.write_text(suite_text or FAKE_SUITE.format(calls=str(calls)))
    suite.chmod(0o755)
    files = tests if isinstance(tests, dict) else dict.fromkeys(tests, "")
    for name, content in files.items():
        (root / "tests" / name).write_text(content)
    if quick is not None:
        (root / ".claude").mkdir(exist_ok=True)
        (root / ".claude" / "quick-check").write_text(quick)
    _commits(root, "suite")
    if build_sec is not None:
        head = git(root, "rev-parse", "HEAD").strip()
        (root / ".git" / "cepa-green-builds.json").write_text(json.dumps(
            [{"commit": head, "command": SUITE, "seconds": build_sec}]))
    binv = fake_claude(tmp, body or WORKS_CHANGES)
    p, _ = run_until(root, binv, plan_of(root),
                     [*window, "--verify", SUITE, *args],
                     extra_env=env or {}, start_known_green=build_sec is None,
                     timeout=CS4_TIMEOUT)
    seen = ([json.loads(l) for l in calls.read_text().splitlines()]
            if calls.exists() else [])
    return root, p, seen, ledger_of(root)


def test_cs4_item_check_runs_before_the_next_item():
    with tempfile.TemporaryDirectory() as tmp:
        mark = Path(tmp) / "quick-calls"
        command = f"echo q >> {mark}"
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2"], quick=f"# comment\n\n{command}\n",
            tests=("test_foo.py", "test_other.py"),
            env={"FAKE_MUDA": "a1=foo.py"})
        checks = ev(led, "item_check", id="a1")
        check("a1 tem um evento item_check", len(checks) == 1,
              p.stdout[-800:] + str(led))
        got = checks[0] if checks else {}
        check("com o comando do quick-check (sem a linha de comentário)",
              got.get("comando") == command, str(got))
        check("e tests/test_foo.py, só ele, na lista de arquivos",
              got.get("arquivos") == ["tests/test_foo.py"], str(got))
        check("verde, sem motivo, com os segundos",
              got.get("verde") is True and got.get("motivo") is None
              and isinstance(got.get("segundos"), int), str(got))
        start = [n for n, e in enumerate(led)
                 if e.get("evento") == "item_start" and e.get("id") == "a2"]
        check("antes do item_start de a2",
              checks and start and led.index(checks[0]) < start[0], str(led))
        check("o quick-check rodou uma vez por item",
              mark.exists() and mark.read_text().split() == ["q", "q"],
              str(mark.exists()))
        check("os testes casados rodaram pelo runner",
              [c["argv"] for c in seen].count(["tests/test_foo.py"]) == 1,
              str(seen))


def test_cs5_red_item_check_returns_the_item_without_a_full_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(
            tmp, ["a1", "a2", "a3"], quick="test ! -f a2.txt\n")
        back = [(e["id"], e["volta"], e["status"])
                for e in ev(led, "volta_vermelha")]
        check("duas voltas vermelhas de a2, e na segunda ele fica `blocked`",
              back == [("a2", 1, "pending"), ("a2", 2, "blocked")]
              and status(root, "a2")["status"] == "blocked",
              str(back) + p.stdout[-1500:])
        sides = [e["lateral"] for e in ev(led, "volta_vermelha")]
        check("os commits de cada volta estão numa branch lateral",
              len(set(sides)) == 2 and all(
                  git(root, "log", "-1", "--format=%s", s).strip() == "a2"
                  for s in sides), str(sides))
        full = [c["files"] for c in seen if not c["argv"]]
        check("o build completo não roda por causa de a2: só o de a1 e o de a3",
              full == [["a1.txt"], ["a1.txt", "a3.txt"]]
              and not ev(led, "verify", id="a2")
              and not ev(led, "verify_adiado", id="a2"), str(seen) + str(led))
        first = ev(led, "item_check", id="a1")[0]["commit"]
        third = ev(led, "item_check", id="a3")[0]["commit"]
        check("o terceiro item começa do commit do primeiro",
              git(root, "rev-parse", third + "~1").strip() == first,
              f"{first} {third}")
        check("a3 é entregue", status(root, "a3")["status"] == "done", str(led))


# A fake installer: notes each call and copies `common/hooks` into the cache.
CS6_INSTALL = """#!/bin/sh
echo "$@" >> "$FAKE_INSTALL_LOG"
git rev-parse HEAD >> "$FAKE_INSTALL_LOG.head"
[ "$1" = "--clean" ] || exit 1
[ -n "$FAKE_INSTALL_FALHA" ] && { rm -rf "$CEPA_PLUGIN_CACHE_DIR"; exit 1; }
mkdir -p "$CEPA_PLUGIN_CACHE_DIR/common/1.0.0"
cp -R common/hooks "$CEPA_PLUGIN_CACHE_DIR/common/1.0.0/"
"""

# WORKS_CHANGES, but FAKE_FICA runs FAKE_FICA_CMD once, commits what it did and
# stays `pending`.
WORKS_CS6 = WORKS_CHANGES.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_FICA'):\n"
    "    import subprocess as _sp\n"
    "    once = os.environ['FAKE_CHAMADAS'] + '.fica'\n"
    "    if not os.path.exists(once):\n"
    "        open(once, 'w').write('x')\n"
    "        _sp.run(os.environ['FAKE_FICA_CMD'], shell=True, check=True)\n"
    "        _sp.run(['git', 'add', '-A'], check=True)\n"
    "        _sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "                 'commit', '-qm', ident], check=True)\n"
    "    sys.exit(0)\n", 1)


# A `git` that fails the calls carrying FAKE_GIT_FAILS while the file named in
# FAKE_GIT_FLAG exists, and is the real git otherwise.
FAILING_GIT = """#!/bin/sh
if [ -f "$FAKE_GIT_FLAG" ]; then
  case "$*" in *"$FAKE_GIT_FAILS"*) echo "git de mentira" >&2; exit 1;; esac
fi
exec "$REAL_GIT" "$@"
"""


def run_cepa(tmp, ids, changes, env=None, args=(), quick=None, listed=True):
    """A run over a fake cepa repo: the marketplace named `cepa`, a fake
    `bin/install.sh`, the `common` plugin with a hook and a seeded cache."""
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    (root / "tests").mkdir(exist_ok=True)
    suite = root / "tests" / "run-all.sh"
    suite.write_text(FAKE_SUITE.format(calls=str(Path(tmp) / "suite-calls")))
    suite.chmod(0o755)
    for name, text in (
            (".claude-plugin/marketplace.json", json.dumps(
                {"name": "cepa", **({"plugins": [
                    {"name": "common", "source": "./common"}]}
                    if listed else {})})),
            ("common/skills/old.md", "velho\n"),
            ("bin/install.sh", CS6_INSTALL),
            ("common/.claude-plugin/plugin.json", "{}"),
            ("common/hooks/x.py", "v1\n")):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    if quick:
        (root / ".claude").mkdir(exist_ok=True)
        (root / ".claude" / "quick-check").write_text(quick)
    _commits(root, "cepa")
    cache = Path(tmp) / "cache"
    (cache / "common" / "1.0.0" / "hooks").mkdir(parents=True)
    (cache / "common" / "1.0.0" / "hooks" / "x.py").write_text("v1\n")
    calls = Path(tmp) / "install.log"
    binv = fake_claude(tmp, WORKS_CS6)
    if env and "FAKE_GIT_FAILS" in env:
        (Path(binv) / "git").write_text(FAILING_GIT)
        (Path(binv) / "git").chmod(0o755)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE, *args],
                     extra_env={"CEPA_PLUGIN_CACHE_DIR": str(cache),
                                "FAKE_INSTALL_LOG": str(calls),
                                "FAKE_MUDA": changes, **(env or {})},
                     timeout=CS4_TIMEOUT)
    installs = calls.read_text().splitlines() if calls.exists() else []
    return root, p, installs, ledger_of(root)


def positions(led, kind, **match):
    return [n for n, e in enumerate(led) if e.get("evento") == kind
            and all(e.get(k) == v for k, v in match.items())]


def check_one_reinstall_after_batch_build(p, installs, led, tip, files):
    got = ev(led, "hooks_reinstalados")
    check("um só hooks_reinstalados, ok, com os arquivos do lote",
          [(e["id"], e["arquivos"], e["ok"]) for e in got]
          == [(tip, files, True)], str(got) + p.stdout[-800:])
    check("o install.sh foi chamado uma vez", installs == ["--clean"],
          str(installs))
    built = positions(led, "verify", id=tip, verde=True)
    done = positions(led, "hooks_reinstalados")
    check("nada é reinstalado antes do verify verde do lote",
          built and done and built[0] < done[0], str(led))
    check("o hook que espera o lote não é avisado como só após o land",
          not ev(led, "hook_so_apos_reinstalar"),
          str(ev(led, "hook_so_apos_reinstalar")))


def test_cs6_hook_item_joins_the_batch_and_reinstalls_after_its_green_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(tmp, FIVE, "a2=common/hooks/x.py")
        check("a2 é adiado", ev(led, "verify_adiado", id="a2"), str(led))
        # a5 closes the batch and touched no hook.
        check_one_reinstall_after_batch_build(
            p, installs, led, "a5", ["common/hooks/x.py"])


def test_cs6_one_reinstall_covers_the_deferred_and_the_closing_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, FIVE, "a3=common/hooks/x.py,a5=common/bin/tool")
        check_one_reinstall_after_batch_build(
            p, installs, led, "a5", ["common/bin/tool", "common/hooks/x.py"])


def test_cs6_hook_two_items_changed_is_listed_once():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, FIVE, "a3=common/hooks/x.py,a5=common/hooks/x.py")
        check_one_reinstall_after_batch_build(
            p, installs, led, "a5", ["common/hooks/x.py"])


def test_cs6_hook_with_an_accent_in_its_name_joins_the_batch():
    # git quotes such a name unless asked not to (`-z`).
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(tmp, FIVE, "a2=common/hooks/ação.py")
        check("a2 é adiado", ev(led, "verify_adiado", id="a2"), str(led))
        check_one_reinstall_after_batch_build(
            p, installs, led, "a5", ["common/hooks/ação.py"])


def test_cs6_batch_still_open_at_the_end_reinstalls_once():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(tmp, ["a1", "a2", "a3"],
                                          "a2=common/hooks/x.py")
        check("a2 e a3 adiados", [e["id"] for e in ev(led, "verify_adiado")]
              == ["a2", "a3"], str(led))
        check_one_reinstall_after_batch_build(
            p, installs, led, "a3", ["common/hooks/x.py"])


def test_cs6_red_batch_reinstalls_nothing_from_the_item_taken_off():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2"], "a2=common/hooks/x.py",
            env={"FAKE_QUEBRA": "a2"})
        check("a2 leva volta vermelha", ev(led, "volta_vermelha", id="a2"),
              str(led))
        check("nada é reinstalado", not installs
              and not ev(led, "hooks_reinstalados"), str(installs))


def run_with_unbuilt_commit(tmp, command, env=None):
    """a2 changes a hook and waits in the batch; a3 runs `command`, commits and
    stays `pending`: the breaker ends the run with that commit on top of the
    batch, built by nobody."""
    return run_cepa(
        tmp, ["a1", "a2", "a3"], "a2=common/hooks/x.py",
        env={"FAKE_FICA": "a3", "FAKE_FICA_CMD": command, **(env or {})},
        args=("--attempts-per-item", "3", "--max-failures", "1"))


def check_postponed(p, installs, led, because, tip="a2"):
    got = ev(led, "reinstalacao_adiada")
    check("reinstalacao_adiada e o install.sh não roda",
          [(e["id"], e["arquivos"]) for e in got]
          == [(tip, ["common/hooks/x.py"])] and not installs
          and not ev(led, "hooks_reinstalados"),
          str(got) + str(installs) + p.stdout[-800:])
    check(f"o motivo diz: {because}",
          got and got[0]["motivo"].endswith(because), str(got))
    check("e o aviso de sempre sai",
          "common/hooks/x.py" in [
              f for e in ev(led, "hook_so_apos_reinstalar")
              for f in e["arquivos"]], str(led))


def test_cs6_commit_with_no_build_that_install_would_ship_postpones_it():
    for command, path in (
            ("mkdir -p common/bin && echo t > common/bin/tool",
             "common/bin/tool"),
            ("echo s > common/skills/new.md", "common/skills/new.md"),
            # A name git would quote and escape.
            ("echo s > common/skills/ação.md", "common/skills/ação.md"),
            ("echo '# x' >> bin/install.sh", "bin/install.sh"),
            ("echo >> .claude-plugin/marketplace.json",
             ".claude-plugin/marketplace.json"),
            # Moved out of the plugin: the installed copy would lose the file.
            ("mkdir -p docs && git mv common/skills/old.md docs/old.md",
             "common/skills/old.md")):
        with tempfile.TemporaryDirectory() as tmp:
            root, p, installs, led = run_with_unbuilt_commit(tmp, command)
            check_postponed(p, installs, led, f"with no full build: {path}")


def test_cs6_commit_with_no_build_that_install_does_not_copy_is_no_reason():
    # `common-notes/` only starts like the plugin folder `common/`.
    for command in ("mkdir -p docs && echo d > docs/d.md",
                    "mkdir -p common-notes && echo n > common-notes/x.md"):
        with tempfile.TemporaryDirectory() as tmp:
            root, p, installs, led = run_with_unbuilt_commit(tmp, command)
            check(f"`{command}`: reinstala uma vez, sem adiar",
                  installs == ["--clean"]
                  and not ev(led, "reinstalacao_adiada"),
                  str(installs) + str(ev(led, "reinstalacao_adiada")))


def test_cs6_unbuilt_file_is_the_reason_even_with_little_time_left():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_with_unbuilt_commit(
            tmp, "mkdir -p common/bin && echo t > common/bin/tool",
            env={"CEPA_REINSTALL_MIN_SEC": "100000"})
        check_postponed(p, installs, led,
                        "with no full build: common/bin/tool")


def test_cs6_dirty_run_tree_postpones_the_reinstall():
    with tempfile.TemporaryDirectory() as tmp:
        # The quick check of a3 leaves a file behind, after the stash of the
        # item's leftovers: it is in the run tree when the batch is checked.
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2", "a3"], "a2=common/hooks/x.py",
            quick="if [ -f a3.txt ]; then echo s > common/skills/new.md; fi\n")
        check_postponed(p, installs, led,
                        "the run tree has uncommitted files", tip="a3")


def test_cs6_a_tree_that_cannot_be_compared_postpones_the_reinstall():
    # No plugin list: what the install would copy is unknown.
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2", "a3"], "a2=common/hooks/x.py", listed=False)
        check("sem a lista de plugins: adiada, install.sh não roda",
              [e["motivo"] for e in ev(led, "reinstalacao_adiada")]
              == ["the plugin list could not be read ('plugins')"]
              and not installs,
              str(ev(led, "reinstalacao_adiada")) + str(installs))
    # git fails only from a3's quick check on, when the batch is checked.
    for call, because in (
            ("--no-renames",
             "git could not compare the run branch with the build "
             "(git de mentira)"),
            ("status --porcelain --untracked-files=all",
             "the run tree has uncommitted files")):
        with tempfile.TemporaryDirectory() as tmp:
            flag = Path(tmp) / "git-fails"
            root, p, installs, led = run_cepa(
                tmp, ["a1", "a2", "a3"], "a2=common/hooks/x.py",
                quick=f"if [ -f a3.txt ]; then touch {flag}; fi\n",
                env={"FAKE_GIT_FAILS": call, "FAKE_GIT_FLAG": str(flag),
                     "REAL_GIT": shutil.which("git")})
            check(f"git `{call}` falha: adiada, install.sh não roda",
                  [e["motivo"] for e in ev(led, "reinstalacao_adiada")]
                  == [because] and not installs,
                  str(ev(led, "reinstalacao_adiada")) + str(installs)
                  + p.stdout[-600:])


def test_cs6_hook_of_a_batch_nobody_builds_is_warned():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2", "a3"], "a2=common/hooks/x.py",
            env={"FAKE_TROCA": "a3"})
        check("a2 fica sem conferir e nada é reinstalado",
              ev(led, "verify_adiado_sem_conferir", id="a2") and not installs,
              str(led))
        check("o hook dele ganha o aviso",
              "common/hooks/x.py" in [
                  f for e in ev(led, "hook_so_apos_reinstalar")
                  for f in e["arquivos"]], str(led))


def test_cs6_rollback_that_fails_at_the_closing_check_is_the_end_reason():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2"], "a2=common/hooks/x.py",
            env={"FAKE_INSTALL_FALHA": "1"})
        check("--clean e depois --rollback",
              installs == ["--clean", "--rollback"], str(installs))
        check("o run termina por reinstalacao-falhou",
              [e["motivo"] for e in ev(led, "run_end")]
              == ["reinstalacao-falhou"], str(ev(led, "run_end")))


# Red on `tests/test_y.py` with `quebra.txt` in the tree. Notes what each call
# really ran: arguments, commit and whether the tree is a throwaway one.
# `{extra}` runs before the verdict (the tests of a build nobody judged).
SUITE_Y = (
    "#!/usr/bin/env python3\n"
    "import json, os, subprocess, sys, time\n"
    "from pathlib import Path\n"
    "sha = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True,\n"
    "                     text=True).stdout.strip()\n"
    "with open({calls!r}, 'a') as f:\n"
    "    f.write(json.dumps({{'argv': sys.argv[1:], 'sha': sha,\n"
    "                        'throwaway': 'cepa-pair-' in os.getcwd()}}) + '\\n')\n"
    "{extra}"
    "if Path('quebra.txt').exists():\n"
    "    print('com falha: 1')\n"
    "    print('  - tests/test_y.py')\n"
    "    sys.exit(1)\n")


def run_y(tmp, ids, extra="", args=("--for", "2h"), body=None, hook=None,
          prepare=None, **env):
    """`prepare(root)` sets the repo up right before the run.
    `hook`: the body of a `post-checkout` hook. It runs on `git worktree
    add`, so exiting non-zero there means the throwaway tree does not open."""
    root = build_repo(tmp, [item(i) for i in ids])
    calls = Path(tmp) / "suite-calls"
    (root / "tests").mkdir(exist_ok=True)
    f = root / "tests" / "run-all.sh"
    f.write_text(SUITE_Y.format(calls=str(calls), extra=extra))
    f.chmod(0o755)
    _commits(root, "suite")
    if hook:
        h = root / ".git" / "hooks" / "post-checkout"
        h.parent.mkdir(exist_ok=True)
        h.write_text("#!/bin/sh\n" + hook)
        h.chmod(0o755)
    if prepare:
        prepare(root)
    p, _ = run_until(root, fake_claude(tmp, body or WORKS_ODD), plan_of(root),
                     [*args, "--verify", SUITE], extra_env=env)
    seen = ([json.loads(l) for l in calls.read_text().splitlines()]
            if calls.exists() else [])
    return root, p, seen, ledger_of(root)


def final_commit(led, ident):
    return ev(led, "verify_adiado", id=ident)[0]["commit"]


def tip_of(root, led):
    return git(root, "rev-parse",
               ev(led, "run_start")[0]["branch"]).strip()


def test_cs7_red_batch_blames_the_first_item_red_on_its_own_commit():
    with tempfile.TemporaryDirectory() as tmp:
        # `--max-failures 1`: the run ends on the red return, before a4 and a5
        # run again, so the branch is seen where the search left it.
        root, p, seen, led = run_y(
            tmp, FIVE, args=("--for", "2h", "--max-failures", "1"),
            FAKE_QUEBRA="a4")
        search = ev(led, "verify", no_meio=True)
        shas = {i: final_commit(led, i) for i in ("a2", "a3")}
        shas["a4"] = search[-1]["commit"] if search else None
        check("a busca roda só tests/test_y.py nos commits finais de a2, a3 e a4",
              [(e["id"], e["verde"], e.get("arquivos"), e["commit"])
               for e in search] ==
              [(i, i != "a4", ["tests/test_y.py"], shas[i])
               for i in ("a2", "a3", "a4")], str(search))
        check("a suíte de mentira foi chamada assim, e em nenhum commit além",
              [(c["argv"], c["sha"]) for c in seen if c["throwaway"]][:3] ==
              [(["tests/test_y.py"], shas[i]) for i in ("a2", "a3", "a4")]
              and [c["argv"] for c in seen if c["throwaway"]][3:] == [[]],
              str(seen))
        check("a branch do run volta exatamente ao commit final de a3",
              tip_of(root, led) == shas["a3"],
              f"{tip_of(root, led)} {shas}")
        voltas = ev(led, "volta_vermelha")
        check("só a4 tem volta vermelha, uma",
              [e["id"] for e in voltas] == ["a4"], str(voltas))
        side = voltas[0]["lateral"] if voltas else "nada"
        check("os commits de a4 estão na branch lateral",
              "a4" in git(root, "log", "--format=%s", side).split(), side)
        got = status(root, "a5")
        check("a5 volta a pending e a nota cita a4",
              got["status"] == "pending" and "the cause is a4"
              in str(got.get("evidence")), str(got))


# Like the real runner: a path that matches no file is refused with exit 2 and
# nothing runs. `{red}` is a dict of test file -> the file whose presence in
# the tree makes it red.
SUITE_NEW = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    "from pathlib import Path\n"
    "missing = [t for t in sys.argv[1:] if not Path(t).exists()]\n"
    "if missing:\n"
    "    print('nenhum teste casa: ' + ' '.join(sys.argv[1:]))\n"
    "    sys.exit(2)\n"
    "red = [t for t, f in {red!r}.items() if Path(t).exists()\n"
    "       and Path(f).exists() and (not sys.argv[1:] or t in sys.argv[1:])]\n"
    "if red:\n"
    "    print('com falha: %d' % len(red))\n"
    "    for t in red:\n"
    "        print('  - ' + t)\n"
    "    sys.exit(1)\n")


def adds_test(body, ident, path, text=""):
    """The item `ident` also creates the test file `path`."""
    return body.replace(
        "subprocess.run(['git', 'add', '-A'], check=True)\n",
        f"if ident == {ident!r}:\n"
        f"    os.makedirs(os.path.dirname({path!r}), exist_ok=True)\n"
        f"    open({path!r}, 'w').write({text!r})\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def run_new(tmp, ids, body, red, args=(), quick=None, **env):
    root = build_repo(tmp, [item(i) for i in ids])
    if quick:
        (root / ".claude").mkdir(exist_ok=True)
        (root / ".claude" / "quick-check").write_text(quick)
    (root / "tests").mkdir(exist_ok=True)
    (root / "tests" / "test_y.py").write_text("")
    f = root / "tests" / "run-all.sh"
    f.write_text(SUITE_NEW.format(red=red))
    f.chmod(0o755)
    _commits(root, "suite")
    p, _ = run_until(root, fake_claude(tmp, body), plan_of(root),
                     ["--for", "2h", *args, "--verify", SUITE], extra_env=env)
    return root, p, ledger_of(root)


def absent(led):
    return [(e["id"], e["ausentes"]) for e in ev(led, "testes_ausentes")]


def searched(led):
    return [(e["id"], e["verde"], e.get("arquivos"))
            for e in ev(led, "verify", no_meio=True)]


NEW = "tests/test_new.py"


def test_cs7_a_test_that_does_not_exist_yet_blames_nobody_for_it():
    """a3 creates the test, a4 breaks it: at a2's commit there is no such test."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_new(
            tmp, FIVE, adds_test(WORKS_ODD, "a3", NEW),
            {NEW: "quebra.txt"}, args=("--max-failures", "1"),
            FAKE_QUEBRA="a4")
        check("em a2 nada roda e o registro diz o que faltava",
              searched(led) == [("a3", True, [NEW]), ("a4", False, [NEW])]
              and absent(led) == [("a2", [NEW])],
              f"{searched(led)} {absent(led)} {p.stdout[-1500:]}")
        check("a branch do run termina exatamente no commit de a3",
              tip_of(root, led) == final_commit(led, "a3"),
              f"{tip_of(root, led)} {p.stdout[-1500:]}")
        check("a tela diz qual teste ainda não existe em a2",
              f"not there yet on {final_commit(led, 'a2')[:10]}, the commit a2 "
              f"ended on: {NEW}" in p.stdout, p.stdout[-2500:])
        missing = ev(led, "testes_ausentes")
        check("o registro aponta o item que fecha o lote e o commit de a2",
              [(e.get("par"), e.get("commit")) for e in missing]
              == [("a5", final_commit(led, "a2"))], str(missing))
        check("a tela diz que em a3 rodam só os testes que falharam",
              f"running only the failed tests on {final_commit(led, 'a3')[:10]}"
              in p.stdout, p.stdout[-2500:])
        voltas = ev(led, "volta_vermelha")
        check("só a4 tem volta vermelha", [e["id"] for e in voltas] == ["a4"],
              str(voltas))
        check("a2 não sai e a5 volta a pending",
              status(root, "a2")["status"] == "done"
              and status(root, "a5")["status"] == "pending",
              f"{status(root, 'a2')} {status(root, 'a5')}")


def test_cs7_only_the_failed_tests_that_exist_run_on_a_commit():
    """a3 breaks test_y; a4 creates test_new, which a5 breaks."""
    with tempfile.TemporaryDirectory() as tmp:
        y = "tests/test_y.py"
        root, p, led = run_new(
            tmp, FIVE, adds_test(WORKS_ODD, "a4", NEW),
            {y: "quebra.txt", NEW: "a5.txt"}, args=("--max-failures", "1"),
            FAKE_QUEBRA="a3")
        check("em a2 e a3 só test_y.py roda, e a3 é o culpado",
              searched(led) == [("a2", True, [y]), ("a3", False, [y])]
              and absent(led) == [("a2", [NEW]), ("a3", [NEW])],
              f"{searched(led)} {absent(led)} {p.stdout[-1500:]}")
        check("só a3 tem volta vermelha",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a3"],
              str(ev(led, "volta_vermelha")))


def test_cs7_search_that_ran_nothing_leaves_the_commit_to_be_built():
    """The closing item creates the test it breaks: no earlier commit has it,
    so nothing ran there and what is left still gets its full build."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_new(
            tmp, FIVE, adds_test(WORKS_ODD, "a5", NEW, "# real-claude check\n"),
            {NEW: "a5.txt"}, args=("--max-failures", "1"))
        check("nenhuma rodada na busca",
              not searched(led)
              and [i for i, _ in absent(led)] == ["a2", "a3", "a4"],
              f"{searched(led)} {absent(led)} {p.stdout[-1500:]}")
        check("o culpado é o item que fecha o lote",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a5"],
              str(ev(led, "volta_vermelha")))
        check("a tela não diz que os anteriores, sem rodar nada, ficaram verdes",
              "no earlier item of the batch is red on its own commit: a5 broke "
              "the suite" in p.stdout, p.stdout[-2500:])
        check("o que sobrou ganha o build completo no commit de a4",
              left_builds(led) == [("a4", True)], str(left_builds(led)))


def test_cs7_check_at_the_end_of_the_queue_skips_the_absent_test_too():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_new(
            tmp, ["a1", "a2", "a3", "a4"], adds_test(WORKS_ODD, "a3", NEW),
            {NEW: "quebra.txt"}, args=("--max-failures", "1"),
            FAKE_QUEBRA="a4")
        check("o build do lote aberto veio vermelho",
              left_builds(led)[:1] == [("a4", False)], str(left_builds(led)))
        check("a2 não é culpado, a4 é",
              absent(led) == [("a2", [NEW])]
              and [e["id"] for e in ev(led, "volta_vermelha")] == ["a4"],
              f"{absent(led)} {ev(led, 'volta_vermelha')} {p.stdout[-1500:]}")


NEW_JAVA = "app/src/test/java/com/x/NewTest.java"

# Fake Gradle: red while `quebra.txt` and NewTest are in the tree; a filter for
# a class that is not there fails, as Gradle's does.
FAKE_GRADLEW = (
    "#!/usr/bin/env python3\n"
    "import sys\n"
    "from pathlib import Path\n"
    "new = Path({new!r}).exists()\n"
    "if '--tests' in sys.argv and not new:\n"
    "    print('> No tests found for given includes: [NewTest]')\n"
    "    sys.exit(1)\n"
    "if new and Path('quebra.txt').exists():\n"
    "    print('> Task :app:test FAILED\\n\\nNewTest > bad() FAILED\\n')\n"
    "    sys.exit(1)\n"
    "print('BUILD SUCCESSFUL')\n")


def test_cs7_absent_gradle_class_leaves_only_the_full_build_on_the_commit():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(i) for i in FIVE])
        tool = root / "gradlew"
        tool.write_text(FAKE_GRADLEW.format(new=NEW_JAVA))
        tool.chmod(0o755)
        _commits(root, "build tool")
        binv = fake_claude(tmp, adds_test(WORKS_ODD, "a3", NEW_JAVA))
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--max-failures", "1", "--verify",
                          "./gradlew build"], extra_env={"FAKE_QUEBRA": "a4"})
        led = ledger_of(root)
        mid = [(e["id"], e["verde"], e.get("arquivos"),
                bool(e.get("cobre_o_resto")))
               for e in ev(led, "verify", no_meio=True)]
        named = [":app:test NewTest"]
        check("em a2 só o build inteiro roda; a3 verde e a4 vermelho",
              mid == [("a2", True, None, True), ("a3", True, named, False),
                      ("a3", True, None, True), ("a4", False, named, False)]
              and absent(led) == [("a2", named)],
              f"{mid} {absent(led)} {p.stdout[-1500:]}")
        a2 = final_commit(led, "a2")[:10]
        check("em a2 a tela não diz que os testes que falharam passaram",
              f"running the full build on {a2}" in p.stdout
              and f"the rest on {a2}" not in p.stdout, p.stdout[-2500:])
        a3 = final_commit(led, "a3")[:10]
        check("em a3, depois dos testes que falharam, a tela diz que roda o resto",
              f"the rest on {a3}" in p.stdout, p.stdout[-2500:])
        check("só a4 tem volta vermelha",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a4"],
              str(ev(led, "volta_vermelha")))


def test_cs7_which_failed_tests_exist_on_a_commit():
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])

        def write(*paths):
            for path in paths:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(path)
            _commits(root, "tests")
            return git(root, "rev-parse", "HEAD").strip()

        old = write("tests/test_old.py", "app/src/test/java/com/a/FooTest.java",
                    "app/src/test/java/com/a/MovedTest.java",
                    "app/src/test/kotlin/flat/FlatTest.kt",
                    "app/src/test/java/com/a/ModTest.java",
                    "app/src/test/resources/ResTest.txt",
                    "app/src/test/java/com/a/XBarTest.java")
        (root / "app/src/test/java/com/a/MovedTest.java").unlink()
        tip = write("tests/test_ção.py", "app/src/test/java/com/b/FooTest.java",
                    "app/src/test/java/com/b/MovedTest.java",
                    "lib/src/test/java/com/a/ModTest.java",
                    "app/src/test/scala/com/a/ResTest.scala",
                    "app/src/test/kotlin/flat/NewFlatTest.kt",
                    "app/src/test/java/com/a/BarTest.java",
                    "app/src/test/groovy/com/a/SpecTest.groovy",
                    "modules/core/src/test/java/com/a/CoreTest.java")

        def split(kind, *entries):
            return mod.tests_on_commit(root, kind, list(entries), old, tip)

        got = split("suite", "tests/test_old.py", "tests/test_ção.py",
                    "tests/test_nowhere.py")
        check("suíte: só falta o que está no vermelho e não no commit",
              got == (["tests/test_old.py", "tests/test_nowhere.py"],
                      ["tests/test_ção.py"]), str(got))
        got = split("maven", "FooTest", "MovedTest", "ResTest", "Nowhere")
        check("maven: nome simples vale em qualquer pasta, só em fonte",
              got == (["FooTest", "MovedTest", "Nowhere"], ["ResTest"]),
              str(got))
        got = split("gradle", ":app:test com.b.FooTest$Inner",
                    ":app:test com.a.FooTest", ":app:test other.pkg.FlatTest",
                    ":lib:test ModTest", ":app:test ModTest",
                    ":app:test other.pkg.NewFlatTest")
        check("gradle: o pacote e o módulo separam classes de mesmo nome",
              got == ([":app:test com.a.FooTest",
                       ":app:test other.pkg.FlatTest", ":app:test ModTest"],
                      [":app:test com.b.FooTest$Inner", ":lib:test ModTest",
                       ":app:test other.pkg.NewFlatTest"]),
              str(got))
        got = split("maven", "BarTest")
        check("maven: XBarTest não vale como BarTest",
              got == ([], ["BarTest"]), str(got))
        got = split("gradle", ":app:test com.a.SpecTest")
        check("gradle: classe nova em .groovy falta no commit anterior",
              got == ([], [":app:test com.a.SpecTest"]), str(got))
        got = split("gradle", ":core:test com.a.CoreTest")
        check("gradle: módulo que não é pasta não esconde a classe nova",
              got == ([], [":core:test com.a.CoreTest"]), str(got))
        got = mod.tests_on_commit(root, "suite", ["tests/test_ção.py"],
                                  "0" * 40, tip)
        check("commit que o git não lê: tudo fica no comando",
              got == (["tests/test_ção.py"], []), str(got))


def test_cs7_red_that_names_no_test_searches_with_the_full_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(
            tmp, FIVE, WORKS_ODD, FAKE_QUEBRA="a3",
            suite="#!/bin/sh\n[ ! -e quebra.txt ]\n")
        check("a busca roda o build inteiro em a2 e a3",
              searched(led)[:2] == [("a2", True, None), ("a3", False, None)]
              and not absent(led), f"{searched(led)} {p.stdout[-1500:]}")
        a2 = final_commit(led, "a2")[:10]
        check("...e a tela diz isso",
              f"running the full build on {a2}" in p.stdout, p.stdout[-2500:])


# The CS-7 scenario, where the run stops on a4's red return, so a4 and a5 do not
# run again.
CS8_ARGS = ("--for", "2h", "--max-failures", "1")


def calls_of(seen):
    return [(c["argv"], c["sha"]) for c in seen if c["throwaway"]]


def check_delivered(root, led, p, done, not_done):
    """`done` (after a1) count as delivered in the queue, in `run_end` and in
    what `cepa run times` reads from the record; `not_done` do not."""
    got = {i: status(root, i)["status"] for i in done + not_done}
    check(f"terminam done: {done}; não: {not_done}",
          all(got[i] == "done" for i in done)
          and all(got[i] != "done" for i in not_done),
          f"{got} {p.stdout[-1500:]}")
    ends = ev(led, "run_end")
    n = 1 + len(done)
    check(f"o run_end conta {n} entregues",
          ends and ends[0]["entregues"] == n, str(ends))
    check(f"o `cepa run times` conta {n} entregues",
          delivered_items(led) == n, f"{delivered_items(led)}")


def test_cs8_what_is_left_green_gets_one_full_build_and_is_delivered():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, FIVE, args=CS8_ARGS, FAKE_QUEBRA="a4")
        a3 = final_commit(led, "a3")
        whole = [c for c in seen if not c["argv"]]
        check("3 builds completos: o de a1, o do lote e o do que sobrou",
              [c["throwaway"] for c in whole] == [False, False, True],
              str(seen))
        check("o que sobrou roda o build inteiro no commit de a3, por último",
              seen[-1] == {"argv": [], "sha": a3, "throwaway": True},
              str(seen))
        kinds = [("sobra" if e.get("evento") == "verify" and e.get("adiado")
                  else "busca" if e.get("evento") == "verify"
                  and e.get("no_meio") else e.get("evento")) for e in led]
        order = [k for k in kinds if k in ("busca", "sobra", "run_end")]
        check("no registro: a busca, o build do que sobrou e só então o fim",
              order == ["busca"] * 3 + ["sobra", "run_end"], str(order))
        check("a branch do run termina no commit de a3",
              tip_of(root, led) == a3, f"{tip_of(root, led)} {a3}")
        check_delivered(root, led, p, ["a2", "a3"], ["a4", "a5"])


# Red on `tests/test_z.py` with `z.txt` in the tree. a4 removes `z.txt`, so only
# the build of what is left after a4 can see it.
ALSO_Z = (
    "if Path('z.txt').exists() and sys.argv[1:] in ([], ['tests/test_z.py']):\n"
    "    print('com falha: 1')\n"
    "    print('  - tests/test_z.py')\n"
    "    sys.exit(1)\n")
Z = ["tests/test_z.py"]


def test_cs8_what_is_left_red_takes_off_the_first_item_left():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, FIVE, extra=ALSO_Z, args=CS8_ARGS,
                                   body=WORKS_Z, FAKE_QUEBRA="a4")
        a2, a3 = final_commit(led, "a2"), final_commit(led, "a3")
        check("a busca repete sobre os dois, só com o teste que falhou agora",
              calls_of(seen)[3:] == [([], a3), (Z, a3), (Z, a2)],
              str(calls_of(seen)))
        check("a2 leva a volta vermelha e a3 volta sem culpa",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a4", "a2"]
              and status(root, "a3")["status"] == "pending",
              f"{ev(led, 'volta_vermelha')} {status(root, 'a3')}")
        check("a branch do run volta ao commit de antes de a2",
              tip_of(root, led) == ev(led, "item_start", id="a2")[0]["head"],
              tip_of(root, led))
        check_delivered(root, led, p, [], ["a2", "a3", "a4", "a5"])


def test_cs8_what_is_left_red_takes_off_the_last_item_left():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(
            tmp, FIVE, extra=ALSO_Z, args=CS8_ARGS,
            body=WORKS_Z.replace("if ident == 'a2':", "if ident == 'a3':"),
            FAKE_QUEBRA="a4")
        a2, a3 = final_commit(led, "a2"), final_commit(led, "a3")
        check("a2, o que ainda sobra, ganha outro build completo no seu commit",
              calls_of(seen)[3:]
              == [([], a3), (Z, a3), (Z, a2), ([], a2)],
              str(calls_of(seen)))
        check("a3 leva a volta vermelha",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a4", "a3"],
              str(ev(led, "volta_vermelha")))
        check("a branch do run termina no commit de a2",
              tip_of(root, led) == a2, f"{tip_of(root, led)} {a2}")
        check_delivered(root, led, p, ["a2"], ["a3", "a4", "a5"])


def check_left_unjudged(root, led, p, seen):
    a3 = final_commit(led, "a3")
    check("nada depois da busca chega a julgar o que sobrou",
          calls_of(seen)[3:] in ([], [([], a3)]), str(calls_of(seen)))
    off = ev(led, "lote_sem_culpado")
    check("a2 e a3 saem da branch sem julgamento",
          [e["itens"] for e in off] == [["a2", "a3"]]
          and tip_of(root, led) == ev(led, "item_start", id="a2")[0]["head"],
          f"{off} {p.stdout[-1500:]}")
    check("só a4 tem volta vermelha",
          [e["id"] for e in ev(led, "volta_vermelha")] == ["a4"],
          str(ev(led, "volta_vermelha")))
    check_delivered(root, led, p, [], ["a2", "a3", "a4", "a5"])


def test_cs8_what_is_left_without_a_worktree_is_not_delivered():
    with tempfile.TemporaryDirectory() as tmp:
        # The 1st throwaway tree of a3's commit is the search, the 2nd the build
        # of what is left.
        count = Path(tmp) / "adds"
        hook = ('[ "$(git log -1 --format=%s)" = a3 ] || exit 0\n'
                f'echo x >> "{count}"\n'
                f'[ "$(wc -l < "{count}")" -ne 2 ]\n')
        root, p, seen, led = run_y(tmp, FIVE, args=CS8_ARGS, hook=hook,
                                   FAKE_QUEBRA="a4")
        check_left_unjudged(root, led, p, seen)


def test_cs8_what_is_left_cut_by_the_window_is_not_delivered():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(
            tmp, FIVE, FAKE_QUEBRA="a4",
            args=("--for", "0.5m", "--slack", "0.1m", "--min-reserve", "0.05m",
                  "--max-failures", "1"),
            extra="if (not sys.argv[1:] and Path('a3.txt').exists()\n"
                  "        and not Path('a4.txt').exists()):\n"
                  "    time.sleep(600)\n")
        check_left_unjudged(root, led, p, seen)


def cached_hooks(tmp):
    """{name: content} of the installed `common` hooks."""
    hooks = Path(tmp) / "cache" / "common" / "1.0.0" / "hooks"
    return {f.name: f.read_text() for f in hooks.iterdir()}


def test_cs9_hooks_of_the_items_taken_off_are_not_reinstalled():
    with tempfile.TemporaryDirectory() as tmp:
        # a4 is the culprit; a5, innocent, leaves the branch with it.
        root, p, installs, led = run_cepa(
            tmp, FIVE, "a4=common/hooks/x.py,a5=common/hooks/y.py",
            env={"FAKE_QUEBRA": "a4"}, args=CS8_ARGS)
        check_delivered(root, led, p, ["a2", "a3"], ["a4", "a5"])
        check("o install.sh não é chamado e o cache instalado não muda",
              not installs and not ev(led, "hooks_reinstalados")
              and cached_hooks(tmp) == {"x.py": "v1\n"},
              f"{installs} {cached_hooks(tmp)}")
        warned = (ev(led, "hook_so_apos_reinstalar")
                  + ev(led, "reinstalacao_adiada"))
        check("sem aviso de reinstalação para hook que saiu da branch",
              not warned and "common/hooks" not in p.stdout,
              str(warned) + p.stdout[-1500:])


def test_cs9_what_is_left_reinstalls_once_from_its_own_commit():
    with tempfile.TemporaryDirectory() as tmp:
        # a3 and a4 write the same hook, each with its own id in it.
        root, p, installs, led = run_cepa(
            tmp, FIVE, "a3=common/hooks/x.py,a4=common/hooks/x.py,"
            "a4=common/hooks/y.py,a5=common/bin/tool",
            env={"FAKE_QUEBRA": "a4"}, args=CS8_ARGS)
        check_one_reinstall_after_batch_build(
            p, installs, led, "a3", ["common/hooks/x.py"])
        search = positions(led, "verify", no_meio=True)
        left = positions(led, "verify", id="a3", adiado=True, verde=True)
        done = positions(led, "hooks_reinstalados")
        check("a ordem é: a busca, o build verde do que sobrou, a reinstalação",
              search and left and done
              and max(search) < left[0] < done[0],
              f"{search} {left} {done}")
        heads = Path(tmp) / "install.log.head"
        heads = heads.read_text().split() if heads.exists() else []
        check("o install.sh roda com a árvore no commit de a3",
              heads == [final_commit(led, "a3")], str(heads))
        check("o instalado é o conteúdo de a3, não o de a4",
              cached_hooks(tmp) == {"x.py": "a3"}, str(cached_hooks(tmp)))


def test_cs9_batch_open_at_the_end_reinstalls_only_what_stayed():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, installs, led = run_cepa(
            tmp, ["a1", "a2", "a3", "a4"],
            "a2=common/hooks/x.py,a3=common/hooks/x.py,a4=common/hooks/y.py",
            env={"FAKE_QUEBRA": "a3"})
        check("a3 leva a volta vermelha no fechamento, a2 fica",
              ev(led, "volta_vermelha", id="a3")
              and left_builds(led) == [("a4", False), ("a2", True)],
              str(led))
        check_one_reinstall_after_batch_build(
            p, installs, led, "a2", ["common/hooks/x.py"])
        check("o instalado é o conteúdo de a2",
              cached_hooks(tmp) == {"x.py": "a2"}, str(cached_hooks(tmp)))


def test_cs9_closing_item_red_reinstalls_what_is_left_before_it_returns():
    with tempfile.TemporaryDirectory() as tmp:
        # a5 closes the batch, is the culprit and changes hooks, as a3 did. It
        # starts again after its red return, goes red again and is blocked.
        root, p, installs, led = run_cepa(
            tmp, FIVE, "a3=common/hooks/x.py,a5=common/hooks/x.py,"
            "a5=common/hooks/y.py", env={"FAKE_QUEBRA": "a5"})
        back = [(e["id"], e["volta"], e["status"])
                for e in ev(led, "volta_vermelha")]
        check("só a5 volta vermelha: volta a `pending` e depois fica `blocked`",
              back == [("a5", 1, "pending"), ("a5", 2, "blocked")],
              str(back) + p.stdout[-1500:])
        check_one_reinstall_after_batch_build(
            p, installs, led, "a4", ["common/hooks/x.py"])
        returns = positions(led, "volta_vermelha", id="a5")
        done = positions(led, "hooks_reinstalados")
        again = [n for n in positions(led, "item_start", id="a5")
                 if returns and n > returns[0]]
        check("a reinstalação vem depois da volta de a5 e antes de ele recomeçar",
              returns and done and again
              and returns[0] < done[0] < again[0],
              f"{returns} {done} {again}")
        heads = Path(tmp) / "install.log.head"
        heads = heads.read_text().split() if heads.exists() else []
        check("o install.sh roda com a árvore no commit de a4",
              heads == [final_commit(led, "a4")], str(heads))
        check("o instalado é o conteúdo de a3, sem nada de a5",
              cached_hooks(tmp) == {"x.py": "a3"}, str(cached_hooks(tmp)))


def suite_calls(tmp):
    """The calls of the fake suite of a `run_with` run."""
    calls = Path(tmp) / "suite-calls"
    return ([json.loads(l) for l in calls.read_text().splitlines()]
            if calls.exists() else [])


def check_open_batch_built_before_run_end(root, p, seen, led):
    check("2 builds completos no total", len(seen) == 2, f"{len(seen)}: {seen}")
    check("o 2º build roda sobre os dois itens do lote",
          len(seen) == 2 and {"a2.txt", "a3.txt"} <= set(seen[1]["files"]),
          str(seen))
    ends = positions(led, "run_end")
    for i in ("a2", "a3"):
        built = positions(led, "verify", id=i, verde=True)
        check(f"{i} tem verify verde antes do único run_end",
              len(ends) == 1 and built and built[0] < ends[0], str(led))
    check("nenhum item fica sem conferir", not unchecked(led), str(led))
    check("o run_end conta os 3 entregues",
          ends and led[ends[0]]["entregues"] == 3, str(led))


def test_cs10_batch_open_at_the_end_of_the_queue_is_built_before_run_end():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run(tmp, ["a1", "a2", "a3"])
        check("a2 e a3 ficam no lote aberto",
              [e["id"] for e in ev(led, "verify_adiado")] == ["a2", "a3"],
              str(led))
        check_open_batch_built_before_run_end(root, p, seen, led)


# The item named in FAKE_PARADO ends without touching anything.
WORKS_IDLE = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_PARADO'):\n"
    "    sys.exit(0)\n", 1)


def test_cs10_batch_open_when_the_breaker_stops_the_run_is_built_before_run_end():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["a1", "a2", "a3", "a4"], WORKS_IDLE,
                                args=("--max-failures", "1"), FAKE_PARADO="a4")
        check("o run para no disjuntor, com a4 ainda na fila",
              [e["motivo"] for e in ev(led, "run_end")] == ["disjuntor"]
              and status(root, "a4")["status"] == "pending", str(led))
        check_open_batch_built_before_run_end(root, p, suite_calls(tmp), led)


def check_open_batch_stuck(root, p, seen, led, end_reason, motive):
    check(f"o run_end diz {end_reason}",
          [e["motivo"] for e in ev(led, "run_end")] == [end_reason], str(led))
    check("nenhum build depois da troca de branch: só o de a1",
          len(seen) == 1, str(seen))
    check(f"a2 e a3 gravados como sem conferir, motivo {motive}",
          [(e["id"], e["motivo"])
           for e in ev(led, "verify_adiado_sem_conferir")]
          == [("a2", motive), ("a3", motive)], str(led))
    ends = ev(led, "run_end")
    check("o run_end conta 2 travados",
          [e["travados"] for e in ends] == [2], str(ends))
    check("a linha Stuck do fim conta 2",
          "Stuck: 2 item(s)" in p.stdout.splitlines(), p.stdout[-1500:])
    check("o cabeçalho do resumo conta 2 travados",
          "· 2 stuck ·" in p.stdout, p.stdout[-2500:])
    # The summary cuts long lines: the whole note is in the run state.
    ended = (state_of(root) or {}).get("itens") or []
    note = ("delivered, but its deferred full build did not run: the run "
            f"stopped first ({motive}); run `{SUITE}` before landing")
    for i in ("a2", "a3"):
        check(f"{i} termina uma vez como travado, com a nota",
              [(e["desfecho"], e["texto"]) for e in ended if e["id"] == i]
              == [("travado", note)], str(ended))


def test_cs10_branch_switch_leaves_each_item_of_the_open_batch_stuck():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_odd(tmp, ["a1", "a2", "a3", "a4"],
                                     FAKE_TROCA="a4")
        check_open_batch_stuck(root, p, seen, led, "branch-mudou", "branch-mudou")


def test_cs10_stuck_note_names_the_branch_when_the_run_stops_for_another_reason():
    """The breaker stops the run before the loop looks at the branch again: the
    build is still skipped because of the switch, not because of the breaker."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_odd(tmp, ["a1", "a2", "a3", "a4"],
                                     ["--max-failures", "1"], FAKE_TROCA="a4")
        check_open_batch_stuck(root, p, seen, led, "disjuntor", "branch-mudou")


# The item named in FAKE_SEM_GIT removes the run worktree's `.git` file.
WORKS_NO_GIT = WORKS_ODD.replace(
    "ident = primeiro_pendente()\n",
    "ident = primeiro_pendente()\n"
    "if ident == os.environ.get('FAKE_SEM_GIT'):\n"
    "    os.remove('.git')\n"
    "    sys.exit(0)\n", 1)


def test_cs10_stuck_note_names_broken_git_when_the_run_stops_for_another_reason():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_with(tmp, ["a1", "a2", "a3", "a4"], WORKS_NO_GIT,
                                args=("--max-failures", "1"),
                                FAKE_SEM_GIT="a4")
        check_open_batch_stuck(root, p, suite_calls(tmp), led,
                               "disjuntor", "git-quebrado")


def main():
    print("cepa-run — build completo por lote\n")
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
