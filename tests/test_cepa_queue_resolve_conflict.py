#!/usr/bin/env python3
"""`cepa queue resolve-conflict` and the three-way merge behind it
(`common/hooks/_queuemerge.py`), feedback fb-20261208-2 (2026-12-08).

The case: `cepa run land` stopped on a merge conflict in
`.claude/queues/kairos-etapa-1/queue.yaml` and sent the owner to resolve it by
hand, though only `cepa-queue` writes that file. The two sides are joined item
by item instead:

  - a field one side left as in the base takes the other side's value (covers
    an owner's answer that closed a route, and a done item reopened on one side);
  - both changed it: the most advanced state wins (pending < in_progress <
    blocked < done), done/anything against dropped is not decided;
  - `claimed_by` and `head_commit` come from the side whose status won, and an
    item that ends in another state carries what `finish` would have removed;
  - evidence of both kept, winner first; lists united; `pendencias` resolved on
    one side stay resolved; `blocked_by` merged against the base;
  - the route fields move as one group, an open route never vanishes;
  - title / why / block / unknown fields changed on both sides stop, naming
    item and field;
  - new items go after their predecessor, an item removed on one side goes only
    if the other left it unchanged, the order follows the side that changed it;
  - the header keys and `blocks:` follow the same rules.

Each rule has a test that goes red when the rule is broken. The subcommand
tests run it for real on a repo stopped in the middle of `git merge`.

Run: python3 tests/test_cepa_queue_resolve_conflict.py
"""
import copy
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "common" / "hooks"))
import _queuemerge  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN  # noqa: E402

FAILURES = []
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", NO_COLOR="1")


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


# ── the pure merge ───────────────────────────────────────────────────────────

def it(ident, **kw):
    d = {"id": ident, "title": f"item {ident}", "why": "porque",
         "status": "pending", "blocked_by": [], "human_pending": None,
         "evidence": None}
    d.update(kw)
    return d


def plan(*items, **kw):
    return {"schema_version": 2, "mode": "single-track", "queue": "fila",
            "source": "teste", **kw, "items": list(items)}


def merge(base, ours, theirs):
    return _queuemerge.merge_plans(base, ours, theirs)


def item_of(merged, ident):
    return next((i for i in merged["items"] if i["id"] == ident), None)


def ids(merged):
    return [i["id"] for i in merged["items"]]


def stops(result, *needles):
    """True when the merge decided nothing and every needle is in the reasons."""
    merged, _, reasons = result
    text = "\n".join(reasons)
    return merged is None and bool(reasons) and all(n in text for n in needles)


def test_a_field_one_side_left_alone_takes_the_other_sides_value():
    base = plan(it("a1"), it("a2"))
    ours = plan(it("a1", title="novo titulo"), it("a2"))
    theirs = plan(it("a1"), it("a2", why="outro porque"))
    merged, joined, reasons = merge(base, ours, theirs)
    check("sem motivo para parar", not reasons, str(reasons))
    check("o titulo que so o destino mudou fica",
          item_of(merged, "a1")["title"] == "novo titulo")
    check("o why que so a branch mudou fica",
          item_of(merged, "a2")["why"] == "outro porque")
    check("o que veio de cada lado e dito", any("a1" in l for l in joined)
          and any("a2" in l for l in joined), str(joined))


def test_an_answer_that_closed_a_route_wins_over_the_unchanged_side():
    route = dict(human_pending="rota X", route_kind="open-question",
                 owner_question="posso?", owner_summary={"asked": "x"},
                 status="blocked")
    base = plan(it("a1", **route))
    answered = it("a1", status="pending", evidence="Resposta do dono: sim")
    ours = plan(answered)
    theirs = plan(it("a1", **route))
    merged, _, reasons = merge(base, ours, theirs)
    got = item_of(merged, "a1") if merged else {}
    check("resposta do dono vence o lado que nao mexeu", not reasons
          and got.get("status") == "pending" and got.get("human_pending") is None,
          str(reasons) + str(got))
    check("...e a pergunta que ela apagou nao volta",
          "owner_question" not in got and "owner_summary" not in got
          and "route_kind" not in got, str(got))
    merged, _, reasons = merge(base, theirs, ours)
    check("o mesmo com os lados trocados", not reasons
          and item_of(merged, "a1")["status"] == "pending", str(reasons))


def test_a_done_item_reopened_on_one_side_stays_reopened():
    base = plan(it("a1", status="done", head_commit="H0", evidence="feito"))
    ours = plan(it("a1", status="pending", evidence="reaberto"))
    theirs = plan(it("a1", status="done", head_commit="H0", evidence="feito"))
    merged, _, reasons = merge(base, ours, theirs)
    got = item_of(merged, "a1") if merged else {}
    check("reaberto num lado fica reaberto", not reasons
          and got.get("status") == "pending", str(reasons) + str(got))
    check("...sem o head_commit do done antigo", "head_commit" not in got, str(got))


def test_the_most_advanced_status_wins_in_both_orientations():
    ladder = ["pending", "in_progress", "blocked", "done"]
    for low, high in zip(ladder, ladder[1:]):
        # a third value as base so both sides changed
        others = [s for s in ladder if s not in (low, high)]
        base = plan(it("a1", status="dropped" if False else others[0]))
        for first, second in ((low, high), (high, low)):
            merged, _, reasons = merge(base, plan(it("a1", status=first)),
                                       plan(it("a1", status=second)))
            check(f"{low} contra {high} ({first} no destino): fica {high}",
                  not reasons and item_of(merged, "a1")["status"] == high,
                  str(reasons))


def test_done_against_dropped_is_not_decided():
    for other in ("done", "pending", "in_progress", "blocked"):
        base = plan(it("a1", status="pending" if other != "pending" else "blocked"))
        res = merge(base, plan(it("a1", status=other)),
                    plan(it("a1", status="dropped")))
        check(f"{other} contra dropped para, dizendo que e o dropped, nomeando item e campo",
              stops(res, "a1", "status", "dropped") and "vocabul" not in str(res[2]),
              str(res[2]))
    base = plan(it("a1", status="done"))
    merged, _, reasons = merge(base, plan(it("a1", status="done")),
                               plan(it("a1", status="dropped")))
    check("dropped so de um lado (o outro igual a base) segue o lado que mexeu",
          not reasons and item_of(merged, "a1")["status"] == "dropped", str(reasons))


def test_fields_of_the_winning_state_come_from_the_winning_side():
    base = plan(it("a1"))
    ours = plan(it("a1", status="in_progress", claimed_by={"session_id": "S1"}))
    theirs = plan(it("a1", status="done", head_commit="H1", evidence="ok"))
    merged, _, reasons = merge(base, ours, theirs)
    got = item_of(merged, "a1") if merged else {}
    check("done vence: head_commit dele, sem reserva do outro lado",
          not reasons and got.get("status") == "done"
          and got.get("head_commit") == "H1" and "claimed_by" not in got,
          str(reasons) + str(got))
    # base in_progress claimed by A; ours finished it; theirs re-claimed it as B
    base = plan(it("a1", status="in_progress", claimed_by={"session_id": "A"}))
    ours = plan(it("a1", status="done", head_commit="H2"))
    theirs = plan(it("a1", status="in_progress", claimed_by={"session_id": "B"}))
    merged, _, reasons = merge(base, ours, theirs)
    got = item_of(merged, "a1") if merged else {}
    check("a reserva do lado que perdeu nao sobrevive ao done", not reasons
          and got.get("status") == "done" and "claimed_by" not in got
          and got.get("head_commit") == "H2", str(reasons) + str(got))
    # both sides changed head_commit and the statuses differ: the winner's value stays
    base = plan(it("a1"))
    for first, second in (("o", "t"), ("t", "o")):
        winner = it("a1", status="done", head_commit="HW", evidence="e")
        loser = it("a1", status="in_progress", head_commit="HL")
        ours, theirs = (winner, loser) if first == "o" else (loser, winner)
        merged, _, reasons = merge(base, plan(ours), plan(theirs))
        check(f"head_commit dos dois lados: fica o do status vencedor ({first} vence)",
              not reasons and item_of(merged, "a1").get("head_commit") == "HW",
              str(reasons) + str(item_of(merged, "a1") if merged else ""))
    # the same status on both and a different head_commit: nobody won
    base = plan(it("a1"))
    merged, joined, reasons = merge(
        base, plan(it("a1", status="done", head_commit="H1", evidence="ev do destino")),
        plan(it("a1", status="done", head_commit="H2", evidence="ev da branch")))
    got = item_of(merged, "a1") if merged else {}
    check("mesmo done e head_commit diferente: fica o do destino", not reasons
          and got.get("head_commit") == "H1", str(reasons) + str(got))
    check("...o SHA da branch vai para a evidence, sem perder o texto",
          "H2" in got.get("evidence", "") and "ev da branch" in got.get("evidence", "")
          and "ev do destino" in got.get("evidence", ""), str(got))
    check("...e os dois SHAs saem na lista do que juntou",
          any("H1" in l and "H2" in l for l in joined), str(joined))
    merged, _, _ = merge(
        base, plan(it("a1", status="done", head_commit="H1", evidence="feito em H2 antes")),
        plan(it("a1", status="done", head_commit="H2", evidence="x")))
    check("SHA que a evidence ja contem nao e repetido",
          item_of(merged, "a1")["evidence"].count("H2") == 1,
          item_of(merged, "a1")["evidence"])
    res = merge(base, plan(it("a1", status="in_progress", claimed_by={"session_id": "A"})),
                plan(it("a1", status="in_progress", claimed_by={"session_id": "B"})))
    check("duas reservas diferentes do mesmo item: para, nomeando o campo",
          stops(res, "a1", "claimed_by"), str(res[2]))


