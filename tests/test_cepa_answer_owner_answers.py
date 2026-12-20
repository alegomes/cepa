#!/usr/bin/env python3
"""The owner's answer, its date and the question it answered live in `owner_answers`.

Origin (feedback fb-20261209-3, point G): `answer` wrote "Resposta do dono em
AAAA-MM-DD: ..." as a prefix of `evidence` and then erased `owner_question` and
`owner_summary`, so the question the owner answered vanished from the item. The
field `owner_answers` is additive: the evidence prefix stays (`last_owner_no` and
`cepa-run` read it).

What this file pins, against the real CLI on a pty:
  - after `answer`, `owner_answers` has the date, the original question, the answer,
    what yes and no would have done, and the outcome; `owner_question` is gone;
  - a second answer appends a second entry (oldest first);
  - `--keep` records an entry with `kept: true` and leaves the question open;
  - `show` prints the answers; the evidence prefix is unchanged.
"""
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN, on_tty, items_of  # noqa: E402

FAILURES = []
QUESTION = "Os testes que já falhavam foram corrigidos e posso reaplicar o trabalho?"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def stuck(ident):
    it = item(ident, status="blocked")
    it["evidence"] = "a verificação completa falha por testes alheios"
    it["owner_question"] = f"{QUESTION} Recomendo não: seguem falhando"
    it["owner_summary"] = {"impede": "a verificação já falha antes deste item",
                           "se_sim": "o trabalho pronto é reaplicado",
                           "se_nao": "o trabalho fica guardado à parte"}
    return it


def answer(root, ident, text, *extra):
    return on_tty([sys.executable, str(CEPA_PLAN), "answer", "fila", ident,
                   "--answer", text, "--repo", str(root)] + list(extra), str(root))


def test_answer_keeps_the_question_date_and_text():
    today = datetime.now().strftime("%Y-%m-%d")
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, out = answer(root, "a1", "sim: pode reaplicar")
        it = items_of(root)["a1"]
        check("exits 0", rc == 0, out)
        check("owner_question is gone and the evidence prefix is unchanged",
              "owner_question" not in it
              and it["evidence"].startswith(f"Resposta do dono em {today}: sim: pode reaplicar."),
              it)
        got = it.get("owner_answers") or []
        check("one entry", len(got) == 1, got)
        e = got[0] if got else {}
        check("date, original question and answer",
              e.get("date") == today and e.get("question", "").startswith(QUESTION)
              and e.get("answer") == "sim: pode reaplicar", e)
        check("what yes and no do, and the outcome",
              e.get("if_yes") == "o trabalho pronto é reaplicado"
              and e.get("if_no") == "o trabalho fica guardado à parte"
              and e.get("outcome") == "pending" and "kept" not in e, e)


def test_second_answer_appends_and_keep_is_marked():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, out = answer(root, "a1", "não: seguem falhando", "--keep")
        it = items_of(root)["a1"]
        e = (it.get("owner_answers") or [{}])[0]
        check("--keep records an entry with kept: true and the item stays blocked",
              rc == 0 and e.get("kept") is True and e.get("outcome") == "blocked"
              and it.get("owner_question"), (out, it))
        rc, out = answer(root, "a1", "sim: pode seguir")
        got = items_of(root)["a1"].get("owner_answers") or []
        check("the second answer is appended after the first",
              rc == 0 and [x.get("answer") for x in got]
              == ["não: seguem falhando", "sim: pode seguir"], got)
        check("the kept entry kept the question the owner saw",
              got and got[0].get("question", "").startswith(QUESTION), got)


def test_show_prints_the_answers():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        answer(root, "a1", "sim: pode reaplicar")
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "show", "fila", "a1",
                            "--repo", str(root)], capture_output=True, text=True)
        flat = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", p.stdout).split())
        check("show lists the answer, its date and the question",
              "respostas do dono" in flat and "sim: pode reaplicar" in flat
              and QUESTION in flat and datetime.now().strftime("%Y-%m-%d") in flat, p.stdout)


