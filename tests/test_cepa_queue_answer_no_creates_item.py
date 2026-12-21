#!/usr/bin/env python3
"""The owner's "não" creates the item the route declared in `item_se_nao`
(docs/spec/_archive/resposta-do-decide-vira-trabalho.md, "Decided without asking").

Origin (feedback fb-20261205-6): the owner answered "não" on a blocked item whose
route declared `item_se_nao` and no item was born. `cepa run decide` sends the
"não" as `--keep` (the route stays open and the question can come back), so the
creation must happen ONCE: the first "não" records `created` in the item's
`owner_answers` entry and the later ones find it there.

Against the real CLI, in a real git repo, in a PTY:
  - red test: `blocked` item, "não ... --keep" -> one new `pending` item at the end
    of the queue with the declared title and evidence citing origin, question and
    answer; the origin stays `blocked` with its route open;
  - asked again: the second "não" creates nothing and names the item already made;
  - `done`: creates with or without `--keep` (once);
  - `blocked` without `--keep` (the item itself returns to the queue), `nenhum`,
    `--drop`, and a "sim" on a route with only `item_se_nao` create nothing;
  - `precisa_do_dono` -> born with the owner route; the queue still validates.
"""
import re
import subprocess
import sys
import tempfile

import yaml
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN, items_of  # noqa: E402
from test_cepa_plan_answer_creates_item import (  # noqa: E402
    ENV, QUESTION, answer, ordered, routed)

FAILURES = []
DECL = {"titulo": "calibrar X", "precisa_do_dono": False}


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def flat(text):
    """The pty wraps long lines (the temp repo path is long): drop colour codes
    and compare the words, not the physical lines."""
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).split())


def ids(root):
    return [str(i["id"]) for i in ordered(root)]


def valid(root):
    q = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--max", "9",
                        "--repo", str(root), "--json"],
                       capture_output=True, text=True, env=ENV)
    return q.returncode == 0, q.stderr


def test_red_test_no_keep_on_blocked_creates_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL), item("a2")])
        rc, out = answer(root, "a1", "não: deixa pra depois", "--keep")
        check("answer sai 0", rc == 0, out)
        items = ordered(root)
        check("a fila ganha um item", len(items) == 3, ids(root))
        new = items[-1]
        check("o item novo está no fim com o título declarado",
              new.get("title") == "calibrar X", new)
        check("o item novo nasce `pending`", new.get("status") == "pending", new)
        check("sem rota humana", new.get("human_pending") is None, new)
        ev = str(new.get("evidence") or "")
        check("a evidência cita a origem", "a1" in ev, ev)
        check("a evidência cita a pergunta", QUESTION in ev, ev)
        check("a evidência cita a resposta", "não: deixa pra depois" in ev, ev)
        check("o `why` diz que não foi priorizado",
              "ainda não priorizado" in str(new.get("why")), new)
        check("marca de item sem Epic", new.get("sem_epic") is True, new)
        check("a saída imprime a linha do item criado",
              f"item novo criado pela resposta: {new['id']}" in flat(out), out)
        check("a saída não diz que nada foi criado", "nada foi criado" not in flat(out), out)
        check("sem aviso de resposta sem trabalho", "não cria trabalho" not in flat(out), out)
        origin = items_of(root)["a1"]
        check("a origem segue `blocked` com a rota aberta",
              origin["status"] == "blocked" and origin["human_pending"], origin)
        check("a evidência da origem nomeia o item criado",
              str(new["id"]) in str(origin.get("evidence") or ""), origin.get("evidence"))
        ok, err = valid(root)
        check("a fila continua válida", ok, err)


def test_asked_again_creates_once():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL), item("a2")])
        answer(root, "a1", "não: ainda não", "--keep")
        first = ids(root)
        rc, out = answer(root, "a1", "não: continua não", "--keep")
        check("segundo não: sai 0", rc == 0, out)
        check("segundo não: nada a mais na fila", ids(root) == first, ids(root))
        check("segundo não: diz que o item já foi criado",
              first[-1] in flat(out) and "já foi criado" in flat(out), out)
        check("segundo não: não repete a linha de item criado",
              "item novo criado pela resposta" not in flat(out), out)
        text = flat(out)
        check("segundo não: a linha do --keep existe", "a1 continua" in text, out)
        check("segundo não: a linha do --keep não diz que nada foi criado",
              "a1 continua" in text and "e nada foi criado" not in text, text)
        evidence = str(items_of(root)["a1"].get("evidence") or "")
        check("segundo não: a evidência da origem nomeia o item já criado",
              f'O item {first[-1]}, que este "não" criaria, já foi criado por um '
              '"não" anterior.' in evidence, evidence)
        ok, err = valid(root)
        check("a fila continua válida", ok, err)


