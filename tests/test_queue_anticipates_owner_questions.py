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

import ast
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
QUEUE_MD = REPO / "common" / "commands" / "queue.md"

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


def refused(d, items, name):
    """`write` of `items` ends in exit 2 with the disk untouched."""
    before = disk(d)
    r = write(d, items, name=name)
    return r.returncode == 2 and disk(d) == before, r.stdout + r.stderr


def test_leading_punctuation_still_refused(base):
    d = git_repo(base, "pontuacao")
    for n, title in enumerate(("- Decidir o destino do arquivo",
                               '"Decidir o destino do arquivo"',
                               "**Decidir** o destino do arquivo",
                               "> Decidir o destino do arquivo",
                               "(Decidir o destino do arquivo)",
                               "  `Decidir` o destino do arquivo")):
        ok, out = refused(d, [item("p", title)], f"p{n}.json")
        check(f"título aberto por pontuação é recusado: {title!r}", ok, out)


def test_closed_question_must_be_complete(base):
    d = git_repo(base, "incompleta")
    ids = (f"q{n}" for n in range(99))  # a fresh id each: none is grandfathered
    for label, mutate in (
            ("human_pending vazio", lambda it: it.update(human_pending="")),
            ("human_pending em branco", lambda it: it.update(human_pending="  ")),
            ("human_pending ausente", lambda it: it.pop("human_pending")),
            ("se_sim ausente", lambda it: it["owner_summary"].pop("se_sim")),
            ("se_sim vazio", lambda it: it["owner_summary"].update(se_sim=" "))):
        it = asked(next(ids))
        mutate(it)
        ok, out = refused(d, [it], "inc.json")
        check(f"pergunta fechada com {label} é recusada", ok, out)


def test_closed_question_must_be_lay_text(base):
    d = git_repo(base, "leiga")
    ids = (f"q{n}" for n in range(99))  # a fresh id each: none is grandfathered
    long_q = ("Mantenho a descrição da API escrita à mão e deixo de gerá-la "
              "agora mesmo, sem nenhuma outra alteração no resto do sistema, "
              "mesmo que isso custe algum retrabalho depois? Recomendo sim.")
    assert len(long_q.split()) > 25
    cases = (
        ("pergunta com nome de arquivo", "owner_question",
         "Mantenho o openapi.yaml escrito à mão? Recomendo sim."),
        ("pergunta com mais de 25 palavras", "owner_question", long_q),
        ("pergunta com código de commit", "owner_question",
         "Mantenho a mudança do commit 3f2a9c1 no lugar? Recomendo sim."),
        ("pergunta com crases", "owner_question",
         "Mantenho o `gerador` no lugar? Recomendo sim."),
    )
    for label, key, text in cases:
        it = asked(next(ids))
        it[key] = text
        ok, out = refused(d, [it], "leiga.json")
        check(f"{label} é recusada", ok, out)
    for label, key in (("se_sim", "se_sim"), ("se_nao", "se_nao")):
        it = asked(next(ids))
        it["owner_summary"][key] = "o arquivo openapi.yaml fica como está"
        ok, out = refused(d, [it], "leiga2.json")
        check(f"{label} com nome de arquivo é recusado", ok, out)
    it = asked(next(ids))
    it["owner_summary"]["se_sim"] = " ".join(["palavra"] * 31)
    ok, out = refused(d, [it], "leiga3.json")
    check("se_sim com mais de 30 palavras é recusado", ok, out)
    check("a pergunta leiga e completa segue aceita",
          write(d, [asked("ok")], name="ok.json").returncode == 0)


def test_waiting_shows_the_closed_question(base):
    d = git_repo(base, "espera")
    r = write(d, [item("a", "Fazer a coisa"), asked("b")])
    check("waiting: preparo", r.returncode == 0, r.stderr)
    w = run(d, "waiting", "--repo", ".")
    check("waiting: exit 0", w.returncode == 0, w.stdout + w.stderr)
    check("waiting lista o item com a pergunta fechada",
          "b" in w.stdout and QUESTION.split("?")[0] + "?" in w.stdout, w.stdout)
    check("waiting não lista o item comum", " a — " not in w.stdout, w.stdout)


def clean(r):
    """A refusal (2) or an accept (0), never a traceback."""
    return r.returncode in (0, 2) and "Traceback" not in r.stderr + r.stdout