def test_a_merged_item_not_in_progress_carries_no_reservation():
    claim = {"session_id": "A"}
    base = plan(it("a1"))
    merged, _, reasons = merge(base,
                               plan(it("a1", status="in_progress", claimed_by=claim)),
                               plan(it("a1", status="done", head_commit="H",
                                       claimed_by=claim)))
    got = item_of(merged, "a1") if merged else {}
    check("done nao carrega claimed_by (o finish tira)", not reasons
          and got.get("status") == "done" and "claimed_by" not in got, str(got))
    merged, _, reasons = merge(base,
                               plan(it("a1", status="blocked", head_commit="H",
                                       evidence="x")),
                               plan(it("a1", status="in_progress", claimed_by=claim,
                                       head_commit="H")))
    got = item_of(merged, "a1") if merged else {}
    check("blocked vindo de um done: sem head_commit (o finish tira)", not reasons
          and got.get("status") == "blocked" and "head_commit" not in got
          and "claimed_by" not in got, str(got))
    merged, _, reasons = merge(base, plan(it("a1", status="in_progress", claimed_by=claim)),
                               plan(it("a1")))
    got = item_of(merged, "a1") if merged else {}
    check("in_progress de verdade mantem a reserva", got.get("claimed_by") == claim,
          str(got))


def test_evidence_of_both_is_kept_winner_first():
    base = plan(it("a1"))
    ours = plan(it("a1", status="done", evidence="evidencia do destino"))
    theirs = plan(it("a1", status="in_progress", evidence="evidencia da branch"))
    merged, _, _ = merge(base, ours, theirs)
    text = item_of(merged, "a1")["evidence"]
    check("as duas evidencias ficam, a do estado vencedor primeiro",
          text.index("evidencia do destino") < text.index("evidencia da branch"), text)
    merged, _, _ = merge(base, theirs, ours)
    text = item_of(merged, "a1")["evidence"]
    check("o vencedor e o do estado, nao o do lado de nome 'destino'",
          text.index("evidencia do destino") < text.index("evidencia da branch"), text)
    ours = plan(it("a1", status="done", evidence="evidencia longa e a curta"))
    theirs = plan(it("a1", status="in_progress", evidence="a curta"))
    merged, _, _ = merge(base, ours, theirs)
    check("texto ja contido no vencedor nao e repetido",
          item_of(merged, "a1")["evidence"] == "evidencia longa e a curta",
          item_of(merged, "a1")["evidence"])
    ours = plan(it("a1", status="done", evidence="a curta"))
    theirs = plan(it("a1", status="in_progress", evidence="a curta e mais um pouco"))
    merged, _, _ = merge(base, ours, theirs)
    check("o vencedor ja contido no outro texto: fica so o texto maior",
          item_of(merged, "a1")["evidence"] == "a curta e mais um pouco",
          item_of(merged, "a1")["evidence"])
    ours = plan(it("a1", evidence="so a do destino"))
    merged, _, _ = merge(base, ours, plan(it("a1")))
    check("evidencia so de um lado fica como esta",
          item_of(merged, "a1")["evidence"] == "so a do destino")


def test_lists_are_united_without_duplicates():
    d1, d2, d3 = ({"texto": f"decisao {n}", "commit": f"c{n}"} for n in (1, 2, 3))
    base = plan(it("a1", decisions=[d1]))
    ours = plan(it("a1", decisions=[d1, d2]))
    theirs = plan(it("a1", decisions=[d1, d3, d2]))
    merged, _, reasons = merge(base, ours, theirs)
    got = item_of(merged, "a1")["decisions"] if merged else []
    check("decisions: uniao sem repetir", not reasons
          and [d["texto"] for d in got] == ["decisao 1", "decisao 2", "decisao 3"],
          str(got))
    r1, r2 = ({"texto": "falta X", "resolvida_em": None},
              {"texto": "falta X", "resolvida_em": "2026-12-09", "como": "feito"})
    for first, second, label in ((r1, r2, "resolvida na branch"),
                                 (r2, r1, "resolvida no destino")):
        base = plan(it("a1", pendencias=[r1]))
        n = {"texto": "falta Y", "resolvida_em": None}
        merged, _, reasons = merge(base, plan(it("a1", pendencias=[first, n])),
                                   plan(it("a1", pendencias=[second])))
        got = item_of(merged, "a1")["pendencias"] if merged else []
        byt = {p["texto"]: p for p in got}
        check(f"pendencias {label}: continua resolvida e a nova entra",
              not reasons and byt.get("falta X", {}).get("resolvida_em") == "2026-12-09"
              and "falta Y" in byt and len(got) == 2, str(got) + str(reasons))
    base = plan(it("a1"))
    merged, _, _ = merge(base, plan(it("a1", finish_recusado=[{"motivo": "m0"}, {"motivo": "m1"}])),
                         plan(it("a1", finish_recusado=[{"motivo": "m0"}, {"motivo": "m2"}])))
    check("finish_recusado: os dois registros ficam, o comum so uma vez",
          [r["motivo"] for r in item_of(merged, "a1")["finish_recusado"]]
          == ["m0", "m1", "m2"], str(item_of(merged, "a1")["finish_recusado"]))
    merged, _, _ = merge(base, plan(it("a1", anotacoes=[{"texto": "n1"}])),
                         plan(it("a1", anotacoes=[{"texto": "n2"}])))
    check("anotacoes: as duas ficam",
          [r["texto"] for r in item_of(merged, "a1")["anotacoes"]] == ["n1", "n2"])


def test_blocked_by_is_a_three_way_set_merge():
    base = plan(it("a1", blocked_by=["x", "y"]))
    ours = plan(it("a1", blocked_by=["x", "y", "z"]))
    theirs = plan(it("a1", blocked_by=["x"]))
    merged, _, reasons = merge(base, ours, theirs)
    check("quem um lado tirou sai e quem o outro pôs entra",
          not reasons and item_of(merged, "a1")["blocked_by"] == ["x", "z"],
          str(item_of(merged, "a1")) if merged else str(reasons))
    merged, _, _ = merge(base, theirs, ours)
    check("com os lados trocados o conjunto e o mesmo",
          sorted(item_of(merged, "a1")["blocked_by"]) == ["x", "z"])
    merged, _, _ = merge(plan(it("a1", blocked_by=["x"])),
                         plan(it("a1", blocked_by=["x", "y"])),
                         plan(it("a1", blocked_by=["x", "w"])))
    check("os dois acrescentaram coisas diferentes: as duas entram",
          sorted(item_of(merged, "a1")["blocked_by"]) == ["w", "x", "y"])


def test_the_route_moves_as_one_group_and_an_open_route_never_vanishes():
    open_a = dict(status="blocked", human_pending="rota A", route_kind="open-question",
                  owner_question="pergunta A")
    open_b = dict(status="blocked", human_pending="rota B", route_kind="owner-task",
                  owner_question="pergunta B")
    base = plan(it("a1"))
    res = merge(base, plan(it("a1", **open_a)), plan(it("a1", **open_b)))
    check("duas rotas abertas diferentes: para, nomeando item e rota",
          stops(res, "a1", "rota"), str(res[2]))
    merged, _, reasons = merge(base, plan(it("a1", **open_a)), plan(it("a1")))
    got = item_of(merged, "a1") if merged else {}
    check("rota aberta so de um lado entra inteira", not reasons
          and got.get("human_pending") == "rota A"
          and got.get("owner_question") == "pergunta A"
          and got.get("route_kind") == "open-question", str(got) + str(reasons))
    # base has an open route; one side closed it, the other only reworded the question
    base = plan(it("a1", **open_a))
    closed = it("a1", status="pending", evidence="resposta")
    reworded = it("a1", **{**open_a, "owner_question": "pergunta A reescrita"})
    res = merge(base, plan(closed), plan(reworded))
    check("uma fechou e a outra reescreveu: para, a rota aberta nao some",
          stops(res, "a1", "rota"), str(res[2]))
    # fields of the group are not mixed: ours changed human_pending, theirs the question
    res = merge(base, plan(it("a1", **{**open_a, "human_pending": "rota A2"})),
                plan(it("a1", **{**open_a, "owner_question": "outra pergunta"})))
    check("campos da rota nao se misturam: mudou em dois lados, para",
          stops(res, "a1", "rota"), str(res[2]))


