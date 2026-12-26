#!/usr/bin/env python3
"""cepa-run — a build of a batch that judged nothing (cut by the window, or its
throwaway tree did not open) is not a red build: nobody is blamed (CS-7 of
docs/spec/full-build-per-batch.md).

The test the spec names for CS-7 stays in test_cepa_run_batch_verify.py, with
the fake suite and the helpers both files use.

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_batch_unjudged`.
"""

import json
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
    FIVE, SUITE_Y, branch_log, final_commit, left_builds, locked, run_y,
    tip_of, unchecked)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common" / "bin"))
from _run_times import delivered_items  # noqa: E402


def check_nobody_blamed(root, led, p, gone, kept_sha):
    """The items of `gone` left the run branch unjudged: back to `pending`, no
    red return, a note saying why and where the commits are."""
    check("nenhuma volta vermelha", not ev(led, "volta_vermelha"), str(led))
    for i in gone:
        got = status(root, i)
        note = str(got.get("evidence"))
        check(f"{i} volta a pending com a nota",
              got["status"] == "pending" and "culprit" in note
              and "`until/" in note and "no red return" in note,
              f"{got} {p.stdout[-1200:]}")
        check(f"{i}: a evidência do agente fica antes da nota do supervisor",
              note.startswith("ok [supervisor]"), note)
        check(f"{i}: o resumo diz que não foi julgado",
              f"- {i}: back to `pending`: not judged (" in p.stdout,
              p.stdout[-2500:])
    off = ev(led, "lote_sem_culpado")
    check("o registro diz quem saiu e para onde",
          [i for e in off for i in e["itens"]] == gone
          and off[0]["lateral"], str(off))
    if off:
        subjects = git(root, "log", "--format=%s", off[0]["lateral"]).split()
        check("os commits estão na branch lateral",
              set(gone) <= set(subjects), str(subjects))
    check("a branch do run volta ao último commit julgado",
          tip_of(root, led) == kept_sha, f"{tip_of(root, led)} {kept_sha}")


# The throwaway tree of a3's commit does not open.
NO_TREE_A3 = '[ "$(git log -1 --format=%s)" != a3 ]\n'


def test_search_without_a_worktree_blames_nobody_and_stops_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, FIVE + ["a6"], hook=NO_TREE_A3,
                                   FAKE_QUEBRA="a4")
        check_nobody_blamed(root, led, p, ["a3", "a4", "a5"],
                            final_commit(led, "a2"))
        check("a2, antes deles, passa pelo build completo e fica done",
              left_builds(led) == [("a2", True)]
              and status(root, "a2")["status"] == "done", str(led))
        ends = ev(led, "run_end")
        check("o run para depois", ends and ends[0]["motivo"] == "git-quebrado"
              and "could not open a worktree" in ends[0]["detalhe"]
              and not ev(led, "item_start", id="a6"), str(ends))
        check("só a1 e a2 contam como entregues",
              ends and ends[0]["entregues"] == 2
              and delivered_items(led) == 2,
              f"{ends} {delivered_items(led)}")


def test_deferred_tip_without_a_worktree_is_not_a_red_build():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, ["a1", "a2", "a3"], hook=NO_TREE_A3)
        check_nobody_blamed(root, led, p, ["a2", "a3"],
                            ev(led, "item_start", id="a2")[0]["head"])
        ends = ev(led, "run_end")
        check("só a1 conta como entregue",
              ends and ends[0]["entregues"] == 1
              and delivered_items(led) == 1,
              f"{ends} {delivered_items(led)}")


def test_undo_failure_of_an_unjudged_batch_stops_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        # The ref under the name of a3's side branch makes its undo fail.
        body = locked(WORKS_ODD).replace("-vermelho-", "-parado-")
        root, p, seen, led = run_y(tmp, FIVE, body=body, hook=NO_TREE_A3,
                                   FAKE_QUEBRA="a4", FAKE_TRAVA="a5",
                                   FAKE_PRESO="a3")
        log = branch_log(root, led)
        check("os commits ficam na branch do run",
              {"a3", "a4", "a5"} <= set(log), str(log))
        ends = ev(led, "run_end")
        check("o run para porque não deu para desfazer",
              ends and ends[0]["motivo"] == "verify-vermelho"
              and ends[0]["entregues"] == 1
              and "judged nothing from a3 on" in ends[0]["detalhe"]
              and "on top of unbuilt code" in ends[0]["detalhe"], str(ends))
        check("todos os que esperavam build ficam como sem conferir",
              unchecked(led) == ["a2", "a3", "a4", "a5"], str(led))


def a3_left_half_done(root):
    """What an earlier run left: its branch with half of a3, and the record
    that says so."""
    old = "until/2026-01-01-0000"
    base = git(root, "rev-parse", "HEAD").strip()
    git(root, "checkout", "-q", "-b", old)
    (root / "parcial.txt").write_text("metade de a3\n")
    _commits(root, "a3 pela metade")
    git(root, "checkout", "-q", "-")
    d = root / ".claude" / "programs" / "fila" / "until"
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-01-01-0000.jsonl").write_text("".join(
        json.dumps(e) + "\n" for e in [
            {"evento": "run_start", "branch": old, "base": base},
            {"evento": "item_end", "id": "a3", "status": "pending",
             "commits": 1},
            {"evento": "run_end", "motivo": "prazo"}]))


