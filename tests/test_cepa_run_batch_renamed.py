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
    FAILURES, check, item, build_repo)
from test_cepa_until_run_branch import _commits, git, status  # noqa: E402
from test_cepa_run_pair_verify import WORKS_ODD, ev  # noqa: E402
from test_cepa_run_batch_verify import (  # noqa: E402
    FIVE, final_commit, run_new, searched, tip_of)
import test_cepa_run_java_builds as java  # noqa: E402

OLD, NEW = "tests/test_old.py", "tests/test_new.py"
# Marked so that the item check leaves it out: only the batch build and the
# search run it.
BODY = "# real-claude check\n" + "".join(f"step_{n}()\n" for n in range(20))


def renames_test(body, ident):
    """The item `ident` also renames OLD to NEW."""
    return body.replace(
        "subprocess.run(['git', 'add', '-A'], check=True)\n",
        f"if ident == {ident!r}:\n"
        f"    os.rename({OLD!r}, {NEW!r})\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def with_old_test(body):
    """The first item creates OLD, before anything breaks."""
    return body.replace(
        "subprocess.run(['git', 'add', '-A'], check=True)\n",
        "if ident == 'a1':\n"
        f"    open({OLD!r}, 'w').write({BODY!r})\n"
        "subprocess.run(['git', 'add', '-A'], check=True)\n", 1)


def test_search_runs_the_old_name_and_blames_the_item_that_broke_it():
    """a2 breaks what the test checks, a3 renames the test file."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_new(
            tmp, FIVE, renames_test(with_old_test(WORKS_ODD), "a3"),
            {OLD: "quebra.txt", NEW: "quebra.txt"},
            args=("--max-failures", "1"), FAKE_QUEBRA="a2")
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
        old = write({here + "OldTest.java": text_of("x")})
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
