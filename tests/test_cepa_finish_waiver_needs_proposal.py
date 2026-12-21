#!/usr/bin/env python3
"""`cepa-queue finish` refuses to OPEN a route that asks the owner for a proof
waiver when no waiver proposal is tied to the item.

Origin (BACKLOG.md, fb-20261204-5): item DF-4 was closed `blocked` asking for a
proof waiver with no proposal in `.claude/waivers`. The owner's "sim" converted
nothing (`answer` converts proposals only), the item went back to `pending`, and
the next round paid to write the proposal and ask again.

Rule: a route whose text or question asks for a waiver needs a file with
`status: proposta` and the same `fila` + `item`. Another item, another queue or
an already decided waiver does not count. A refusal exits 2 and writes nothing.

Run with `python3 tests/test_cepa_finish_waiver_needs_proposal.py` (or the
runner). Subprocess against the real CLI in temporary git repos.
"""

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "board-flow" / "bin"))
from test_cepa_plan_finish_route import (  # noqa: E402
    check, FAILURES, make_repo, queue_file, item_a, run)
import waivers  # noqa: E402
import yaml  # noqa: E402

SCOPE = "PlugSignAdapter"
WAIVER_ROUTE = f"Aceitar ou recusar a dispensa de {SCOPE} (teste-cego)"
WAIVER_Q = f"Aceito a dispensa de {SCOPE} por prova interna? Recomendo sim."
PLAIN_ROUTE = "falta o acesso"
PLAIN_Q = "O acesso ao servidor já existe? Recomendo sim."
EXTRA = ["--route-kind", "open-question", "--if-yes", "o item volta para a fila",
         "--if-no", "o item continua parado", "--if-no-item", "nenhum"]


HUMAN = {"blocked": ["--blocker", "o fornecedor não é alcançável",
                     "--asked", "provar o adapter", "--ready", "o resto do código"],
         "done": ["--if-yes-item", "nenhum"], "pending": []}


def finish(d, status, route, question):
    return run(d, "finish", "fila", "A", "--status", status, "--human-pending",
               route, "--question", question, "--evidence", "x", "--repo", ".",
               *EXTRA, *HUMAN[status])


def propose(d, queue="fila", item="A"):
    before = os.environ.get("CEPA_RUN")
    os.environ["CEPA_RUN"] = "1"
    try:
        return Path(waivers.write(str(d), "teste-cego", SCOPE, "fornecedor fora de alcance",
                                  "alegomes", "quando o adapter mudar",
                                  queue=queue, item=item))
    finally:
        if before is None:
            os.environ.pop("CEPA_RUN")
        else:
            os.environ["CEPA_RUN"] = before


def test_waiver_route_without_proposal_is_refused():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending", "done"):
            d = make_repo(base, f"n-{status}")
            before = queue_file(d).read_bytes()
            r = finish(d, status, WAIVER_ROUTE, WAIVER_Q)
            check(f"{status}: sai com 2", r.returncode == 2, f"{r.returncode} {r.stdout} {r.stderr}")
            check(f"{status}: manda gravar a proposta", "waivers.write" in r.stderr, r.stderr)
            check(f"{status}: fila intacta", queue_file(d).read_bytes() == before)


def test_waiver_only_in_question_is_also_detected():
    with tempfile.TemporaryDirectory() as base:
        d = make_repo(base, "q")
        r = finish(d, "blocked", "decisão sobre a prova", WAIVER_Q)
        check("pergunta de dispensa sem proposta: recusa", r.returncode == 2, r.stderr)


def test_waiver_route_with_proposal_is_accepted():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending"):
            d = make_repo(base, f"p-{status}")
            propose(d)
            r = finish(d, status, WAIVER_ROUTE, WAIVER_Q)
            check(f"{status}: com proposta, sai com 0", r.returncode == 0, r.stderr)
            check(f"{status}: rota gravada", item_a(d).get("human_pending") == WAIVER_ROUTE)


def test_route_that_is_not_a_waiver_is_accepted():
    with tempfile.TemporaryDirectory() as base:
        d = make_repo(base, "plain")
        r = finish(d, "blocked", PLAIN_ROUTE, PLAIN_Q)
        check("rota comum sem proposta: sai com 0", r.returncode == 0, r.stderr)


