#!/usr/bin/env python3
"""cepa-run — the full build runs once per batch of `done` items
(spec docs/spec/full-build-per-batch.md).

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_batch_verify`.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import (  # noqa: E402
    _commits, git, plan_of, status)
from test_cepa_run_pair_verify import (  # noqa: E402
    SUITE, WORKS_ODD, ev, run, run_odd)
import test_cepa_run_java_builds as java  # noqa: E402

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
        check("o resumo cita os dois",
              p.stdout.count("deferred full build did not run") >= 2,
              p.stdout[-1500:])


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


def run_with(tmp, ids, body, suite=None, **env):
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    (root / "tests").mkdir(exist_ok=True)
    f = root / "tests" / "run-all.sh"
    f.write_text(suite or FAKE_SUITE.format(calls=str(Path(tmp) / "suite-calls")))
    f.chmod(0o755)
    _commits(root, "suite")
    binv = fake_claude(tmp, body)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE], extra_env=env)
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
                args=()):
    """A run over a repo whose `.claude/quick-check` is `quick` (None = no
    file) and that has the test files `tests` ({name: content} or names).
    `build_sec`: the record says the clone's HEAD passed in that many seconds."""
    from test_cepa_run_pair_verify import FAKE_SUITE
    root = build_repo(tmp, [item(i) for i in ids])
    calls = Path(tmp) / "suite-calls"
    (root / "tests").mkdir(exist_ok=True)
    suite = root / "tests" / "run-all.sh"
    suite.write_text(FAKE_SUITE.format(calls=str(calls)))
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
    binv = fake_claude(tmp, WORKS_CHANGES)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", SUITE, *args],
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
            tests={"test_foo.py": "", "test_foo_model.py": "# real-claude check\n",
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
    import os
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_checked(tmp, ["a1"], quick="true\n")
        record = next((root / ".claude/programs/fila/until").glob("*.jsonl"))
        digest = subprocess.run(
            [sys.executable, str(Path(__file__).resolve().parent.parent
                                 / "common/bin/_run_digest.py"), str(record)],
            capture_output=True, text=True, env=dict(os.environ))
        check("o resumo lê o registro", "item_check" in digest.stdout,
              digest.stdout[-800:] + digest.stderr[-800:])
        check("a saída da checagem não conta como rodada de item",
              "rodadas no `.log`" not in digest.stdout, digest.stdout[:1500])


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
