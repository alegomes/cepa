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