def test_proposal_of_another_item_or_queue_does_not_count():
    with tempfile.TemporaryDirectory() as base:
        d = make_repo(base, "other-item")
        propose(d, item="B")
        before = queue_file(d).read_bytes()
        r = finish(d, "blocked", WAIVER_ROUTE, WAIVER_Q)
        check("proposta de outro item: recusa", r.returncode == 2, r.stderr)
        check("proposta de outro item: fila intacta", queue_file(d).read_bytes() == before)
        d = make_repo(base, "other-queue")
        propose(d, queue="outra")
        r = finish(d, "blocked", WAIVER_ROUTE, WAIVER_Q)
        check("proposta de outra fila: recusa", r.returncode == 2, r.stderr)


def test_already_decided_waiver_does_not_count():
    with tempfile.TemporaryDirectory() as base:
        d = make_repo(base, "decided")
        path = propose(d)
        data = yaml.safe_load(path.read_text())
        data["status"] = "recusada"
        path.write_text(yaml.safe_dump(data, allow_unicode=True))
        r = finish(d, "blocked", WAIVER_ROUTE, WAIVER_Q)
        check("dispensa já decidida: recusa", r.returncode == 2, r.stderr)


def finish_q_only(d, status, question, route=None):
    """`finish` with a --question and NO --human-pending (the bug's own shape)."""
    extra = ["--if-yes", "o item volta", "--if-no", "o item fica parado"]
    return run(d, "finish", "fila", "A", "--status", status, "--question", question,
               "--evidence", "x", "--repo", ".", *extra, *HUMAN[status if status != "done" else "pending"])


def test_waiver_asked_by_question_alone_is_refused():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending"):
            d = make_repo(base, f"qa-{status}")
            before = queue_file(d).read_bytes()
            r = finish_q_only(d, status, WAIVER_Q)
            check(f"{status} sem --human-pending: sai com 2", r.returncode == 2,
                  f"{r.returncode} {r.stdout} {r.stderr}")
            check(f"{status} sem --human-pending: manda gravar a proposta",
                  "waivers.write" in r.stderr, r.stderr)
            check(f"{status} sem --human-pending: fila intacta",
                  queue_file(d).read_bytes() == before)


def test_waiver_asked_by_question_alone_with_proposal_is_accepted():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending"):
            d = make_repo(base, f"qp-{status}")
            propose(d)
            r = finish_q_only(d, status, WAIVER_Q)
            check(f"{status} sem --human-pending, com proposta: sai com 0",
                  r.returncode == 0, r.stderr)


def test_plain_question_without_route_is_accepted():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending"):
            d = make_repo(base, f"qn-{status}")
            r = finish_q_only(d, status, PLAIN_Q)
            check(f"{status}: pergunta comum sem rota: sai com 0", r.returncode == 0, r.stderr)


def test_verb_dispensa_is_not_a_waiver():
    with tempfile.TemporaryDirectory() as base:
        d = make_repo(base, "verb")
        r = finish(d, "blocked", "o item dispensa da fila a revisão",
                   "Isso dispensa de rodar o teste cego? Recomendo sim.")
        check("verbo 'dispensa' sem proposta: sai com 0", r.returncode == 0, r.stderr)
        d = make_repo(base, "verb-q")
        r = finish_q_only(d, "blocked", "O item dispensa da fila a etapa de revisão? Recomendo sim.")
        check("verbo 'dispensa' só na pergunta: sai com 0", r.returncode == 0, r.stderr)


