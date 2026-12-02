#!/usr/bin/env python3
"""The owner's "no" says what happens to the item, and "not yet" is not a dead end.

Origin (owner, 2026-12-02): `cepa run decide` asked "Os testes que já falhavam
foram corrigidos e posso reaplicar o trabalho pronto? Recomendo não", and the
owner asked back: "Suponha que eu responda não. E aí? O item continua pendente?
O comando me sugere uma ação cuja consequência não é explícita." A "no" reaches
`cepa-queue answer` as `--keep`: the item stays as it was, nothing is created
and the same question comes back at every decide (four times in November for
maestro-calibrar-porteiro; six items of the cepa queue waited on red tests that
no queue item fixed).

What this file pins, against the real CLIs in a real git repo, on a pty:
  - the `n` line of the card says the item stays stuck, nothing is created and
    the question comes back; the line `answer --keep` prints says the same;
  - `cepa-queue answer --wait-for-title` creates the item that clears the
    condition right before the one that waits, sends the waiting item back to
    `pending` behind it (`blocked_by`) and closes its question; the batch then
    offers the new item and not the waiting one;
  - `--wait-for <id>` waits for an item the queue already has;
  - the refusals write nothing;
  - the `i` key of the card and of the group card does the same from `decide`.
"""
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN, CEPA_UNTIL, on_tty, items_of  # noqa: E402

FAILURES = []

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID", "CLAUDE_AUTONOMOUS_RUN_ID",
          "COLUMNS", "LINES"):
    ENV.pop(v, None)

