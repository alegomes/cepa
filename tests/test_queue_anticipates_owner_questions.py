#!/usr/bin/env python3
"""BACKLOG "A escrita da fila não antecipa as perguntas que o run vai fazer ao dono"
(fb-20261208-6, item fila-antecipa-perguntas).

Run with `tests/run-all.sh queue_anticipates`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess on a temp git repo.

A NEW open item whose title opens with a decision word ("Decidir o destino
de...") is refused by `write` and `add`, exit 2, nothing written, unless it
carries:

  - the owner's ANSWER (`owner_answers` with an `answer`), or
  - the CLOSED QUESTION, the shape `finish --human-pending` records for an
    `open-question` route, so `batch` defers it as `human_pending`.

Not refused: a title that only mentions "decisão" mid-sentence, and an item
already on disk (grandfathered: rewrites of today's queues keep working).
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []

DECISION_TITLE = "Decidir o destino do openapi.yaml escrito à mão"
MID_TITLE = "O run pergunta ao dono o que é decisão"
QUESTION = ("Mantenho a descrição da API escrita à mão e deixo de gerá-la? "
            "Recomendo sim: o gerado perde 19 regras que só existem à mão.")


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args):
    e = {k: v for k, v in os.environ.items()
         if k not in ("NO_COLOR", "CEPA_COLOR")}
    e["NO_COLOR"] = "1"
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd), env=e)


def git_repo(base, given_name):
    d = Path(base) / given_name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def qpath(d):
    return d / ".claude" / "queues" / "fila" / "queue.yaml"


def load(d):
    return yaml.safe_load(qpath(d).read_text(encoding="utf-8"))


def item(ident, title, **extra):
    it = {"id": ident, "title": title, "why": f"porque {ident}",
          "status": "pending", "blocked_by": [], "human_pending": None}
    it.update(extra)
    return it


def answered(ident, title=DECISION_TITLE):
    return item(ident, title, owner_answers=[
        {"date": "2026-12-21", "question": QUESTION, "answer": "sim"}])


def asked(ident, title=DECISION_TITLE):
    return item(ident, title,
                human_pending="Decisão do dono: manter ou gerar a descrição da API",
                route_kind="open-question", owner_question=QUESTION,
                owner_summary={
                    "se_sim": "o arquivo escrito à mão fica e o gerador sai da fila",
                    "se_nao": "o arquivo passa a ser gerado e o escrito à mão sai"})


def write(d, items, *extra, name="itens.json"):
    p = d / name
    p.write_text(json.dumps(items), encoding="utf-8")
    return run(d, "write", "fila", "--items", str(p), "--source", "teste",
               "--when", "2026-12-21", "--repo", ".",
               "--on-missing", "keep", *extra)


def disk(d):
    return qpath(d).read_text(encoding="utf-8") if qpath(d).exists() else None


def test_refused_without_answer_or_question(base):
    d = git_repo(base, "recusa")
    r = write(d, [item("a", "Fazer a coisa"), item("b", DECISION_TITLE)])
    check("sem resposta e sem pergunta: exit 2", r.returncode == 2, r.stdout + r.stderr)
    check("sem resposta e sem pergunta: nada gravado", disk(d) is None)
    check("recusa nomeia o item", "b" in r.stderr and "openapi.yaml" in r.stderr,
          r.stderr)
    check("recusa diz as duas saídas",
          "owner_answers" in r.stderr and "open-question" in r.stderr, r.stderr)
    check("item comum não é citado", "item a " not in r.stderr, r.stderr)
    r_en = write(d, [item("c", "Choose the storage backend")])
    check("título em inglês também é recusado", r_en.returncode == 2, r_en.stderr)
    r_def = write(d, [item("c", "Definir se o export sai em PDF")])
    check("'Definir se' é recusado", r_def.returncode == 2, r_def.stderr)


def test_accepted_with_answer(base):
    d = git_repo(base, "resposta")
    r = write(d, [answered("b")])
    check("com a resposta: exit 0", r.returncode == 0, r.stderr)
    got = (load(d)["items"] or [{}])[0]
    check("com a resposta: owner_answers chega ao disco",
          (got.get("owner_answers") or [{}])[0].get("answer") == "sim", got)
    v = run(d, "validate", "fila", "--repo", ".")
    check("com a resposta: validate sai 0", v.returncode == 0, v.stdout + v.stderr)
    empty = item("c", DECISION_TITLE, owner_answers=[{"answer": "  "}])
    r2 = write(d, [empty], name="vazia.json")
    check("resposta em branco não conta", r2.returncode == 2, r2.stderr)


def test_accepted_with_question_and_batch_defers(base):
    d = git_repo(base, "pergunta")
    r = write(d, [item("a", "Fazer a coisa"), asked("b")])
    check("com a pergunta: exit 0", r.returncode == 0, r.stderr)
    got = {str(i["id"]): i for i in load(d)["items"]}["b"]
    check("com a pergunta: campos chegam ao disco",
          got.get("route_kind") == "open-question"
          and got.get("owner_question") == QUESTION
          and (got.get("owner_summary") or {}).get("se_sim")
          and got.get("human_pending"), got)
    b = run(d, "batch", "fila", "--json", "--repo", ".")
    check("batch: exit 0", b.returncode == 0, b.stderr)
    try:
        report = json.loads(b.stdout)
    except ValueError:
        report = {}
    deferred = {str(x.get("id")): x for x in report.get("deferred") or []}
    check("batch adia o item com motivo human_pending",
          "b" in deferred and "human_pending" in str(deferred["b"].get("reason")),
          report.get("deferred"))
    check("batch carrega a pergunta fechada",
          QUESTION in json.dumps(deferred.get("b", {}), ensure_ascii=False),
          deferred.get("b"))
    check("batch roda o item comum",
          [str(x.get("id")) for x in report.get("batch") or []] == ["a"],
          report.get("batch"))
    # question without `?`, or without both effects: not a closed question
    bad = asked("c")
    bad["owner_question"] = "Mantenho o arquivo escrito à mão"
    r2 = write(d, [bad], name="sem-interrogacao.json")
    check("pergunta sem `?` é recusada", r2.returncode == 2, r2.stderr)
    bad2 = asked("c")
    del bad2["owner_summary"]["se_nao"]
    r3 = write(d, [bad2], name="sem-senao.json")
    check("pergunta sem o efeito do não é recusada", r3.returncode == 2, r3.stderr)
    bad3 = asked("c")
    bad3["route_kind"] = "owner-task"
    r4 = write(d, [bad3], name="outra-rota.json")
    check("rota que não é open-question é recusada", r4.returncode == 2, r4.stderr)


def test_mid_sentence_not_refused(base):
    d = git_repo(base, "meio")
    titles = [MID_TITLE, "Registrar a decisão do dono no item",
              "Indecisão do parser", "Fazer o escolhido funcionar"]
    r = write(d, [item(f"i{n}", t) for n, t in enumerate(titles)])
    check("decisão no meio do título: exit 0", r.returncode == 0,
          r.stdout + r.stderr)


def test_grandfathered(base):
    d = git_repo(base, "antigo")
    # today's queue: the item is already on disk with such a title
    qpath(d).parent.mkdir(parents=True)
    r0 = write(d, [item("a", "Fazer a coisa"), answered("b")])
    check("preparo: fila inicial gravada", r0.returncode == 0, r0.stderr)
    body = load(d)
    for it in body["items"]:
        it.pop("owner_answers", None)  # the old queue never had the answer
    qpath(d).write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                        encoding="utf-8")
    r = write(d, [item("a", "Fazer a coisa"), item("b", DECISION_TITLE)])
    check("item já no disco: reescrita não é recusada", r.returncode == 0,
          r.stdout + r.stderr)
    r2 = write(d, [item("a", "Fazer a coisa"), item("b", DECISION_TITLE),
                   item("c", "Decidir o formato do relatório")])
    check("item novo ao lado de um antigo é recusado",
          r2.returncode == 2 and "c" in r2.stderr, r2.stdout + r2.stderr)
    check("recusa não toca o disco",
          [str(i["id"]) for i in load(d)["items"]] == ["a", "b"])
    done = item("c", "Decidir o formato do relatório", status="dropped")
    r3 = write(d, [item("a", "Fazer a coisa"), item("b", DECISION_TITLE), done])
    check("item novo que não é aberto não é recusado", r3.returncode == 0,
          r3.stderr)


def test_add(base):
    d = git_repo(base, "add")
    r0 = write(d, [item("a", "Fazer a coisa")])
    check("add: preparo", r0.returncode == 0, r0.stderr)
    before = disk(d)
    r = run(d, "add", "fila", "novo", "--title", DECISION_TITLE, "--no-commit",
            "--repo", ".")
    check("add sem resposta nem pergunta: exit 2", r.returncode == 2,
          r.stdout + r.stderr)
    check("add recusado: nada gravado", disk(d) == before)
    check("add recusado: nomeia o item e as saídas",
          "novo" in r.stderr and "--answer" in r.stderr
          and "--human-pending" in r.stderr, r.stderr)
    r2 = run(d, "add", "fila", "novo", "--title", DECISION_TITLE, "--answer",
             "sim", "--question", QUESTION, "--no-commit", "--repo", ".")
    check("add com a resposta: exit 0", r2.returncode == 0, r2.stderr)
    got = {str(i["id"]): i for i in load(d)["items"]}.get("novo", {})
    check("add com a resposta: owner_answers gravado",
          (got.get("owner_answers") or [{}])[0].get("answer") == "sim", got)
    r3 = run(d, "add", "fila", "outro", "--title", DECISION_TITLE,
             "--human-pending", "Decisão do dono: manter ou gerar",
             "--question", QUESTION,
             "--if-yes", "o arquivo escrito à mão fica",
             "--if-no", "o arquivo passa a ser gerado",
             "--no-commit", "--repo", ".")
    check("add com a pergunta fechada: exit 0", r3.returncode == 0, r3.stderr)
    got = {str(i["id"]): i for i in load(d)["items"]}.get("outro", {})
    check("add com a pergunta fechada: campos gravados",
          got.get("route_kind") == "open-question"
          and got.get("owner_question") == QUESTION
          and (got.get("owner_summary") or {}).get("se_nao"), got)
    before = disk(d)
    for extra in (["--question", QUESTION], ["--if-yes", "x"], ["--if-no", "x"]):
        rh = run(d, "add", "fila", "meia", "--title", "Fazer outra coisa",
                 *extra, "--no-commit", "--repo", ".")
        check(f"add com {extra[0]} sozinho: exit 2 e nada gravado",
              rh.returncode == 2 and disk(d) == before, rh.stderr)
    rh = run(d, "add", "fila", "meia", "--title", "Fazer outra coisa",
             "--human-pending", "decidir algo", "--question", QUESTION,
             "--no-commit", "--repo", ".")
    check("add com --human-pending incompleto: exit 2 e nada gravado",
          rh.returncode == 2 and disk(d) == before, rh.stderr)
    r4 = run(d, "add", "fila", "comum", "--title", "Fazer outra coisa",
             "--no-commit", "--repo", ".")
    check("add de item comum segue igual", r4.returncode == 0, r4.stderr)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_refused_without_answer_or_question(base)
        test_accepted_with_answer(base)
        test_accepted_with_question_and_batch_defers(base)
        test_mid_sentence_not_refused(base)
        test_grandfathered(base)
        test_add(base)
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