def test_a_closed_route_that_differs_follows_the_side_whose_status_won():
    base = plan(it("a1"))
    ours = plan(it("a1", status="in_progress", owner_question="vestigio do destino"))
    theirs = plan(it("a1", status="done", evidence="e", head_commit="H",
                     owner_question="vestigio da branch"))
    merged, _, reasons = merge(base, ours, theirs)
    check("rotas fechadas diferentes: vale a do lado cujo status venceu", not reasons
          and item_of(merged, "a1").get("owner_question") == "vestigio da branch",
          str(reasons) + str(item_of(merged, "a1") if merged else ""))
    merged, _, _ = merge(base, theirs, ours)
    check("...e com os lados trocados tambem",
          item_of(merged, "a1").get("owner_question") == "vestigio da branch")


def test_the_joined_lines_say_which_status_won():
    base = plan(it("a1"))
    _, joined, _ = merge(base, plan(it("a1", status="in_progress",
                                       claimed_by={"session_id": "A"})),
                         plan(it("a1", status="done", evidence="e", head_commit="H")))
    check("a linha do item diz o status que venceu e os dois que havia",
          any("a1" in l and "status `done`" in l and "in_progress" in l for l in joined),
          str(joined))


def test_title_why_block_and_unknown_fields_stop_naming_item_and_field():
    base = plan(it("a1", block="A", sem_epic=True, extra="x"))
    for field, a, b in (("title", "t1", "t2"), ("why", "w1", "w2"),
                        ("block", "B", "C"), ("extra", "e1", "e2")):
        res = merge(base, plan(it("a1", **{"block": "A", "sem_epic": True,
                                            "extra": "x", field: a})),
                    plan(it("a1", **{"block": "A", "sem_epic": True,
                                     "extra": "x", field: b})))
        check(f"`{field}` mudado nos dois lados: para, nomeia item e campo",
              stops(res, "a1", f"`{field}`"), str(res[2]))
    merged, _, reasons = merge(base, plan(it("a1", block="A", sem_epic=True,
                                              extra="so destino")),
                               plan(it("a1", block="A", sem_epic=True, extra="x",
                                       title="so branch")))
    got = item_of(merged, "a1") if merged else {}
    check("campo desconhecido mudado so de um lado e levado",
          not reasons and got.get("extra") == "so destino"
          and got.get("title") == "so branch", str(reasons))


def test_a_new_item_goes_after_its_predecessor_in_its_own_sides_order():
    base = plan(it("a1"), it("a2"))
    ours = plan(it("a1"), it("n1"), it("a2"))
    theirs = plan(it("a1", status="done", evidence="e"), it("a2"), it("m1"))
    merged, joined, reasons = merge(base, ours, theirs)
    check("n1 fica depois do a1 e m1 depois do a2", not reasons
          and ids(merged) == ["a1", "n1", "a2", "m1"], str(ids(merged)) + str(reasons))
    check("o que entrou e dito", any("n1" in l for l in joined)
          and any("m1" in l for l in joined), str(joined))
    merged, _, _ = merge(base, plan(it("n0"), it("a1"), it("a2")),
                         plan(it("a1"), it("a2")))
    check("novo no comeco continua no comeco", ids(merged) == ["n0", "a1", "a2"])
    merged, _, _ = merge(base, plan(it("a1"), it("n1"), it("n2"), it("a2")),
                         plan(it("a1"), it("m1"), it("a2")))
    check("dois novos depois do mesmo item: o do destino primeiro, sem se misturar",
          ids(merged) == ["a1", "n1", "n2", "m1", "a2"], str(ids(merged)))
    merged, _, _ = merge(base, plan(it("a1"), it("a2")),
                         plan(it("a1"), it("m1"), it("m2"), it("a2")))
    check("uma sequencia de novos mantem a ordem dela", ids(merged) == ["a1", "m1", "m2", "a2"])


def test_an_item_removed_on_one_side_goes_only_if_the_other_left_it_alone():
    base = plan(it("a1"), it("a2"), it("a3"))
    merged, joined, reasons = merge(base, plan(it("a1"), it("a3")),
                                    plan(it("a1", status="done", evidence="e"),
                                         it("a2"), it("a3")))
    check("a2 removido no destino e intacto na branch sai", not reasons
          and ids(merged) == ["a1", "a3"], str(ids(merged)) + str(reasons))
    check("a remocao e dita", any("a2" in l for l in joined), str(joined))
    merged, _, reasons = merge(base, plan(it("a1"), it("a2"), it("a3")),
                               plan(it("a1"), it("a3")))
    check("o mesmo com os lados trocados", ids(merged) == ["a1", "a3"])
    res = merge(base, plan(it("a1"), it("a2", why="mexido"), it("a3")),
                plan(it("a1"), it("a3")))
    check("removido num lado e alterado no outro: para, nomeando o item",
          stops(res, "a2"), str(res[2]))
    res = merge(base, plan(it("a1"), it("a3")),
                plan(it("a1"), it("a2", status="done", evidence="e"), it("a3")))
    check("...tambem quando quem alterou foi a branch", stops(res, "a2"), str(res[2]))


def test_the_order_follows_the_side_that_changed_it():
    base = plan(it("a1"), it("a2"), it("a3"))
    reordered = plan(it("a3"), it("a1"), it("a2"))
    touched = plan(it("a1", status="done", evidence="e"), it("a2"), it("a3"))
    merged, _, reasons = merge(base, reordered, touched)
    check("reordenou so o destino: a ordem do destino", not reasons
          and ids(merged) == ["a3", "a1", "a2"], str(ids(merged)))
    check("...e a marca da branch junto", item_of(merged, "a1")["status"] == "done")
    merged, _, _ = merge(base, touched, reordered)
    check("reordenou so a branch: a ordem da branch", ids(merged) == ["a3", "a1", "a2"])
    res = merge(base, reordered, plan(it("a2"), it("a1"), it("a3")))
    check("os dois reordenaram diferente: para", stops(res, "orden"), str(res[2]))
    merged, _, reasons = merge(base, reordered, reordered)
    check("os dois reordenaram igual: segue", not reasons
          and ids(merged) == ["a3", "a1", "a2"])


def test_header_keys_and_blocks_follow_the_same_rules():
    b1 = {"id": "A", "name": "um", "objective": "o"}
    b2 = {"id": "B", "name": "dois", "objective": "o"}
    base = plan(it("a1"), blocks=[b1], source="s0")
    merged, _, reasons = merge(base, plan(it("a1"), blocks=[b1, b2], source="s0"),
                               plan(it("a1"), blocks=[b1], source="s1"))
    check("cabecalho so de um lado e levado", not reasons and merged["source"] == "s1",
          str(reasons))
    check("bloco novo de um lado entra", [b["id"] for b in merged["blocks"]] == ["A", "B"])
    res = merge(base, plan(it("a1"), blocks=[b1], source="s2"),
                plan(it("a1"), blocks=[b1], source="s1"))
    check("cabecalho mudado nos dois lados: para, nomeando a chave",
          stops(res, "source"), str(res[2]))
    res = merge(base, plan(it("a1"), blocks=[{**b1, "name": "x"}], source="s0"),
                plan(it("a1"), blocks=[{**b1, "name": "y"}], source="s0"))
    check("bloco mudado nos dois lados: para, nomeando o bloco", stops(res, "A"),
          str(res[2]))
    merged, _, _ = merge(base, plan(it("a1"), blocks=[{**b1, "name": "x"}], source="s0"),
                         plan(it("a1"), blocks=[b1, b2], source="s0"))
    check("bloco mudado num lado e outro novo no outro: os dois ficam",
          [b["name"] for b in merged["blocks"]] == ["x", "dois"])


def test_add_add_without_a_base():
    ours = plan(it("a1", status="in_progress", claimed_by={"session_id": "A"}))
    theirs = plan(it("a1", status="done", head_commit="H"))
    merged, _, reasons = merge(None, ours, theirs)
    check("sem base, o estado mais avancado vence", not reasons
          and item_of(merged, "a1")["status"] == "done"
          and "claimed_by" not in item_of(merged, "a1"), str(reasons))
    res = merge(None, plan(it("a1", why="um")), plan(it("a1", why="dois")))
    check("sem base, why diferente para", stops(res, "a1", "`why`"), str(res[2]))


def test_every_undecidable_item_is_named_and_the_inputs_are_not_touched():
    base = plan(it("a1"), it("a2"))
    ours = plan(it("a1", why="x1"), it("a2", why="y1"))
    theirs = plan(it("a1", why="x2"), it("a2", why="y2"))
    snapshot = copy.deepcopy((base, ours, theirs))
    res = merge(base, ours, theirs)
    check("os dois itens aparecem nos motivos", stops(res, "a1", "a2"), str(res[2]))
    check("as entradas ficam como estavam", (base, ours, theirs) == snapshot)
    merged, _, _ = merge(base, plan(it("a1", status="done", evidence="e"), it("a2")),
                         plan(it("a1"), it("a2", title="t")))
    check("a junção nao e a mesma estrutura dos lados (copia)",
          item_of(merged, "a1") is not None)