QUESTION = "Os testes que já falhavam foram corrigidos e posso reaplicar o trabalho pronto?"
TITLE = "Consertar os testes que já falham"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def flat(text):
    """The screen without the colors, the card border and the line wraps."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).replace("│", " ").split())


def stuck(ident, question=QUESTION):
    it = item(ident, status="blocked")
    it["evidence"] = "a verificação completa falha por testes alheios"
    it["owner_question"] = f"{question} Recomendo não: seguem falhando"
    it["owner_summary"] = {"impede": "a verificação completa já falha antes deste item",
                           "se_sim": "o trabalho pronto é reaplicado",
                           "se_nao": "o trabalho fica guardado à parte"}
    return it


def answer(root, ident, text, *extra):
    return on_tty([sys.executable, str(CEPA_PLAN), "answer", "fila", ident,
                   "--answer", text, "--repo", str(root)] + list(extra),
                  str(root), env=ENV)


def order(root):
    return list(items_of(root))


def batch_ids(root):
    p = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--json",
                        "--repo", str(root)], capture_output=True, text=True, env=ENV)
    return [str(x.get("id")) for x in json.loads(p.stdout).get("batch") or []], p.stdout


def git_clean(root):
    return subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                          capture_output=True, text=True).stdout.strip() == ""


def test_keep_says_what_happens_to_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, out = answer(root, "a1", "não: seguem falhando", "--keep")
        check("--keep exits 0", rc == 0, out)
        check("--keep says no run touches the item and nothing was created",
              "a1 continua `blocked`" in out
              and "nenhum run toca nele e nada foi criado" in flat(out), out)
        check("--keep says the question comes back",
              "esta pergunta volta no próximo `cepa run decide`" in flat(out), out)
        check("--keep leaves the item as it was",
              items_of(root)["a1"]["status"] == "blocked"
              and items_of(root)["a1"].get("owner_question"), items_of(root)["a1"])


def test_wait_for_title_creates_the_item_before_and_the_item_waits_behind_it():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("z0"), stuck("a1"), item("z9")])
        rc, out = answer(root, "a1", f"ainda não: {QUESTION}", "--wait-for-title", TITLE)
        check("exits 0", rc == 0, out)
        items = items_of(root)
        check("the new item is right before the one that waits",
              order(root) == ["z0", "a1-antes", "a1", "z9"], order(root))
        new = items.get("a1-antes") or {}
        check("the new item is pending, with the title and the reason it exists",
              new.get("status") == "pending" and new.get("title") == TITLE
              and "para destravar a1" in str(new.get("why"))
              and "a verificação completa já falha" in str(new.get("why")), new)
        a1 = items["a1"]
        check("the waiting item is back to pending behind the new one",
              a1["status"] == "pending" and a1["blocked_by"] == ["a1-antes"], a1)
        check("its question is closed: decide does not ask it again",
              "owner_question" not in a1 and "owner_summary" not in a1
              and a1.get("human_pending") is None, a1)
        check("the evidence keeps the answer and what it did",
              "Resposta do dono em" in a1["evidence"]
              and "esperar por a1-antes" in a1["evidence"]
              and "a verificação completa falha por testes alheios" in a1["evidence"],
              a1["evidence"])
        check("the output says it runs by itself and names the new item",
              "a1 → `pending`" in out and "espera a1-antes" in out
              and "sem perguntar de novo" in flat(out)
              and f"item novo criado para destravar: a1-antes — {TITLE}" in out, out)
        check("the answer is committed (only the queue)", git_clean(root),
              subprocess.run(["git", "-C", str(root), "status", "--porcelain"],
                             capture_output=True, text=True).stdout)
        ids, raw = batch_ids(root)
        check("the batch offers the new item and not the one that waits for it",
              "a1-antes" in ids and "a1" not in ids[:ids.index("a1-antes")], raw)
        waiting = subprocess.run([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                                  "--repo", str(root)], capture_output=True,
                                 text=True, env=ENV).stdout
        check("decide has nothing left to ask about it", "a1" not in waiting, waiting)


def test_wait_for_an_item_the_queue_already_has():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1"), item("b1")])
        rc, out = answer(root, "a1", "ainda não", "--wait-for", "b1")
        a1 = items_of(root)["a1"]
        check("exits 0 and creates nothing", rc == 0 and order(root) == ["a1", "b1"], out)
        check("a1 is pending behind b1",
              a1["status"] == "pending" and a1["blocked_by"] == ["b1"], a1)
        check("no 'new item' line", "item novo criado" not in out, out)


def test_wait_for_with_an_id_and_a_title_names_the_new_item():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, out = answer(root, "a1", "ainda não", "--wait-for", "verde",
                         "--wait-for-title", TITLE)
        check("the new item takes the id given",
              rc == 0 and order(root) == ["verde", "a1"]
              and items_of(root)["a1"]["blocked_by"] == ["verde"], out)


def test_refusals_write_nothing():
    cases = [
        ("with --keep", ["--wait-for", "b1", "--keep"], "não combina com `--keep`"),
        ("with --drop", ["--wait-for", "b1", "--drop"], "não combina com `--keep`"),
        ("for itself", ["--wait-for", "a1"], "não pode esperar por ele mesmo"),
        ("for a closed item", ["--wait-for", "d1"], "d1 já está `done`"),
        ("for an unknown id with no title", ["--wait-for", "nada"],
         "a fila fila não tem item 'nada'"),
        ("a title for an id the queue has", ["--wait-for", "b1", "--wait-for-title", "x"],
         "já tem o item 'b1'"),
    ]
    for label, extra, said in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [stuck("a1"), item("b1"), item("d1", status="done")])
            before = items_of(root)
            rc, out = answer(root, "a1", "ainda não", *extra)
            check(f"{label}: exits 2 and says why", rc == 2 and said in flat(out), out)
            check(f"{label}: nothing recorded",
                  items_of(root) == before and "nada foi gravado" in flat(out), out)
    with tempfile.TemporaryDirectory() as tmp:
        done = item("a1", status="done", human_pending="validar em três relatórios")
        root = build_repo(tmp, [done, item("b1")])
        rc, out = answer(root, "a1", "ainda não", "--wait-for", "b1")
        check("a delivered item does not wait: exits 2",
              rc == 2 and "já foi entregue" in flat(out)
              and items_of(root)["a1"]["status"] == "done", out)
    with tempfile.TemporaryDirectory() as tmp:
        b1 = item("b1")
        b1["blocked_by"] = ["a1"]
        root = build_repo(tmp, [stuck("a1"), b1])
        before = items_of(root)
        rc, out = answer(root, "a1", "ainda não", "--wait-for", "b1")
        check("a wait that closes a cycle is refused and writes nothing",
              rc == 2 and "ciclo" in out and items_of(root) == before, out)


def load_run():
    loader = importlib.machinery.SourceFileLoader("cepa_run_wait", str(CEPA_UNTIL))
    spec = importlib.util.spec_from_loader("cepa_run_wait", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_legend_says_what_no_does_to_the_item():
    m = load_run()
    chips = [("y", ""), ("n", ""), ("d", ""), ("i", "")]
    lines = m.legend_lines(chips, {"se_sim": "o trabalho entra",
                                   "se_nao": "o trabalho fica guardado à parte."})
    n = next(l for l in lines if l.startswith("n = "))
    check("n keeps the agent's sentence and adds what happens to the item",
          n.startswith("n = o trabalho fica guardado à parte. The item stays stuck")
          and "no run picks it up" in n and "nothing is created" in n
          and "this question comes back at the next decide" in n, n)
    i = next(l for l in lines if l.startswith("i = "))
    check("i says the item goes back behind another one and is not asked again",
          "goes back to the queue behind it" in i and "not asked again" in i, i)
    bare = m.legend_lines(chips, {})
    check("with no sentence from the agent, n still says it",
          "no run picks it up, nothing is created" in bare[1]
          and "comes back" in bare[1], bare[1])
    delivered = m.legend_lines(chips, {}, True)
    check("a delivered item: n says the question comes back, and there is no i",
          "this question comes back at the next decide" in delivered[1]
          and not any(l.startswith("i = ") for l in delivered), delivered)


def decide_on_tty(root, inputs):
    return on_tty([sys.executable, str(CEPA_UNTIL), "decide", "fila", "--repo", str(root)],
                  str(root), inputs=inputs, env=ENV, timeout=90)


def test_the_i_key_of_the_card_sends_the_item_to_wait():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        rc, out = decide_on_tty(root, [("[i] not yet, it waits for another item", "i"),
                                       ("It waits for which item?", TITLE)])
        check("decide exits 0", rc == 0, out[-1500:])
        check("the card says what n does to the item",
              "The item stays stuck, no run picks it up, nothing is created" in flat(out),
              out[-2500:])
        items = items_of(root)
        check("the new item was created before a1 and a1 waits for it",
              order(root) == ["a1-antes", "a1"]
              and items["a1"]["status"] == "pending"
              and items["a1"]["blocked_by"] == ["a1-antes"]
              and items["a1-antes"]["title"] == TITLE, items)
        check("the card shows what was recorded",
              "espera a1-antes" in flat(out), out[-1500:])
        check("decide commits what the answer wrote", git_clean(root))


def test_the_i_key_with_an_existing_id_waits_for_it():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1"), item("b1")])
        rc, out = decide_on_tty(root, [("[i] not yet, it waits for another item", "i"),
                                       ("It waits for which item?", "b1")])
        check("no item is created; a1 waits for b1",
              rc == 0 and order(root) == ["a1", "b1"]
              and items_of(root)["a1"]["blocked_by"] == ["b1"], out[-1500:])


def test_the_i_key_with_nothing_named_records_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1")])
        before = items_of(root)
        rc, out = decide_on_tty(root, [("[i] not yet, it waits for another item", "i"),
                                       ("It waits for which item?", ""),
                                       ("no item named; nothing recorded", None),
                                       ("[q] quit", "q")])
        check("Enter at the item prompt cancels and the menu comes back",
              rc == 0 and "no item named; nothing recorded" in out
              and items_of(root) == before, out[-1500:])


def test_the_i_key_of_a_group_names_one_item_for_all():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [stuck("a1"), stuck("a2"), item("z9")])
        rc, out = decide_on_tty(root, [("[i] not yet, all 2 wait for another item", "i"),
                                       ("It waits for which item?", TITLE)])
        items = items_of(root)
        check("decide exits 0", rc == 0, out[-1500:])
        check("one item is created, before the first member",
              order(root) == ["a1-antes", "a1", "a2", "z9"], order(root))
        check("both members wait for it",
              all(items[x]["status"] == "pending" and items[x]["blocked_by"] == ["a1-antes"]
                  for x in ("a1", "a2")), items)
        check("the card says how many wait and for what",
              "2 of 2 now wait for a1-antes" in flat(out), out[-1500:])


def main():
    print("cepa run decide — o não diz o que acontece, e o ainda-não tem saída\n")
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