def test_show_prints_the_question_and_the_kept_marker():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, _ = answer(root, "a1", "não: seguem falhando", "--keep")
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "show", "fila", "a1",
                            "--repo", str(root)], capture_output=True, text=True)
        flat = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", p.stdout).split())
        check("show: `pergunta: <the question>` for the entry",
              rc == 0 and f"pergunta: {QUESTION}" in flat, flat)
        check("show: a --keep answer is marked as kept",
              "resposta: não: seguem falhando (manteve o item como estava)" in flat, flat)


def test_a_merge_unites_the_answers_of_both_sides():
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common" / "hooks"))
    import _queuemerge
    check("resolve-conflict unites owner_answers like decisions",
          "owner_answers" in _queuemerge.UNION_LISTS, _queuemerge.UNION_LISTS)


def repo_with_owner_answers_7(tmp, it):
    root = build_repo(tmp, [it])
    d = root / ".claude" / "programs" / "fila" / "plan.yaml"
    d.write_text(d.read_text().replace("  id: a1\n", "  id: a1\n  owner_answers: 7\n", 1))
    assert "owner_answers: 7" in d.read_text()
    return root


def test_owner_answers_not_a_list_does_not_crash_status_show_or_answer():
    with tempfile.TemporaryDirectory() as tmp:
        root = repo_with_owner_answers_7(tmp, stuck("a1"))
        for argv in (["status", "fila"], ["status", "fila", "--json"],
                     ["show", "fila", "a1"]):
            p = subprocess.run([sys.executable, str(CEPA_PLAN), *argv, "--repo", str(root)],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL)
            check(f"{' '.join(argv)}: exits 0 without traceback",
                  p.returncode == 0 and "Traceback" not in p.stderr,
                  f"{p.returncode} {p.stderr[-300:]}")
            check(f"{' '.join(argv)}: the item is still shown", "a1" in p.stdout, p.stdout)
        rc, out = answer(root, "a1", "sim: pode reaplicar")
        got = items_of(root)["a1"].get("owner_answers")
        check("answer over owner_answers: 7 exits 0 and records one entry",
              rc == 0 and isinstance(got, list) and len(got) == 1
              and got[0].get("answer") == "sim: pode reaplicar", (rc, out, got))


def test_owner_answers_with_non_dict_entries_does_not_crash():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        d = root / ".claude" / "programs" / "fila" / "plan.yaml"
        d.write_text(d.read_text().replace(
            "  id: a1\n",
            "  id: a1\n  owner_answers: [7, \"a\", null, {date: \"2026-12-01\", answer: \"sim\"}]\n", 1))
        assert "owner_answers: [7," in d.read_text()
        for argv in (["status", "fila"], ["status", "fila", "--json"],
                     ["show", "fila", "a1"]):
            p = subprocess.run([sys.executable, str(CEPA_PLAN), *argv, "--repo", str(root)],
                               capture_output=True, text=True, stdin=subprocess.DEVNULL)
            check(f"{' '.join(argv)}: exits 0 without traceback",
                  p.returncode == 0 and "Traceback" not in p.stderr,
                  f"{p.returncode} {p.stderr[-300:]}")
            if argv[0] == "show":
                flat = " ".join(re.sub(r"\x1b\[[0-9;]*m", "", p.stdout).split())
                check("show prints the valid entry", "resposta: sim" in flat, flat)
        rc, out = answer(root, "a1", "sim: pode reaplicar")
        got = items_of(root)["a1"].get("owner_answers")
        check("answer appends after the valid entry",
              rc == 0 and isinstance(got, list) and len(got) >= 2
              and [x.get("answer") for x in got if isinstance(x, dict)][-2:]
              == ["sim", "sim: pode reaplicar"], (rc, out, got))


def main():
    print("cepa-queue answer: a resposta e a pergunta ficam em owner_answers\n")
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