def test_unjudged_inherited_item_is_not_undone_over_finished_work():
    """a3 came from an earlier run, so undoing it resets to the clone before
    that run's branch came in: a1 and a2, already finished, would go too."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, FIVE, hook=NO_TREE_A3,
                                   prepare=a3_left_half_done, FAKE_QUEBRA="a4")
        run = next((e for e in ev(led, "run_start") if e.get("herdou")), {})
        check("o run herdou o a3 pela metade",
              [h["itens"] for h in run.get("herdou") or []] == [["a3"]],
              f"{run} {p.stdout[-1200:]}")
        log = git(root, "log", "--format=%s", run.get("branch", "HEAD")).split(
            "\n")
        check("o trabalho pronto de a1 e a2 fica na branch do run",
              {"a1", "a2", "a3", "a4", "a5"} <= set(log), str(log))
        off = ev(led, "lote_sem_culpado")
        check("o registro diz que o undo foi recusado para não apagar a1 e a2",
              [(e["itens"], e["lateral"]) for e in off]
              == [(["a3", "a4", "a5"], None)]
              and "would erase the work of a1, a2" in str(off[0]["erro"]),
              str(off))
        ends = [e for e in ev(led, "run_end") if e.get("detalhe")]
        check("o run para porque não deu para desfazer",
              ends and ends[-1]["motivo"] == "verify-vermelho"
              and "judged nothing from a3 on" in ends[-1]["detalhe"],
              str(ev(led, "run_end")))
        check("todos os que esperavam build ficam como sem conferir",
              unchecked(led) == ["a2", "a3", "a4", "a5"], str(led))


# The throwaway tree of a2's commit does not open.
NO_TREE_A2 = '[ "$(git log -1 --format=%s)" != a2 ]\n'


def test_search_of_the_deferred_check_without_a_worktree_blames_nobody():
    """The batch is still open at the end of the queue: its build is red and
    the search cannot open a2's commit."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(tmp, ["a1", "a2", "a3", "a4"],
                                   hook=NO_TREE_A2, FAKE_QUEBRA="a3")
        check("o build do lote veio vermelho",
              left_builds(led) == [("a4", False)], str(left_builds(led)))
        check_nobody_blamed(root, led, p, ["a2", "a3", "a4"],
                            ev(led, "item_start", id="a2")[0]["head"])


def test_deferred_check_records_an_unjudged_batch_it_cannot_undo():
    for hook, breaks in ((NO_TREE_A3, ""), (NO_TREE_A2, "a3")):
        with tempfile.TemporaryDirectory() as tmp:
            body = locked(WORKS_ODD).replace("-vermelho-", "-parado-")
            root, p, seen, led = run_y(
                tmp, ["a1", "a2", "a3"], body=body, hook=hook,
                FAKE_QUEBRA=breaks, FAKE_TRAVA="a3", FAKE_PRESO="a2")
            check(f"quebra={breaks!r}: o undo que falhou fica no registro",
                  ev(led, "verify_adiado_sem_desfazer")
                  and unchecked(led) == ["a2", "a3"], str(led))


def test_all_queues_unjudged_batch_goes_back_in_each_items_queue():
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {"a": [item("a1"), item("a2")],
                                     "b": [item("b1")]})
        (root / "tests").mkdir(exist_ok=True)
        f = root / "tests" / "run-all.sh"
        f.write_text(SUITE_Y.format(calls=str(Path(tmp) / "suite-calls"),
                                    extra=""))
        f.chmod(0o755)
        _commits(root, "suite")
        h = root / ".git" / "hooks" / "post-checkout"
        h.parent.mkdir(exist_ok=True)
        h.write_text("#!/bin/sh\n[ ! -e abb1.txt ]\n")
        h.chmod(0o755)
        body = al.DONE_IN_ITS_QUEUE.replace(
            "open(queue + '-' + ident + '.txt', 'w').write('feito')\n",
            "open('a' + queue + ident + '.txt', 'w').write('feito')\n", 1)
        p, _ = al._run(tmp, root, ["--all", "--for", "1h", "--verify", SUITE,
                                   "--no-analysis"], claude_body=body)
        led = [json.loads(l) for l in next(
            (root / ".claude" / "queues" / "_all" / "until").glob("*.jsonl"))
            .read_text().splitlines()]
        off = ev(led, "lote_sem_culpado")
        check("a branch lateral leva a fila do primeiro item no nome",
              off and off[0]["itens"] == ["a2", "b1"]
              and str(off[0]["lateral"]).endswith("-parado-a-a2"),
              f"{off} {p.stdout[-1200:]}")
        check("cada item volta a pending na própria fila",
              al._statuses(paths["a"]).get("a2") == "pending"
              and al._statuses(paths["b"]).get("b1") == "pending",
              f"{al._statuses(paths['a'])} {al._statuses(paths['b'])}")