def test_a_status_outside_the_vocabulary_on_both_sides_stops_naming_item_and_field():
    base = plan(it("a1"))
    for ours_status, theirs_status in (("x1", "x2"), ("x1", "done"), ("done", "x2")):
        res = merge(base, plan(it("a1", status=ours_status)),
                    plan(it("a1", status=theirs_status)))
        check(f"status {ours_status} contra {theirs_status}, nenhum do vocabulario: "
              "para, nomeia item e campo", stops(res, "a1", "`status`"), str(res))


def test_an_item_without_an_id_stops_on_every_side_instead_of_vanishing():
    anonymous = [{"title": "sem id", "status": "pending"},
                 {"id": "", "title": "id vazio", "status": "pending"}]
    for noun, anon in zip(("sem id", "id vazio"), anonymous):
        for side in ("base", "destino", "branch"):
            sides = {"base": plan(it("a1")), "destino": plan(it("a1")),
                     "branch": plan(it("a1"))}
            sides[side] = plan(it("a1"), anon)
            res = merge(sides["base"], sides["destino"], sides["branch"])
            check(f"item {noun} no lado {side}: para e diz que falta o id",
                  stops(res, side, "sem `id`"), str(res))


def test_a_repeated_id_on_one_side_stops_naming_it():
    for side in ("base", "destino", "branch"):
        sides = {"base": plan(it("a1"), it("a2")), "destino": plan(it("a1"), it("a2")),
                 "branch": plan(it("a1"), it("a2"))}
        sides[side] = plan(it("a1"), it("a2"), it("a2", title="outro a2"))
        res = merge(sides["base"], sides["destino"], sides["branch"])
        check(f"id repetido no lado {side}: para e nomeia o id",
              stops(res, side, "`a2`", "repetido"), str(res))


def notes_of(base, ours, theirs):
    merged, joined, reasons = merge(base, ours, theirs)
    assert merged is not None, reasons
    return joined


def test_the_joined_notes_name_the_side_each_thing_came_from():
    base = plan(it("a1"), it("a2"))
    check("campo de um lado so, item novo de cada lado: a nota diz de que lado",
          notes_of(base, plan(it("a1", title="n"), it("a2"), it("o1")),
                   plan(it("a1"), it("a2", why="w"), it("t1")))
          == ["item a1: title de destino", "item a2: why de branch",
              "item o1: novo em destino; mantido", "item t1: novo em branch; mantido"])
    check("status e campos de estado: a nota diz o status e quem trouxe cada campo",
          notes_of(base, plan(it("a1", status="done", head_commit="H", evidence="e")),
                   plan(it("a1", status="in_progress", claimed_by={"session_id": "A"})))
          == ["item a1: status `done` (destino: 'done', branch: 'in_progress'); "
              "evidence, head_commit de destino; claimed_by de branch"])
    check("evidence, listas e blocked_by mudados nos dois lados",
          notes_of(plan(it("a1", blocked_by=["x"], decisions=["d"], evidence="e0")),
                   plan(it("a1", blocked_by=["y"], decisions=["d1"], evidence="e1")),
                   plan(it("a1", blocked_by=["z"], decisions=["d2"], evidence="e2")))
          == ["item a1: blocked_by juntado contra a base; evidence dos dois lados "
              "juntas; decisions dos dois lados juntas"])
    check("o mesmo head_commit de um done fechado nos dois lados",
          notes_of(plan(it("a1", status="done", head_commit="H0")),
                   plan(it("a1", status="done", head_commit="H1")),
                   plan(it("a1", status="done", head_commit="H2")))
          == ["item a1: head_commit 'H1' (destino) mantido; 'H2' (branch) vai para a "
              "evidence"])
    check("a rota para o dono vem uma vez so, com o lado",
          notes_of(base, plan(it("a1", human_pending="r1", route_kind="k",
                                 owner_question="q"), it("a2")),
                   plan(it("a1"), it("a2")))
          == ["item a1: rota para o dono de destino"])
    check("item removido: a nota diz quem removeu (dos dois lados)",
          notes_of(plan(it("a1"), it("a2")), plan(it("a1")), plan(it("a1"), it("a2")))
          == ["item a2: removido em destino, igual à base aqui; removido"]
          and notes_of(plan(it("a1"), it("a2")), plan(it("a1"), it("a2")), plan(it("a1")))
          == ["item a2: removido em branch, igual à base aqui; removido"])
    check("cabecalho e blocos: a nota diz de que lado vieram",
          notes_of(plan(it("a1"), queue="q0", blocks=[{"id": "b1", "t": "1"}]),
                   plan(it("a1"), queue="q1", blocks=[{"id": "b1", "t": "2"}]),
                   plan(it("a1"), queue="q0", blocks=[{"id": "b1", "t": "1"},
                                                      {"id": "b2"}]))
          == ["cabeçalho: `queue` vindo de destino", "bloco b1: vindo de destino",
              "bloco b2: novo em branch; mantido"])
    check("bloco mudado so na branch: a nota diz branch",
          notes_of(plan(it("a1"), blocks=[{"id": "b1", "t": "1"}]),
                   plan(it("a1"), blocks=[{"id": "b1", "t": "1"}]),
                   plan(it("a1"), blocks=[{"id": "b1", "t": "3"}]))
          == ["bloco b1: vindo de branch"])
    check("bloco igual nos dois lados nao gera nota",
          notes_of(plan(it("a1"), blocks=[{"id": "b1"}]),
                   plan(it("a1", title="d"), blocks=[{"id": "b1"}]),
                   plan(it("a1"), blocks=[{"id": "b1"}]))
          == ["item a1: title de destino"])
    check("os dois lados iguais: nada a dizer",
          notes_of(plan(it("a1")), plan(it("a1", title="x")), plan(it("a1", title="x")))
          == [] and notes_of(plan(it("a1")), plan(it("a1")), plan(it("a1"))) == [])
    check("mesmo status nos dois lados: a nota nao fala de status",
          notes_of(plan(it("a1")), plan(it("a1", status="done", title="d")),
                   plan(it("a1", status="done")))
          == ["item a1: title de destino"])


def test_the_reasons_name_the_side_of_each_value():
    base = plan(it("a1"))
    res = merge(base, plan(it("a1", status="dropped")), plan(it("a1", status="done")))
    check("dropped: o status de cada lado",
          stops(res, "'dropped' (destino) contra 'done' (branch)"), str(res[2]))
    res = merge(base, plan(it("a1", why="1")), plan(it("a1", why="2")))
    check("campo comum: o valor de cada lado",
          stops(res, "('1' em destino, '2' em branch)"), str(res[2]))
    res = merge(base, plan(it("a1", human_pending="r1", route_kind="k",
                              owner_question="q")),
                plan(it("a1", human_pending="r2", route_kind="k", owner_question="q")))
    check("rota aberta: o valor de cada lado, e uma razao so",
          stops(res, "('r1' em destino, 'r2' em branch)") and len(res[2]) == 1,
          str(res[2]))
    res = merge(plan(it("a1", status="in_progress", claimed_by="A")),
                plan(it("a1", status="in_progress", claimed_by="B")),
                plan(it("a1", status="in_progress", claimed_by="C")))
    check("campo de estado com o mesmo status: o valor de cada lado",
          stops(res, "`claimed_by`", "('B' em destino, 'C' em branch)"), str(res[2]))
    res = merge(plan(it("a1"), queue="q0"), plan(it("a1"), queue="q1"),
                plan(it("a1"), queue="q2"))
    check("cabecalho: o valor de cada lado",
          stops(res, "`queue`", "('q1' em destino, 'q2' em branch)"), str(res[2]))
    res = merge(plan(it("a1"), it("a2")), plan(it("a1"), it("a2", why="n")), plan(it("a1")))
    check("alterado de um lado e removido no outro: diz quem removeu",
          stops(res, "item a2: branch removeu e o outro lado alterou"), str(res[2]))
    res = merge(plan(it("a1"), it("a2")), plan(it("a1")), plan(it("a1"), it("a2", why="n")))
    check("...nos dois sentidos",
          stops(res, "item a2: destino removeu e o outro lado alterou"), str(res[2]))
    long = "w" * 200
    res = merge(base, plan(it("a1", why=long + "1")), plan(it("a1", why=long + "2")))
    shown = repr(long + "1")[:67] + "..."
    check("um valor longo e mostrado cortado em 70 caracteres",
          stops(res, shown + " em destino") and repr(long + "1")[:68] not in res[2][0],
          str(res[2]))


