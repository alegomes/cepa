#!/usr/bin/env python3
"""cepa-run — the search for a red batch's culprit follows a test file renamed
by a later item: with tests/run-all.sh it runs the old name on the earlier
commits, where the new one does not exist yet (CS-7 of
docs/spec/full-build-per-batch.md).

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_batch_renamed`.
"""

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import (  # noqa: E402
    _commits, git, plan_of, status)
from test_cepa_run_pair_verify import SUITE, WORKS_ODD, ev  # noqa: E402
from test_cepa_run_batch_verify import (  # noqa: E402
    FIVE, final_commit, run_new, searched, tip_of)
import test_cepa_run_java_builds as java  # noqa: E402

OLD, NEW = "tests/test_old.py", "tests/test_new.py"
MARK = "# real-claude check\n"
BODY = "".join(f"step_{n}()\n" for n in range(20))
# A quick check that outlasts the item check's ceiling: the check is cut before
# the matched tests run, so a3 is not returned for the test it renames and only
# the batch build and the search decide.
SLOW_QUICK = "sleep 5\n"


def renames_test(body, ident):
    """The item `ident` also renames OLD to NEW."""
    return body.replace(
        "subprocess.run(['git', 'add', '-A'], check=True)\n",
        f"if ident == {ident!r}:\n"
        f"    os.rename({OLD!r}, {NEW!r})\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def with_old_test(body, path=OLD):
    """The first item creates `path`, before anything breaks."""
    return body.replace(
        "subprocess.run(['git', 'add', '-A'], check=True)\n",
        "if ident == 'a1':\n"
        f"    open({path!r}, 'w').write({BODY!r})\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def test_search_runs_the_old_name_and_blames_the_item_that_broke_it():
    """a2 breaks what the test checks, a3 renames the test file."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_new(
            tmp, FIVE, renames_test(with_old_test(WORKS_ODD), "a3"),
            {OLD: "quebra.txt", NEW: "quebra.txt"},
            args=("--max-failures", "1"), FAKE_QUEBRA="a2",
            quick=SLOW_QUICK, CEPA_ITEM_CHECK_CEILING="1")
        check("em a2 roda o nome antigo, que vem no registro",
              searched(led) == [("a2", False, [OLD])]
              and not ev(led, "testes_ausentes"),
              f"{searched(led)} {ev(led, 'testes_ausentes')} "
              f"{p.stdout[-1500:]}")
        check("só a2 tem volta vermelha; a3 não",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a2"],
              str(ev(led, "volta_vermelha")))
        check("a3 volta a pending sem culpa",
              status(root, "a3")["status"] == "pending"
              and "the cause is a2" in str(status(root, "a3").get("evidence")),
              str(status(root, "a3")))
        check("a branch do run termina no commit de a1",
              tip_of(root, led) == ev(led, "item_start", id="a2")[0]["head"],
              f"{tip_of(root, led)} {p.stdout[-1500:]}")


HELPER = "tests/check_x.py"
# As the real runner: a path it would not pick is "nenhum teste casa", exit 2.
PICKY_SUITE = (
    "#!/usr/bin/env python3\n"
    "import re, sys\n"
    "from pathlib import Path\n"
    "def picks(t):\n"
    "    return (re.fullmatch(r'tests/test_[^/]*\\.py', t) and Path(t).exists()\n"
    "            and not re.search(r'(?m)^# real-claude check',\n"
    "                              Path(t).read_text()))\n"
    "if not all(map(picks, sys.argv[1:])):\n"
    "    print('nenhum teste casa: ' + ' '.join(sys.argv[1:]))\n"
    "    sys.exit(2)\n"
    f"if picks({NEW!r}) and Path('quebra.txt').exists():\n"
    f"    print('com falha: 1\\n  - ' + {NEW!r})\n"
    "    sys.exit(1)\n")


def test_helper_turned_into_a_failing_test_blames_no_earlier_item():
    """a3 turns a1's helper into a test, which a4 breaks."""
    with tempfile.TemporaryDirectory() as tmp:
        body = with_old_test(WORKS_ODD, HELPER).replace(
            "subprocess.run(['git', 'add', '-A'], check=True)\n",
            "if ident == 'a3':\n"
            f"    os.rename({HELPER!r}, {NEW!r})\n"
            "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)
        root = build_repo(tmp, [item(i) for i in FIVE])
        (root / "tests").mkdir(exist_ok=True)
        suite = root / "tests" / "run-all.sh"
        suite.write_text(PICKY_SUITE)
        suite.chmod(0o755)
        _commits(root, "suite")
        p, _ = run_until(root, fake_claude(tmp, body), plan_of(root),
                         ["--for", "2h", "--max-failures", "1", "--verify",
                          SUITE], extra_env={"FAKE_QUEBRA": "a4"})
        led = ledger_of(root)
        check("em a2, onde só há o helper, nada roda",
              searched(led) == [("a3", True, [NEW]), ("a4", False, [NEW])]
              and [(e["id"], e["ausentes"])
                   for e in ev(led, "testes_ausentes")] == [("a2", [NEW])],
              f"{searched(led)} {ev(led, 'testes_ausentes')} "
              f"{p.stdout[-1500:]}")
        check("a2 não leva volta vermelha; a4 leva",
              [e["id"] for e in ev(led, "volta_vermelha")] == ["a4"],
              str(ev(led, "volta_vermelha")))


def test_only_what_the_runner_picks_on_that_commit_is_present():
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root, write = repo_with(tmp)
        old = write({HELPER: text_of("helper"),
                     "tests/sub/test_deep.py": text_of("deep"),
                     "tests/test_marked.py": MARK + text_of("marked"),
                     # The mark on the second line, where the real ones have it.
                     "tests/test_unmarked.py": ("#!/usr/bin/env python3\n" + MARK
                                                + text_of("unmarked")),
                     "tests/test_dir/inner.py": text_of("inner"),
                     "tests/test_saved.py.bak": text_of("saved"),
                     "tests/test_plain.py": text_of("plain")})
        tip = write({HELPER: None,
                     "tests/test_x.py": text_of("helper"),
                     "tests/sub/test_deep.py": None,
                     "tests/test_deep.py": text_of("deep"),
                     "tests/test_dir/inner.py": None,
                     "tests/test_inner.py": text_of("inner"),
                     "tests/test_saved.py.bak": None,
                     "tests/test_saved.py": text_of("saved"),
                     "tests/test_marked.py": None,
                     "tests/test_marked2.py": text_of("marked"),
                     "tests/test_unmarked.py": text_of("unmarked"),
                     "tests/test_plain.py": None,
                     "tests/test_plain2.py": text_of("plain")})

        def split(*entries):
            return mod.tests_on_commit(root, "suite", list(entries), old, tip)

        got = split("tests/test_x.py")
        check("helper que virou teste: ausente",
              got == ([], ["tests/test_x.py"]), str(got))
        got = split("tests/test_deep.py")
        check("vindo de uma subpasta de tests/: ausente",
              got == ([], ["tests/test_deep.py"]), str(got))
        got = split("tests/test_inner.py")
        check("vindo de uma pasta de nome test_*: ausente",
              got == ([], ["tests/test_inner.py"]), str(got))
        got = split("tests/test_saved.py")
        check("vindo de um arquivo que não termina em .py: ausente",
              got == ([], ["tests/test_saved.py"]), str(got))
        got = split("tests/test_marked2.py")
        check("nome antigo marcado no commit anterior: ausente",
              got == ([], ["tests/test_marked2.py"]), str(got))
        got = split("tests/test_unmarked.py")
        check("sem renomear, marcado no commit anterior: ausente",
              got == ([], ["tests/test_unmarked.py"]), str(got))
        got = split("tests/test_plain2.py")
        check("teste renomeado de verdade: nome antigo",
              got == (["tests/test_plain.py"], []), str(got))
        got = split("tests/q_check.py")
        check("o que não está no commit vermelho continua presente",
              got == (["tests/q_check.py"], []), str(got))
        got = split("tests/test_marked.py")
        check("marcado antes e fora do commit vermelho: continua presente",
              got == (["tests/test_marked.py"], []), str(got))

        real = mod.git

        def no_show(args, cwd, *rest):
            if args[0] == "show" and args[1].startswith(f"{old}:"):
                return 1, MARK
            return real(args, cwd, *rest)

        mod.git = no_show
        try:
            got = split("tests/test_unmarked.py")
            check("o git não lê o arquivo: o teste continua no comando",
                  got == (["tests/test_unmarked.py"], []), str(got))
        finally:
            mod.git = real


def test_a_failed_test_marked_on_the_red_commit_stays_present():
    """It failed, so its runner ran it marked: the mark hides nothing there,
    whatever a later commit does to it."""
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root, write = repo_with(tmp)
        path = "tests/test_late.py"
        old = write({path: MARK + text_of("late")})
        red = write({"other.txt": "x"})
        write({path: text_of("late")})
        got = mod.tests_on_commit(root, "suite", [path], old, red)
        check("marcado no commit vermelho, onde falhou: presente",
              got == ([path], []), str(got))


def test_a_runner_with_other_test_names_keeps_its_tests():
    """Another repo's `tests/run-all.sh` may name its tests in its own way."""
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root, write = repo_with(tmp)
        old = write({"tests/kept_test.sh": text_of("kept"),
                     "tests/old_test.sh": text_of("moved")})
        tip = write({"tests/old_test.sh": None,
                     "tests/new_test.sh": text_of("moved"),
                     "tests/fresh_test.sh": text_of("fresh")})
        got = mod.tests_on_commit(
            root, "suite", ["tests/kept_test.sh", "tests/new_test.sh",
                            "tests/fresh_test.sh"], old, tip)
        check("outro nome de teste: o que existia roda, o novo é ausente",
              got == (["tests/kept_test.sh", "tests/old_test.sh"],
                      ["tests/fresh_test.sh"]), str(got))


def repo_with(tmp):
    """(root, write): `write(files)` writes, deletes (None) and commits."""
    root = build_repo(tmp, [item("a1")])

    def write(files):
        for path, text in files.items():
            where = root / path
            if text is None:
                where.unlink()
                continue
            where.parent.mkdir(parents=True, exist_ok=True)
            where.write_text(text)
        _commits(root, "tests")
        return git(root, "rev-parse", "HEAD").strip()

    return root, write


def text_of(name, lines=20):
    return "".join(f"{name}_{n}()\n" for n in range(lines))


def test_which_name_a_renamed_test_runs_under():
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root, write = repo_with(tmp)
        # The owner's git settings do not switch the search off.
        git(root, "config", "diff.renames", "false")
        old = write({"tests/test_moved.py": text_of("moved"),
                     "tests/test_edited.py": text_of("edited"),
                     "tests/test_ção velho.py": text_of("odd"),
                     "tests/test_kept.py": text_of("kept")})
        tip = write({"tests/test_moved.py": None,
                     "tests/test_moved2.py": text_of("moved"),
                     "tests/test_edited.py": None,
                     "tests/test_edited2.py": text_of("edited") + "more()\n",
                     "tests/test_ção velho.py": None,
                     "tests/test_ção novo.py": text_of("odd"),
                     "tests/test_copy.py": text_of("kept"),
                     "tests/test_fresh.py": text_of("fresh")})

        def split(*entries):
            return mod.tests_on_commit(root, "suite", list(entries), old, tip)

        got = split("tests/test_moved2.py")
        check("renomeado: roda o nome antigo",
              got == (["tests/test_moved.py"], []), str(got))
        got = split("tests/test_edited2.py")
        check("renomeado e um pouco editado: roda o nome antigo",
              got == (["tests/test_edited.py"], []), str(got))
        got = split("tests/test_ção novo.py")
        check("nome com acento e espaço",
              got == (["tests/test_ção velho.py"], []), str(got))
        got = split("tests/test_fresh.py", "tests/test_copy.py",
                    "tests/test_kept.py", "tests/test_moved2.py")
        check("novo e cópia continuam ausentes, o resto roda",
              got == (["tests/test_kept.py", "tests/test_moved.py"],
                      ["tests/test_fresh.py", "tests/test_copy.py"]), str(got))

        real, asked = mod.git, []

        def no_diff(args, cwd, *rest):
            asked.append(args[0])
            if args[0] == "diff":
                return 1, "R100\0tests/test_moved.py\0tests/test_moved2.py\0"
            return real(args, cwd, *rest)

        mod.git = no_diff
        try:
            got = split("tests/test_moved2.py")
            check("o git falha na comparação: continua ausente",
                  got == ([], ["tests/test_moved2.py"]), str(got))
            del asked[:]
            split("tests/test_kept.py")
            check("nada ausente: não compara", "diff" not in asked, str(asked))
        finally:
            mod.git = real


def test_gradle_and_maven_do_not_look_for_renames():
    mod = java.module()
    with tempfile.TemporaryDirectory() as tmp:
        root, write = repo_with(tmp)
        here = "app/src/test/java/com/a/"
        old = write({here + "OldTest.java": text_of("x"),
                     here + "KeptTest.java": text_of("kept")})
        got = mod.tests_on_commit(root, "maven", ["KeptTest"], old, old)
        check("maven: classe que já existia continua presente",
              got == (["KeptTest"], []), str(got))
        tip = write({here + "OldTest.java": None,
                     here + "NewTest.java": text_of("x")})
        real, asked = mod.git, []

        def spy(args, cwd, *rest):
            asked.append(args[0])
            return real(args, cwd, *rest)

        mod.git = spy
        try:
            for kind, entry in (("maven", "NewTest"),
                                ("gradle", ":app:test com.a.NewTest")):
                got = mod.tests_on_commit(root, kind, [entry], old, tip)
                check(f"{kind}: classe renomeada continua ausente, sem comparar",
                      got == ([], [entry]) and "diff" not in asked,
                      f"{got} {asked}")
        finally:
            mod.git = real


def main():
    print("cepa-run — teste renomeado na busca do culpado\n")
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