# One wording per token of WAIVER_ROUTE_RE: deleting any single alternative,
# article, verb, character class or anchor turns at least one case red.
MUST_REFUSE = [
    # the wordings the first gate found passing with no proposal
    "Dispensa de prova para PlugSignAdapter? Recomendo sim.",
    "Aceito dispensa de prova? Recomendo sim.",
    "Valida as dispensas de PlugSignAdapter? Recomendo sim.",
    "Posso dispensar a prova? Recomendo sim.",
    "Vamos waive o teste cego? Recomendo sim.",
    # determiners before "dispensa"
    "Valida a dispensa de PlugSignAdapter? Recomendo sim.",
    "Valida uma dispensa de PlugSignAdapter? Recomendo sim.",
    "Falta decidir da dispensa de PlugSignAdapter? Recomendo sim.",
    "Falta decidir na dispensa de PlugSignAdapter? Recomendo sim.",
    "Valida pela dispensa de PlugSignAdapter? Recomendo sim.",
    "Valida sua dispensa de PlugSignAdapter? Recomendo sim.",
    "Valida essa dispensa de PlugSignAdapter? Recomendo sim.",
    "Valida esta dispensa de PlugSignAdapter? Recomendo sim.",
    "Falta decidir dessa dispensa de PlugSignAdapter? Recomendo sim.",
    "Falta decidir desta dispensa de PlugSignAdapter? Recomendo sim.",
    # verbs of asking/accepting followed by the bare noun
    "Aceito dispensa de PlugSignAdapter? Recomendo sim.",
    "Recuso dispensa de PlugSignAdapter? Recomendo sim.",
    "Pedimos dispensa de PlugSignAdapter? Recomendo sim.",
    "Concedo dispensa de PlugSignAdapter? Recomendo sim.",
    "Aceito dispensas de PlugSignAdapter? Recomendo sim.",
    # "dispensa de/da/das prova(s)"
    "Dispensa da prova de PlugSignAdapter? Recomendo sim.",
    "Dispensa das provas de PlugSignAdapter? Recomendo sim.",
    "Dispensa de provas de PlugSignAdapter? Recomendo sim.",
    "Dispensas de prova de PlugSignAdapter? Recomendo sim.",
    # "dispensar (a|as) prova(s)"
    "Posso dispensar prova? Recomendo sim.",
    "Posso dispensar as provas? Recomendo sim.",
    # two spaces (on purpose) pin `\s+` (a run of whitespace) at each position of the regex
    "Valida a  dispensa de PlugSignAdapter? Recomendo sim.",
    "Aceito  dispensa de PlugSignAdapter? Recomendo sim.",
    "Dispensa  de prova de PlugSignAdapter? Recomendo sim.",
    "Dispensa de  prova de PlugSignAdapter? Recomendo sim.",
    "Posso dispensar  prova? Recomendo sim.",
    "Posso dispensar a  prova? Recomendo sim.",
    # English
    "Do we need a waiver? Recomendo sim.",
    "Is the waiver ok? Recomendo sim.",
    "Two waivers pending? Recomendo sim.",
    "Waived already? Recomendo sim.",
    "He waives it? Recomendo sim.",
    # upper case
    "A DISPENSA DE PLUGSIGNADAPTER? RECOMENDO SIM.",
    "WAIVER? RECOMENDO SIM.",
]
MUST_ACCEPT = [
    "Isso dispensa de rodar o teste cego? Recomendo sim.",
    "O item dispensa da fila a etapa de revisão? Recomendo sim.",
    "Vale para dispensa de revisão? Recomendo sim.",
    "O item passou a dispensar a revisão? Recomendo sim.",
    PLAIN_Q,
]


def test_table_must_refuse_without_proposal():
    with tempfile.TemporaryDirectory() as base:
        for i, text in enumerate(MUST_REFUSE):
            d = make_repo(base, f"r{i}")
            before = queue_file(d).read_bytes()
            r = finish(d, "blocked", PLAIN_ROUTE, text)
            check(f"recusa [{text[:40]}]", r.returncode == 2 and "waivers.write" in r.stderr,
                  f"{r.returncode} {r.stderr}")
            check(f"fila intacta [{text[:40]}]", queue_file(d).read_bytes() == before)


def test_table_must_accept_without_proposal():
    with tempfile.TemporaryDirectory() as base:
        for i, text in enumerate(MUST_ACCEPT):
            d = make_repo(base, f"a{i}")
            r = finish(d, "blocked", PLAIN_ROUTE, text)
            check(f"aceita [{text[:40]}]", r.returncode == 0, f"{r.returncode} {r.stderr}")


def test_only_the_route_asks_for_the_waiver():
    with tempfile.TemporaryDirectory() as base:
        for status in ("blocked", "pending"):
            d = make_repo(base, f"ro-{status}")
            before = queue_file(d).read_bytes()
            r = finish(d, status, WAIVER_ROUTE, PLAIN_Q)
            check(f"{status}: só a rota pede: sai com 2", r.returncode == 2, f"{r.returncode} {r.stderr}")
            check(f"{status}: só a rota pede: fila intacta", queue_file(d).read_bytes() == before)


def main():
    print("cepa-queue finish: rota de dispensa exige proposta gravada\n")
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