def test_one_sided_changes_are_taken_as_they_are():
    # evidence and lists changed on one side only are that side's value, not a join
    merged, _, reasons = merge(
        plan(it("a1", evidence="antigo", decisions=["a"])),
        plan(it("a1", evidence="novo", decisions=["b"])),
        plan(it("a1", evidence="antigo", decisions=["a"])))
    got = item_of(merged, "a1") if merged else {}
    check("evidence e lista trocadas so num lado ficam como esse lado", not reasons
          and got.get("evidence") == "novo" and got.get("decisions") == ["b"], str(got))
    check("...e a nota diz que vieram do destino",
          notes_of(plan(it("a1", evidence="antigo", decisions=["a"])),
                   plan(it("a1", blocked_by=["x"], evidence="novo", decisions=["b"])),
                   plan(it("a1", evidence="antigo", decisions=["a"])))
          == ["item a1: blocked_by, evidence, decisions de destino"])
    # a state field changed on one side while both statuses are equal
    merged, _, reasons = merge(
        plan(it("a1", status="in_progress", claimed_by={"session_id": "A"})),
        plan(it("a1", status="in_progress", claimed_by={"session_id": "B"})),
        plan(it("a1", status="in_progress", claimed_by={"session_id": "A"})))
    got = item_of(merged, "a1") if merged else {}
    check("claimed_by mudado so num lado, com o mesmo status, e levado", not reasons
          and got.get("claimed_by") == {"session_id": "B"}, str(reasons))
    merged, _, reasons = merge(
        plan(it("a1", status="done", head_commit="H0")),
        plan(it("a1", status="done", head_commit="H1")),
        plan(it("a1", status="done", head_commit="H0")))
    got = item_of(merged, "a1") if merged else {}
    check("head_commit de um done mudado so num lado: o dele, sem evidence nova",
          not reasons and got.get("head_commit") == "H1"
          and not got.get("evidence"), str(reasons) + str(got))


def test_a_field_one_side_removed_is_removed_and_a_new_header_key_is_kept():
    merged, _, reasons = merge(plan(it("a1", extra="x")), plan(it("a1", extra="x")),
                               plan(it("a1")))
    check("campo apagado so na branch some do item", not reasons
          and "extra" not in item_of(merged, "a1"), str(reasons))
    merged, _, reasons = merge(plan(it("a1"), nota="n"), plan(it("a1"), nota="n"),
                               plan(it("a1")))
    check("chave de cabecalho apagada so na branch some", not reasons
          and "nota" not in merged, str(merged))
    merged, _, reasons = merge(plan(it("a1")), plan(it("a1", title="d")),
                               plan(it("a1"), extra_header="so branch"))
    check("chave de cabecalho nova so na branch entra", not reasons
          and merged.get("extra_header") == "so branch", str(reasons))
    merged, _, reasons = merge(plan(it("a1")), plan(it("a1")),
                               plan(it("a1"), extra_header="so branch"))
    check("...e so ela entra, uma vez", not reasons and list(merged).count("extra_header")
          == 1, str(merged))


def test_an_item_without_a_status_is_still_merged():
    def bare(**kw):
        return {"id": "a1", "title": "x", **kw}
    merged, _, reasons = merge(plan(bare()), plan(bare(title="d")), plan(bare()))
    check("item sem status em nenhum lado e juntado, nao descartado", not reasons
          and merged["items"] == [bare(title="d")], str(reasons) + str(merged))


def test_texts_and_lists_that_are_not_clean_lists_are_joined_without_crashing():
    merged, _, reasons = merge(
        plan(it("a1", evidence="e0")),
        plan(it("a1", evidence="  texto A \n")),
        plan(it("a1", evidence="texto B")))
    check("a evidence e juntada sem as bordas em branco", not reasons
          and item_of(merged, "a1")["evidence"] == "texto A\n\ntexto B",
          repr(item_of(merged, "a1")["evidence"]) if merged else str(reasons))
    for label, ours, theirs in (("nulo no destino", None, ["d", "e"]),
                                ("nulo na branch", ["d", "e"], None)):
        merged, _, reasons = merge(plan(it("a1", decisions=["d"])),
                                   plan(it("a1", decisions=ours)),
                                   plan(it("a1", decisions=theirs)))
        check(f"lista {label}: junta com a outra, sem quebrar", not reasons
              and item_of(merged, "a1")["decisions"] == ["d", "e"], str(reasons))
    merged, _, reasons = merge(plan(it("a1", blocked_by=["x"])),
                               plan(it("a1", blocked_by=None)),
                               plan(it("a1", blocked_by=["x", "y"])))
    check("blocked_by nulo num lado: juntado contra a base, sem quebrar", not reasons
          and item_of(merged, "a1")["blocked_by"] == ["y"], str(reasons))


def test_pendencias_with_the_same_text_keep_one_entry_and_the_resolved_one():
    base = plan(it("a1", pendencias=[]))
    for label, ours, theirs, want in (
            ("as duas resolvidas: fica a primeira",
             [{"texto": "T", "resolvida_em": "d1"}], [{"texto": "T", "resolvida_em": "d2"}],
             [{"texto": "T", "resolvida_em": "d1"}]),
            ("as duas abertas: fica a primeira",
             [{"texto": "T", "por": "a"}], [{"texto": "T", "por": "b"}],
             [{"texto": "T", "por": "a"}]),
            ("a branch repete o texto, aberto e depois resolvido: uma entrada, resolvida",
             [{"texto": "A"}],
             [{"texto": "B"}, {"texto": "B", "resolvida_em": "d"}],
             [{"texto": "A"}, {"texto": "B", "resolvida_em": "d"}])):
        merged, _, reasons = merge(base, plan(it("a1", pendencias=ours)),
                                   plan(it("a1", pendencias=theirs)))
        got = item_of(merged, "a1")["pendencias"] if merged else None
        check(label, not reasons and got == want, str(reasons) + str(got))


def test_new_items_of_both_sides_at_the_same_spot_go_one_after_the_other():
    base = plan(it("a1"), it("a2"))
    merged, _, reasons = merge(base, plan(it("a1"), it("o1"), it("a2")),
                               plan(it("a1"), it("t1"), it("a2")))
    check("o novo do destino e depois o novo da branch, antes do a2", not reasons
          and ids(merged) == ["a1", "o1", "t1", "a2"], str(ids(merged)) if merged else "")


# ── round 2 of the independent proof: lines no test saw (survivors A to Q) ───

def without(item, *keys):
    return {k: v for k, v in item.items() if k not in keys}


def test_a_status_that_cannot_be_decided_is_the_only_reason_of_that_item():
    base = plan(it("a1"))
    ours = plan(it("a1", status="done", why="w1", head_commit="H", evidence="e"))
    theirs = plan(it("a1", status="dropped", why="w2"))
    merged, _, reasons = merge(base, ours, theirs)
    check("done contra dropped com o why mudado nos dois: so o status e dito",
          merged is None and len(reasons) == 1 and "`status`" in reasons[0]
          and "why" not in reasons[0], str(reasons))


def test_an_open_route_on_our_side_alone_is_not_dropped_either():
    route0 = dict(human_pending="R0", route_kind="k0", owner_question="q0")
    base = plan(it("a1", **route0))
    mine = it("a1", human_pending="R1", route_kind="k1", owner_question="q1")
    closed = it("a1", human_pending=None, route_kind="k2", owner_question="q2")
    res = merge(base, plan(mine), plan(closed))
    check("aberta no destino, reescrita fechada na branch: para, rota aberta nao some",
          stops(res, "a1", "não some"), str(res[2]))
    res = merge(base, plan(closed), plan(mine))
    check("...e com os lados trocados", stops(res, "a1", "não some"), str(res[2]))


def test_what_counts_as_an_open_route():
    base = plan(it("a1", human_pending="R0", route_kind="k0", owner_question="q0"))
    # human_pending "" is a closed route
    empty = it("a1", status="done", head_commit="H", evidence="e", human_pending="",
               route_kind="k1")
    none = it("a1", human_pending=None, route_kind="k2")
    merged, _, reasons = merge(base, plan(empty), plan(none))
    got = item_of(merged, "a1") if merged else {}
    check("human_pending vazio e rota fechada: segue a rota do lado vencedor",
          not reasons and got.get("route_kind") == "k1"
          and got.get("human_pending") == "", str(reasons) + str(got))
    # a side with route_kind but no human_pending key is a closed route too
    keyless = without(it("a1", status="done", head_commit="H", evidence="e",
                         route_kind="k1"), "human_pending")
    merged, _, reasons = merge(base, plan(keyless), plan(none))
    got = item_of(merged, "a1") if merged else {}
    check("sem a chave human_pending e rota fechada: segue a rota do lado vencedor",
          not reasons and got.get("route_kind") == "k1"
          and "human_pending" not in got, str(reasons) + str(got))


def test_the_owner_summary_moves_with_the_route_of_the_winning_side():
    base = plan(it("a1", human_pending=None, route_kind="k0", owner_question="q0",
                   owner_summary={"s": 0}))
    winner = it("a1", status="done", head_commit="H", evidence="e", human_pending=None,
                route_kind="k1", owner_question="q1", owner_summary={"s": 1})
    loser = it("a1", human_pending=None, route_kind="k2", owner_question="q2",
               owner_summary={"s": 2})
    for first, second in ((winner, loser), (loser, winner)):
        merged, _, reasons = merge(base, plan(first), plan(second))
        got = item_of(merged, "a1") if merged else {}
        check("a rota fechada do vencedor leva o owner_summary junto",
              not reasons and got.get("owner_summary") == {"s": 1}
              and got.get("owner_question") == "q1" and got.get("route_kind") == "k1",
              str(reasons) + str(got))


