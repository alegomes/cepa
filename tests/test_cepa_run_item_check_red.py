#!/usr/bin/env python3
"""cepa-run — a red item check gives the item back
(CS-5, spec docs/spec/full-build-per-batch.md).

The test the spec names for CS-5 stays in test_cepa_run_batch_verify.py, with
the helpers of a checked run.

No third-party deps beyond PyYAML — run with
`tests/run-all.sh --quick test_cepa_run_item_check_red`.
"""

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, ledger_of  # noqa: E402
from test_cepa_until_run_branch import git, status  # noqa: E402
from test_cepa_run_pair_verify import ev  # noqa: E402
from test_cepa_run_batch_verify import WORKS_CHANGES, run_checked  # noqa: E402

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