def test_reworded_title_creates_a_new_one():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL)])
        answer(root, "a1", "não", "--keep")
        plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
        d = yaml.safe_load(plan.read_text())
        for i in d["items"]:
            if i["id"] == "a1":
                i["owner_summary"]["item_se_nao"] = {"titulo": "outra coisa",
                                                      "precisa_do_dono": False}
        plan.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
        answer(root, "a1", "não", "--keep")
        check("título declarado diferente cria outro item",
              len(ids(root)) == 3 and ids(root)[-1] != ids(root)[1], ids(root))


def test_done_creates_with_and_without_keep():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="done", no_item=DECL), item("a2")])
        rc, out = answer(root, "a1", "não: deixa assim")
        check("done sem --keep: cria um item", rc == 0 and len(ids(root)) == 3, out)
        check("done sem --keep: segue done, rota fechada",
              items_of(root)["a1"]["status"] == "done"
              and items_of(root)["a1"]["human_pending"] is None, items_of(root)["a1"])
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="done", no_item=DECL), item("a2")])
        answer(root, "a1", "não", "--keep")
        check("done com --keep: cria", len(ids(root)) == 3, ids(root))
        answer(root, "a1", "não", "--keep")
        check("done com --keep, de novo: segue com um só", len(ids(root)) == 3, ids(root))


def creates_nothing(name, it, text, *extra):
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [it, item("a2")])
        rc, out = answer(root, "a1", text, *extra)
        check(f"{name}: answer sai 0", rc == 0, out)
        check(f"{name}: a fila fica com os mesmos itens", ids(root) == ["a1", "a2"], ids(root))
        return items_of(root)["a1"]


def test_creates_nothing():
    origin = creates_nothing("blocked sem --keep", routed("a1", status="blocked", no_item=DECL),
                           "não: destrava")
    check("blocked sem --keep: o item volta a `pending`",
          origin["status"] == "pending", origin)
    creates_nothing("`nenhum`", routed("a1", status="blocked", no_item="nenhum"),
                    "não", "--keep")
    creates_nothing("--drop", routed("a1", status="blocked", no_item=DECL),
                    "não, encerra", "--drop")
    creates_nothing("sim em rota que só declara o não",
                    routed("a1", status="done", no_item=DECL), "sim: pode")


def test_created_id_is_origin_nao_then_numbered():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL), item("a2")])
        answer(root, "a1", "não", "--keep")
        check("o id criado é <origem>-nao", ids(root)[-1] == "a1-nao", ids(root))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL)])
        answer(root, "a1", "não", "--keep")
        plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
        d = yaml.safe_load(plan.read_text())
        for i in d["items"]:
            if i["id"] == "a1":
                i["owner_summary"]["item_se_nao"] = {"titulo": "outra coisa",
                                                      "precisa_do_dono": False}
        plan.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False))
        answer(root, "a1", "não", "--keep")
        check("a segunda criação distinta é <origem>-nao-2",
              ids(root) == ["a1", "a1-nao", "a1-nao-2"], ids(root))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL),
                                item("a1-nao")])
        answer(root, "a1", "não", "--keep")
        check("com a1-nao já na fila, o novo é a1-nao-2",
              ids(root) == ["a1", "a1-nao", "a1-nao-2"], ids(root))


def test_unaccented_nao_creates():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL), item("a2")])
        rc, out = answer(root, "a1", "nao: deixa pra depois", "--keep")
        check("nao sem acento: sai 0", rc == 0, out)
        check("nao sem acento: cria o item", ids(root) == ["a1", "a2", "a1-nao"], ids(root))


def test_word_boundary_naofoi_creates_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=DECL), item("a2")])
        rc, out = answer(root, "a1", "naofoi isso", "--keep")
        check("naofoi: answer sai 0", rc == 0, out)
        check("naofoi: não cria item", ids(root) == ["a1", "a2"], ids(root))


def test_drop_on_done_creates_nothing():
    origin = creates_nothing("--drop em done", routed("a1", status="done", no_item=DECL),
                             "não, encerra", "--drop")
    check("--drop em done: segue done", origin["status"] == "done", origin)


def test_owner_task_route():
    with tempfile.TemporaryDirectory() as tmp:
        decl = {"titulo": "decidir o limite de X", "precisa_do_dono": True}
        root = build_repo(tmp, [routed("a1", status="blocked", no_item=decl)])
        rc, out = answer(root, "a1", "não", "--keep")
        new = ordered(root)[-1]
        check("precisa_do_dono: item nasce com rota humana",
              rc == 0 and new.get("human_pending") and new.get("status") == "pending", new)
        check("precisa_do_dono: a linha diz que espera o dono", "esperando você" in flat(out), out)
        ok, err = valid(root)
        check("a fila continua válida", ok, err)


def main():
    test_red_test_no_keep_on_blocked_creates_the_item()
    test_asked_again_creates_once()
    test_reworded_title_creates_a_new_one()
    test_done_creates_with_and_without_keep()
    test_creates_nothing()
    test_owner_task_route()
    test_created_id_is_origin_nao_then_numbered()
    test_unaccented_nao_creates()
    test_word_boundary_naofoi_creates_nothing()
    test_drop_on_done_creates_nothing()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntudo ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