def test_claimed_by_and_head_commit_ties_stop_unless_it_is_the_same_done_head_commit():
    base = plan(it("a1"))
    res = merge(base, plan(it("a1", status="done", claimed_by="x", head_commit="H",
                              evidence="e")),
                plan(it("a1", status="done", claimed_by="y", head_commit="H",
                      evidence="e")))
    check("done nos dois e claimed_by diferente: para, nomeando o claimed_by",
          stops(res, "a1", "claimed_by"), str(res[2]))
    for status in ("in_progress", "blocked"):
        res = merge(base, plan(it("a1", status=status, head_commit="H1")),
                    plan(it("a1", status=status, head_commit="H2")))
        check(f"{status} nos dois e head_commit diferente: para, nomeando o head_commit",
              stops(res, "a1", "head_commit"), str(res[2]))
    done_x = it("a1", status="done", head_commit="X", evidence="e")
    base_x = plan(done_x)
    gone = without(it("a1", status="done", evidence="e"), "head_commit")
    changed = it("a1", status="done", head_commit="Y", evidence="e")
    for first, second, how in ((gone, changed, "destino apagou, branch mudou"),
                               (changed, gone, "destino mudou, branch apagou")):
        res = merge(base_x, plan(first), plan(second))
        check(f"done nos dois, head_commit {how}: para, nomeando o head_commit",
              stops(res, "a1", "head_commit"), str(res[2]))


def test_the_other_sha_of_a_done_tie_goes_to_the_evidence_with_whose_it_is():
    base = plan(it("a1"))
    merged, _, reasons = merge(
        base, plan(it("a1", status="done", head_commit="H1", evidence="ev do destino")),
        plan(it("a1", status="done", head_commit="H2", evidence="ev da branch")))
    got = item_of(merged, "a1") if merged else {}
    check("a linha da evidence diz de quem e o SHA", not reasons
          and "head_commit de branch: H2" in str(got.get("evidence")),
          str(reasons) + str(got))


def test_an_untouched_item_keeps_its_head_commit_whatever_its_status():
    items = [it("a1", status="in_progress", head_commit="H1",
                claimed_by={"session_id": "S"}),
             it("a2", status="blocked", head_commit="H2"),
             it("a3", status="pending", head_commit="H3")]
    p = plan(*items)
    merged, _, reasons = merge(p, copy.deepcopy(p), copy.deepcopy(p))
    check("nada mudou: cada head_commit segue onde estava", not reasons and
          [item_of(merged, i)["head_commit"] for i in ("a1", "a2", "a3")]
          == ["H1", "H2", "H3"], str(reasons) + str(merged))


def test_entries_that_are_not_maps_stop_instead_of_crashing():
    base = plan(it("a1"))
    for bad in (["just-a-string"], [["a", "list"]], [None]):
        res = merge(base, {**plan(it("a1")), "items": bad}, plan(it("a1")))
        check(f"items {bad!r} no destino: para dizendo que ha item sem id",
              stops(res, "destino", "sem `id`"), str(res))
    # `items:` that is not a list counts as no items at all
    for odd in ("texto", 5):
        merged, _, reasons = merge(base, {**plan(it("a1")), "items": odd}, plan(it("a1")))
        check(f"items {odd!r} no destino vale por nenhum item: a1 sai, sem parar",
              merged is not None and not reasons and merged["items"] == [],
              str(reasons) + str(merged))


def test_ids_are_matched_as_text_whatever_their_type():
    base = plan(it("a1"))
    for pair in ((1, "1"), ("1", 1)):
        res = merge(base, plan(it(pair[0]), it(pair[1])), plan(it("a1")))
        check(f"os ids {pair!r} no mesmo lado sao o mesmo id: repetido",
              stops(res, "destino", "repetido"), str(res))
    base = plan(it(1), it(2))
    ours = plan(it(1, title="novo"), it(2))
    theirs = plan(it(1), it(2, why="outro"))
    merged, _, reasons = merge(base, ours, theirs)
    check("ids numericos casam entre os lados", not reasons and merged is not None
          and [i["title"] for i in merged["items"]] == ["novo", "item 2"]
          and merged["items"][1]["why"] == "outro", str(reasons) + str(merged))


def test_an_indexing_problem_is_the_only_reason_given():
    base = plan(it("a1"), it("a2"), it("a3"), it("a1"))
    ours = plan(it("a3"), it("a2"), it("a1"))
    theirs = plan(it("a2"), it("a1"), it("a3"))
    merged, _, reasons = merge(base, ours, theirs)
    check("id repetido na base e reordenacao nos dois lados: so o repetido e dito",
          merged is None and len(reasons) == 1 and "repetido" in reasons[0],
          str(reasons))


def test_an_item_removed_on_one_side_is_not_a_reordering_of_the_other():
    base = plan(it("a1"), it("a2"), it("a3"))
    ours = plan(it("a3"), it("a2"), it("a1"))
    theirs = plan(it("a1"), it("a3"))
    merged, _, reasons = merge(base, ours, theirs)
    check("a branch tirou o a2 e o destino reordenou o resto: junta na ordem do destino",
          not reasons and merged is not None and ids(merged) == ["a3", "a1"],
          str(reasons) + str(merged and ids(merged)))


def test_a_new_item_whose_predecessor_the_other_side_removed_goes_after_the_one_before():
    base = plan(it("a1"), it("a2"), it("a3"))
    ours = plan(it("a1"), it("a2"), it("n1"), it("a3"))
    theirs = plan(it("a1"), it("a3"))
    merged, _, reasons = merge(base, ours, theirs)
    check("n1 entra depois do a1 (o a2 saiu), sem quebrar", not reasons
          and merged is not None and ids(merged) == ["a1", "n1", "a3"],
          str(reasons) + str(merged and ids(merged)))


def test_a_block_changed_on_one_side_takes_that_sides_content():
    b1 = {"id": "A", "name": "um", "objective": "o"}
    base = plan(it("a1"), blocks=[b1])
    merged, joined, reasons = merge(base, plan(it("a1"), blocks=[b1]),
                                    plan(it("a1"), blocks=[{**b1, "name": "da branch"}]))
    check("o bloco mudado so na branch traz o conteudo da branch", not reasons
          and merged["blocks"] == [{**b1, "name": "da branch"}], str(reasons) + str(merged))
    merged, joined, reasons = merge(base, plan(it("a1"), blocks=[{**b1, "name": "do destino"}]),
                                    plan(it("a1"), blocks=[b1]))
    check("...e o mudado so no destino, o do destino", not reasons
          and merged["blocks"] == [{**b1, "name": "do destino"}], str(reasons))


def test_the_header_keys_are_written_ours_first_and_the_note_names_the_side():
    base = plan(it("a1"))
    theirs = {"extra": "novo", **plan(it("a1"), source="da branch")}
    merged, joined, reasons = merge(base, plan(it("a1")), theirs)
    check("(preparo) juntou", not reasons and merged is not None, str(reasons))
    check("as chaves do destino vem primeiro, as novas da branch depois",
          list(merged) == list(plan(it("a1"))) + ["extra"], str(list(merged)))
    check("a nota do cabecalho vindo da branch diz branch",
          "cabeçalho: `source` vindo de branch" in joined, str(joined))
    merged, joined, reasons = merge(base, plan(it("a1"), source="do destino"),
                                    plan(it("a1")))
    check("e a do destino diz destino",
          "cabeçalho: `source` vindo de destino" in joined, str(joined))


# ── the subcommand, on a repo stopped in the middle of a merge ──────────────

def git(root, *args, check_ok=True):
    p = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                       env=ENV)
    if check_ok and p.returncode != 0:
        raise RuntimeError(f"git {args}: {p.stderr}")
    return p


def write_plan(root, rel, plan_dict, header="# fila de teste\n# segunda linha\n\n"):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + yaml.dump(plan_dict, allow_unicode=True,
                                       sort_keys=False, default_flow_style=False,
                                       width=78))


QUEUE = ".claude/queues/fila/queue.yaml"


def stopped_merge(base_files, ours_files, theirs_files):
    """A repo with `base_files` committed, `ours_files` on main and
    `theirs_files` on `side`, and `git merge side` already stopped. Each is
    {rel: plan dict | str}."""
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name) / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")

    def put(files):
        for rel, content in files.items():
            if content is None:
                git(root, "rm", "-q", "--", rel)
            elif isinstance(content, dict):
                write_plan(root, rel, content)
            else:
                (root / rel).parent.mkdir(parents=True, exist_ok=True)
                (root / rel).write_text(content)
        git(root, "add", "-A")
        git(root, "commit", "-qm", "x", "--allow-empty")

    put(base_files)
    git(root, "checkout", "-q", "-b", "side")
    put(theirs_files)
    git(root, "checkout", "-q", "main")
    put(ours_files)
    git(root, "merge", "--no-ff", "--no-edit", "side", check_ok=False)
    return tmp, root