# A run whose window ends inside a build that hangs: the cut comes at deadline
# plus slack, and builds started after it still get one second.
CUT = ("--for", "0.5m", "--slack", "0.1m", "--min-reserve", "0.05m")


def test_closing_build_cut_by_the_window_blames_nobody():
    """The searches would be green on a2..a4 and leave a5, whose build never
    finished, as the culprit."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(
            tmp, FIVE, args=CUT + ("--max-failures", "1"),
            extra="if Path('a5.txt').exists():\n    time.sleep(600)\n")
        check_nobody_blamed(root, led, p, ["a2", "a3", "a4", "a5"],
                            ev(led, "item_start", id="a2")[0]["head"])
        ends = ev(led, "run_end")
        red = [e for e in ev(led, "verify", verde=False) if e["id"] == "a5"]
        check("a5 tem um só `verify` vermelho", len(red) == 1, str(red))
        check("o run acaba pelo prazo", ends and ends[0]["motivo"] == "prazo"
              and ends[0]["entregues"] == 1, str(ends))


def test_search_cut_by_the_window_does_not_blame_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, seen, led = run_y(
            tmp, FIVE, args=CUT, FAKE_QUEBRA="a4",
            extra="if (sys.argv[1:] and Path('a3.txt').exists()\n"
                  "        and not Path('a4.txt').exists()):\n"
                  "    time.sleep(600)\n")
        check("a busca de a3 foi cortada",
              [(e["id"], e["verde"]) for e in ev(led, "verify", no_meio=True)]
              == [("a2", True), ("a3", False)], str(led))
        check_nobody_blamed(root, led, p, ["a3", "a4", "a5"],
                            final_commit(led, "a2"))
        check("a2 passa pelo build completo e fica done",
              left_builds(led) == [("a2", True)]
              and status(root, "a2")["status"] == "done", str(led))


# Fake Maven build. Whole build: green the 1st time, red on the flaky XTest the
# 2nd; green afterwards. `{extra}` runs on every call.
MAVEN_FLAKY = (
    "#!/usr/bin/env python3\n"
    "import sys, time\n"
    "from pathlib import Path\n"
    "calls = Path({calls!r})\n"
    "whole = not any(a.startswith('-Dtest=') for a in sys.argv)\n"
    "with calls.open('a') as f:\n"
    "    f.write('whole\\n' if whole else 'some\\n')\n"
    "n = calls.read_text().split().count('whole')\n"
    "{extra}"
    "if whole and n == 2:\n"
    "    print('[ERROR] Failures:\\n[ERROR]   XTest.a:3 x\\n"
    "[ERROR] BUILD FAILURE')\n"
    "    sys.exit(1)\n"
    "print('BUILD SUCCESS')\n")


def run_mvn(tmp, extra="", args=("--for", "2h"), hook=None, ids=None):
    root = build_repo(tmp, [item(i) for i in ids or FIVE])
    tool = root / "mvnw"
    tool.write_text(MAVEN_FLAKY.format(calls=str(Path(tmp) / "build-calls"),
                                       extra=extra))
    tool.chmod(0o755)
    _commits(root, "build tool")
    if hook:
        h = root / ".git" / "hooks" / "post-checkout"
        h.parent.mkdir(exist_ok=True)
        h.write_text("#!/bin/sh\n" + hook)
        h.chmod(0o755)
    p, _ = run_until(root, fake_claude(tmp, WORKS_ODD), plan_of(root),
                     [*args, "--verify", "./mvnw -B clean verify"])
    return root, p, ledger_of(root)


def test_closing_covering_build_cut_by_the_window_blames_nobody():
    """Green on the failed test, then the build that covers the rest is cut."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, led = run_mvn(
            tmp, args=CUT,
            extra="if whole and n == 3:\n    time.sleep(600)\n")
        check_nobody_blamed(root, led, p, ["a2", "a3", "a4", "a5"],
                            ev(led, "item_start", id="a2")[0]["head"])


def test_deferred_covering_build_without_a_worktree_is_not_a_red_build():
    with tempfile.TemporaryDirectory() as tmp:
        # The 3rd throwaway tree of a3's commit (the covering build) fails.
        count = Path(tmp) / "adds"
        hook = ('[ "$(git log -1 --format=%s)" = a3 ] || exit 0\n'
                f'echo x >> "{count}"\n'
                f'[ "$(wc -l < "{count}")" -ne 3 ]\n')
        root, p, led = run_mvn(tmp, hook=hook, ids=["a1", "a2", "a3"])
        check_nobody_blamed(root, led, p, ["a2", "a3"],
                            ev(led, "item_start", id="a2")[0]["head"])


def main():
    print("cepa-run — build de lote que não julgou\n")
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