def test_adversarial_shapes(base):
    shapes = {
        "owner_answers string": {"owner_answers": "sim"},
        "owner_answers número": {"owner_answers": 5},
        "owner_answers lista de strings": {"owner_answers": ["sim"]},
        "owner_answers resposta numérica": {"owner_answers": [{"answer": 5}]},
        "owner_answers dict": {"owner_answers": {"answer": "sim"}},
        "owner_question lista": {**asked("x"), "owner_question": ["a?"]},
        "owner_question número": {**asked("x"), "owner_question": 7},
        "owner_summary string": {**asked("x"), "owner_summary": "sim"},
        "owner_summary valores não texto": {
            **asked("x"), "owner_summary": {"se_sim": 1, "se_nao": ["x"]}},
        "human_pending número": {**asked("x"), "human_pending": 3},
        "route_kind lista": {**asked("x"), "route_kind": ["open-question"]},
    }
    for n, (label, extra) in enumerate(shapes.items()):
        d = git_repo(base, f"adv{n}")
        extra = dict(extra)
        extra.pop("id", None)
        extra.pop("title", None)
        r = write(d, [item("x", DECISION_TITLE, **extra)])
        check(f"write com {label}: recusa ou aceita limpo", clean(r),
              r.stdout + r.stderr)
    for n, title in enumerate((5, ["Decidir x"], {"a": 1}, None, True)):
        d = git_repo(base, f"advt{n}")
        r = write(d, [item("x", title)])
        check(f"write com título {title!r}: recusa ou aceita limpo", clean(r),
              r.stdout + r.stderr)
    d = git_repo(base, "advadd")
    check("add: preparo", write(d, [item("a", "Fazer a coisa")]).returncode == 0)
    for n, args in enumerate((["--title", "5"], ["--title", "Decidir x", "--answer", "0"],
                              ["--title", "Decidir x", "--answer", "  "],
                              ["--title", "Decidir x", "--question", "?"],
                              ["--title", "Decidir x", "--human-pending", "d",
                               "--question", "?", "--if-yes", "1", "--if-no", "2"])):
        r = run(d, "add", "fila", f"z{n}", *args, "--no-commit", "--repo", ".")
        check(f"add {' '.join(args)}: recusa ou aceita limpo", clean(r),
              r.stdout + r.stderr)


def step_2b():
    txt = " ".join(QUEUE_MD.read_text(encoding="utf-8").split())
    start = txt.find("### 2b.")
    end = txt.find("### 3.", start)
    return txt[start:end] if start != -1 and end != -1 else ""


def test_step_2b_prose_contract(base):
    f = step_2b()
    md = " ".join(QUEUE_MD.read_text(encoding="utf-8").split())
    check("queue.md tem o passo 2b", bool(f))
    check("2b vale para toda fonte", "Valid for every source" in f
          and "spec, epic, jira, by hand" in f, f[:200])
    check("2b manda ler cada item NOVO atrás de decisão só do dono",
          "read each NEW item" in f and "a decision only the owner takes" in f, f[:400])
    check("2b faz todas as perguntas em UMA mensagem, pt-BR",
          "Ask ALL of them in ONE message" in f and "Brazilian Portuguese" in f, f)
    check("2b pede pergunta fechada de sim ou não com recomendação",
          "closed yes/no question with your recommendation" in f, f)
    check("2b grava a resposta em owner_answers",
          "The owner answers" in f and "`owner_answers`" in f
          and '"answer"' in f, f)
    check("2b grava a pergunta fechada se o dono não responde agora",
          "The owner does not answer now" in f
          and all(k in f for k in ("`human_pending`", "`route_kind: open-question`",
                                   "`owner_question`", "`owner_summary`",
                                   "`se_sim`", "`se_nao`")), f)
    check("2b diz que o lote adia o item como human_pending",
          "defers the item as `human_pending`" in f, f)
    check("2b leva os campos por --items para --from-spec/--from-epic",
          "With `--items` the fields go in the JSON" in f
          and "`--from-spec`" in f and "`--from-epic`" in f
          and "cepa-queue from-spec" in f and "write with `--items`" in f, f)
    check("2b diz que o escritor recusa o item sem resposta nem pergunta",
          "refuse" in f and "exit 2" in f, f)
    check("a linha de human_pending não diz mais que é sempre null",
          "`human_pending` — `null`, except an item that asks the owner for a "
          "decision (step 2b" in md
          and "`human_pending` — `null`. At planning time" not in md, md[:0])


def test_no_duplicate_top_level_names(base):
    # A second top-level def with the same name silently shadows the first
    # (owner_decision_refusal did, breaking cmd_finish); catch it by name.
    tree = ast.parse(CEPA_QUEUE.read_text(encoding="utf-8"))
    seen, dup = set(), set()
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            (dup if n.name in seen else seen).add(n.name)
    check("cepa-queue não define o mesmo nome no topo duas vezes",
          not dup, f"duplicados: {sorted(dup)}")


def main():
    with tempfile.TemporaryDirectory() as base:
        test_refused_without_answer_or_question(base)
        test_accepted_with_answer(base)
        test_accepted_with_question_and_batch_defers(base)
        test_mid_sentence_not_refused(base)
        test_grandfathered(base)
        test_add(base)
        test_leading_punctuation_still_refused(base)
        test_closed_question_must_be_complete(base)
        test_closed_question_must_be_lay_text(base)
        test_waiting_shows_the_closed_question(base)
        test_adversarial_shapes(base)
        test_step_2b_prose_contract(base)
        test_no_duplicate_top_level_names(base)
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