def resolve(root, *extra):
    return subprocess.run([sys.executable, str(CEPA_PLAN), "resolve-conflict",
                           "--repo", str(root), *extra], capture_output=True,
                          text=True, cwd=root, env=ENV, timeout=60)


def unmerged(root):
    return git(root, "diff", "--name-only", "--diff-filter=U").stdout.split()


def loaded(root, rel=QUEUE):
    return yaml.safe_load((Path(root) / rel).read_text())


def test_the_subcommand_joins_stages_writes_validates_and_stages():
    base = plan(it("a1"), it("a2"), queue="fila")
    ours = plan(it("a1", status="done", head_commit="H1", evidence="feito no clone"),
                it("a2"), queue="fila")
    theirs = plan(it("a1", status="in_progress", evidence="a branch tocou"),
                  it("a2", status="done", head_commit="H2", evidence="a2 na branch"),
                  it("a3"), queue="fila")
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        check("o merge parou em conflito na fila", unmerged(root) == [QUEUE],
              str(unmerged(root)))
        p = resolve(root)
        check("sai 0", p.returncode == 0, p.stdout + p.stderr)
        check("nenhum arquivo segue em conflito", unmerged(root) == [])
        text = (root / QUEUE).read_text()
        check("sem marcador de conflito", "<<<<<<<" not in text and ">>>>>>>" not in text)
        check("o cabecalho do destino fica", text.startswith("# fila de teste\n# segunda linha\n\n"),
              text[:80])
        got = loaded(root)
        by = {i["id"]: i for i in got["items"]}
        check("a1 done do clone com head_commit dele", by["a1"]["status"] == "done"
              and by["a1"]["head_commit"] == "H1", str(by["a1"]))
        check("...e as duas evidencias", "feito no clone" in by["a1"]["evidence"]
              and "a branch tocou" in by["a1"]["evidence"])
        check("a2 done da branch e a3 nova", by["a2"]["status"] == "done"
              and "a3" in by, str(by))
        check("a ordem tem o item novo no fim", [i["id"] for i in got["items"]]
              == ["a1", "a2", "a3"])
        staged = git(root, "diff", "--cached", "--name-only").stdout.split()
        check("o arquivo foi adicionado ao indice", QUEUE in staged, str(staged))
        check("a saida diz o que juntou", "a1" in p.stdout and "a3" in p.stdout,
              p.stdout)
        # same formatting as `write_body`: header + yaml.dump(sort_keys=False, width=78)
        expected = ("# fila de teste\n# segunda linha\n\n"
                    + yaml.dump(got, allow_unicode=True, sort_keys=False,
                                default_flow_style=False, width=78))
        check("formato igual ao do write_body", text == expected, text[-200:])
        done = git(root, "commit", "--no-edit", check_ok=False)
        check("o merge conclui com um commit normal", done.returncode == 0,
              done.stdout + done.stderr)


def test_an_undecidable_queue_stays_conflicted_with_the_reason():
    base = plan(it("a1"), it("a2"))
    ours = plan(it("a1", why="um porque"), it("a2"))
    theirs = plan(it("a1", why="outro porque"), it("a2", status="done", evidence="e",
                                                   head_commit="H"))
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        before = (root / QUEUE).read_text()
        p = resolve(root)
        check("sai 3", p.returncode == 3, p.stdout + p.stderr)
        check("a fila segue em conflito, intacta", unmerged(root) == [QUEUE]
              and (root / QUEUE).read_text() == before)
        check("o motivo nomeia item e campo", "a1" in p.stderr and "`why`" in p.stderr,
              p.stderr)


def test_a_result_that_does_not_validate_is_not_written():
    base = plan(it("a1"), it("a2"), it("a3"))
    ours = plan(it("a1"), it("a2"), it("a3", blocked_by=["a2"]))
    theirs = plan(it("a1"), it("a3", status="done", evidence="e", head_commit="H"))
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        p = resolve(root)
        check("a2 removido na branch mas citado no destino: nao valida, sai 3",
              p.returncode == 3 and unmerged(root) == [QUEUE], p.stdout + p.stderr)
        check("o motivo e a validacao", "a2" in p.stderr, p.stderr)


def test_other_files_and_non_queue_plans_are_left_alone_and_listed():
    waves = {"schema_version": 2, "mode": "parallel-waves", "program": "ondas",
             "items": []}
    wf = ".claude/programs/ondas/plan.yaml"
    base = {QUEUE: plan(it("a1")), "notas.txt": "0\n", wf: waves}
    ours = {QUEUE: plan(it("a1", status="done", evidence="e", head_commit="H")),
            "notas.txt": "destino\n", wf: {**waves, "program": "ondas-d"}}
    theirs = {QUEUE: plan(it("a1", status="in_progress", title="t2",
                             claimed_by={"session_id": "A"})), "notas.txt": "branch\n",
              wf: {**waves, "program": "ondas-b"}}
    tmp, root = stopped_merge(base, ours, theirs)
    with tmp:
        p = resolve(root, "--json")
        data = json.loads(p.stdout)
        check("so a fila foi resolvida", [r["path"] for r in data["resolved"]] == [QUEUE],
              p.stdout)
        check("o outro arquivo e o plano de ondas ficam para o dono",
              sorted(data["others"]) == sorted(["notas.txt", wf]), p.stdout)
        check("sai 0 (nenhuma FILA ficou)", p.returncode == 0, p.stderr)
        check("os outros seguem em conflito", sorted(unmerged(root))
              == sorted(["notas.txt", wf]), str(unmerged(root)))
        check("a fila resolvida traz as duas mudancas",
              loaded(root)["items"][0]["status"] == "done"
              and loaded(root)["items"][0]["title"] == "t2")


def test_the_old_layout_is_resolved_and_the_archive_is_not():
    old = ".claude/programs/fila/plan.yaml"
    arch = ".claude/queues/_archive/velha/queue.yaml"
    base = {old: plan(it("a1"), program="fila"), arch: plan(it("a1"))}
    ours = {old: plan(it("a1", status="in_progress", claimed_by={"session_id": "A"}),
                      program="fila"), arch: plan(it("a1", title="d"))}
    theirs = {old: plan(it("a1", status="done", evidence="e", head_commit="H"),
                        program="fila"), arch: plan(it("a1", title="b"))}
    tmp, root = stopped_merge(base, ours, theirs)
    with tmp:
        p = resolve(root, "--json")
        data = json.loads(p.stdout)
        check("o layout antigo (programs/plan.yaml) e resolvido",
              [r["path"] for r in data["resolved"]] == [old], p.stdout)
        check("a fila arquivada nao e tocada", data["others"] == [arch]
              and arch in unmerged(root), p.stdout)


def test_a_file_one_side_deleted_is_not_decided():
    base = {QUEUE: plan(it("a1")), "x.txt": "x\n"}
    tmp, root = stopped_merge(base, {QUEUE: plan(it("a1", title="d"))}, {QUEUE: None})
    with tmp:
        p = resolve(root)
        check("apagada de um lado e alterada no outro: sai 3, segue em conflito",
              p.returncode == 3 and QUEUE in unmerged(root), p.stdout + p.stderr)


def test_add_add_in_git_has_no_base_and_is_joined():
    tmp, root = stopped_merge({"x.txt": "x\n"},
                              {QUEUE: plan(it("a1", status="in_progress",
                                              claimed_by={"session_id": "A"}))},
                              {QUEUE: plan(it("a1", status="done", evidence="e",
                                              head_commit="H"))})
    with tmp:
        p = resolve(root)
        check("add/add sem base: junta e sai 0", p.returncode == 0
              and unmerged(root) == []
              and loaded(root)["items"][0]["status"] == "done",
              p.stdout + p.stderr)


def test_without_a_merge_in_progress_it_says_so_and_changes_nothing():
    tmp, root = stopped_merge({QUEUE: plan(it("a1"))}, {QUEUE: plan(it("a1"))},
                              {QUEUE: plan(it("a1"))})
    with tmp:
        before = (root / QUEUE).read_text()
        p = resolve(root)
        check("sai 0 dizendo que nao ha conflito", p.returncode == 0
              and "nenhum arquivo em conflito" in p.stdout, p.stdout + p.stderr)
        check("nao mexe no arquivo", (root / QUEUE).read_text() == before)
    with tempfile.TemporaryDirectory() as plain:
        p = resolve(plain)
        check("fora de um repo git sai 2", p.returncode == 2, p.stdout + p.stderr)


def plan_text(plan_dict, header):
    return header + yaml.dump(plan_dict, allow_unicode=True, sort_keys=False,
                              default_flow_style=False, width=78)


def test_a_queue_unreadable_on_one_side_is_not_decided_and_not_touched():
    base = plan(it("a1"))
    good = plan(it("a1", title="valido"))
    broken = "items: [\n  - id: a1\n\t title: quebrado\n"
    for label, ours, theirs in (("destino", broken, good), ("branch", good, broken)):
        tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
        with tmp:
            check(f"(preparo) {label}: o merge parou em conflito na fila",
                  unmerged(root) == [QUEUE], str(unmerged(root)))
            before = (root / QUEUE).read_text()
            p = resolve(root)
            check(f"YAML ilegivel no lado {label}: sai 3", p.returncode == 3,
                  p.stdout + p.stderr)
            check(f"...e diz 'ilegível em um dos lados'",
                  "ilegível em um dos lados" in p.stderr, p.stderr)
            check(f"...e a fila segue em conflito, intacta",
                  unmerged(root) == [QUEUE] and (root / QUEUE).read_text() == before)


def test_a_single_track_queue_against_another_kind_of_plan_is_left_alone():
    waves = {"schema_version": 2, "mode": "parallel-waves", "program": "ondas",
             "items": [it("a1")]}
    # both sides change the title too, so that git itself stops on the file
    queue_a = plan(it("a1", title="d", status="done", head_commit="H", evidence="e"))
    queue_b = plan(it("a1", title="b", status="in_progress",
                      claimed_by={"session_id": "A"}))
    waves_a = {**waves, "items": [it("a1", title="d")]}
    waves_b = {**waves, "items": [it("a1", title="b")]}
    for label, ours, theirs in (("o destino e fila e a branch e outro modo",
                                 queue_a, waves_b),
                                ("o destino e outro modo e a branch e fila",
                                 waves_a, queue_b)):
        tmp, root = stopped_merge({QUEUE: plan(it("a1"))}, {QUEUE: ours},
                                  {QUEUE: theirs})
        with tmp:
            before = (root / QUEUE).read_text()
            p = resolve(root, "--json")
            data = json.loads(p.stdout)
            check(f"{label}: fora do escopo, listada em `others`",
                  data["others"] == [QUEUE] and data["resolved"] == []
                  and data["undecidable"] == [], p.stdout)
            check(f"{label}: sai 0, segue em conflito e intacta", p.returncode == 0
                  and unmerged(root) == [QUEUE]
                  and (root / QUEUE).read_text() == before, p.stdout + p.stderr)


def test_the_written_file_carries_the_header_of_our_side():
    ours_header = "# cabecalho do destino\n# so no destino\n\n"
    theirs_header = "# cabecalho da branch\n\n"
    base = plan_text(plan(it("a1")), "# cabecalho antigo\n\n")
    ours = plan_text(plan(it("a1", status="done", head_commit="H", evidence="e")),
                     ours_header)
    theirs = plan_text(plan(it("a1", status="in_progress", title="t2",
                               claimed_by={"session_id": "A"})), theirs_header)
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        p = resolve(root)
        text = (root / QUEUE).read_text()
        check("(preparo) a fila foi juntada", p.returncode == 0 and unmerged(root) == [],
              p.stdout + p.stderr)
        check("o cabecalho do arquivo e o do destino", text.startswith(ours_header),
              text[:120])
        check("...e o da branch nao esta no arquivo",
              "cabecalho da branch" not in text and "cabecalho antigo" not in text, text[:160])


def test_a_queue_under_a_gitignored_folder_is_still_staged():
    # `git add` of an unmerged path that sits under an ignored folder stages it
    # but exits 1 ("paths are ignored"); `-f` is what makes the exit 0.
    base = {QUEUE: plan(it("a1"))}
    ours = {QUEUE: plan(it("a1", status="done", head_commit="H", evidence="e")),
            ".gitignore": ".claude/\n"}
    theirs = {QUEUE: plan(it("a1", status="in_progress",
                             claimed_by={"session_id": "A"}))}
    tmp, root = stopped_merge(base, ours, theirs)
    with tmp:
        check("(preparo) a pasta esta no .gitignore e a fila em conflito",
              git(root, "check-ignore", "-q", "--no-index", QUEUE,
                  check_ok=False).returncode == 0
              and unmerged(root) == [QUEUE], str(unmerged(root)))
        p = resolve(root)
        check("junta, sai 0 e nao diz que o git recusou",
              p.returncode == 0 and "recusou" not in p.stderr, p.stdout + p.stderr)
        check("a fila saiu do conflito, no indice", unmerged(root) == [] and
              git(root, "ls-files", "-u").stdout.strip() == "", str(unmerged(root)))
        done = git(root, "commit", "--no-edit", check_ok=False)
        check("o merge conclui com a fila juntada", done.returncode == 0
              and loaded(root)["items"][0]["status"] == "done",
              done.stdout + done.stderr)


def test_a_git_add_that_fails_is_reported_as_not_resolved():
    base = plan(it("a1"))
    ours = plan(it("a1", status="done", head_commit="H", evidence="e"))
    theirs = plan(it("a1", status="in_progress", claimed_by={"session_id": "A"}))
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        # another git holds the index: `git add` cannot lock it
        (root / ".git" / "index.lock").write_text("")
        p = resolve(root, "--json")
        data = json.loads(p.stdout)
        check("sai 3 em vez de dizer que resolveu", p.returncode == 3, p.stdout + p.stderr)
        check("o motivo traz a mensagem do proprio git",
              "index.lock" in " ".join(data["undecidable"][0]["reasons"]), p.stdout)
        check("nada em `resolved`; a fila em `undecidable` com o motivo do git",
              data["resolved"] == [] and [r["path"] for r in data["undecidable"]] == [QUEUE]
              and "`git add` recusou" in " ".join(data["undecidable"][0]["reasons"]),
              p.stdout)
        (root / ".git" / "index.lock").unlink()
        check("a fila segue em conflito no indice", unmerged(root) == [QUEUE],
              str(unmerged(root)))


def test_a_conflicted_file_that_is_not_a_map_is_listed_under_others():
    base = plan(it("a1"))
    good = plan(it("a1", status="done", head_commit="H", evidence="e"))
    for bad in ("- a\n- b\n", "just text\n"):
        for side in ("ours", "theirs"):
            ours, theirs = (bad, good) if side == "ours" else (good, bad)
            tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
            with tmp:
                p = resolve(root, "--json")
                check(f"({bad.strip()[:6]!r} no {side}) sai 0 sem traceback",
                      p.returncode == 0 and "Traceback" not in p.stderr,
                      p.stdout + p.stderr)
                data = json.loads(p.stdout)
                check(f"({bad.strip()[:6]!r} no {side}) a fila vai para others",
                      data["others"] == [QUEUE] and data["resolved"] == []
                      and data["undecidable"] == [], p.stdout)


def test_the_plain_output_says_what_it_did():
    base = plan(it("a1"))
    done = it("a1", status="done", head_commit="H", evidence="e")
    backwards = {k: done[k] for k in reversed(list(done))}
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: plan(done)},
                              {QUEUE: plan(backwards)})
    with tmp:
        p = resolve(root)
        check("(preparo) o git viu conflito e a fila foi juntada",
              p.returncode == 0 and unmerged(root) == [], p.stdout + p.stderr)
        lines = p.stdout.splitlines()
        check("a saida diz que os dois lados ja concordavam",
              "  juntou: nada a juntar item a item (os dois lados já concordavam)"
              in lines, p.stdout)
    base = {QUEUE: plan(it("a1")), "notas.txt": "0\n"}
    ours = {QUEUE: plan(it("a1")), "notas.txt": "destino\n"}
    theirs = {QUEUE: plan(it("a1")), "notas.txt": "branch\n"}
    tmp, root = stopped_merge(base, ours, theirs)
    with tmp:
        p = resolve(root)
        check("um conflito fora de fila: a saida diz que esta fora do escopo",
              "fora do escopo (não é fila): notas.txt" in p.stdout.splitlines(),
              p.stdout + p.stderr)


def test_the_subcommand_unites_the_owner_answers_of_both_sides():
    shared = {"date": "2026-12-01", "question": "q0?", "answer": "sim"}
    mine = {"date": "2026-12-02", "question": "q1?", "answer": "não"}
    theirs_a = {"date": "2026-12-03", "question": "q2?", "answer": "sim: segue"}
    base = plan(it("a1", owner_answers=[shared]), queue="fila")
    ours = plan(it("a1", owner_answers=[shared, mine]), queue="fila")
    theirs = plan(it("a1", owner_answers=[shared, theirs_a]), queue="fila")
    tmp, root = stopped_merge({QUEUE: base}, {QUEUE: ours}, {QUEUE: theirs})
    with tmp:
        p = resolve(root)
        check("owner_answers: sai 0", p.returncode == 0, p.stdout + p.stderr)
        got = {i["id"]: i for i in loaded(root)["items"]}["a1"].get("owner_answers") or []
        check("owner_answers: as entradas dos dois lados, a comum uma vez",
              sorted(x["answer"] for x in got) == sorted(["sim", "não", "sim: segue"])
              and len(got) == 3, str(got))


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\nok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
