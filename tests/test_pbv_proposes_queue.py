#!/usr/bin/env python3
"""BACKLOG "O `plan-build-validate` trata muitos comandos independentes como um
item so" (fb-20261211-4, item pbv-propoe-fila-para-muitas-entregas).

Run with `tests/run-all.sh pbv_proposes`. Surface: `cepa-queue split`, called
as a subprocess (from `common/bin` and through the shim each build plugin
ships), plus the three `plan-build-validate.md` command files.

`split` counts the independent deliveries of a request (connected components
of the `needs` graph) and, from 4 up (the owner's number, 2026-12-21),
proposes a queue. It is read-only. Its JSON `items` are exactly what
`write --items` accepts, so a saved answer goes straight to `write`.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("FAIL precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
# PBV_TEST_QUEUE_BIN points the whole file at another copy of cepa-queue (used to
# check that each test bites against a broken scratch copy of common/).
CEPA_QUEUE = Path(os.environ.get("PBV_TEST_QUEUE_BIN")
                  or REPO / "common" / "bin" / "cepa-queue")
PLUGINS = ("build-hex", "build-team", "build-solo")
SHIM_SOURCE = REPO / "board-flow" / "bin" / "cepa-queue"

UNATTENDED = ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID",
              "CLAUDE_AUTONOMOUS_RUN_ID")
FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def env(**extra):
    e = {k: v for k, v in os.environ.items()
         if k not in UNATTENDED and k not in ("NO_COLOR", "CEPA_COLOR")}
    e["NO_COLOR"] = "1"
    e.update(extra)
    return e


def run(cwd, *args, binary=None, stdin=None, **extra_env):
    return subprocess.run([sys.executable, str(binary or CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd),
                          env=env(**extra_env), input=stdin, timeout=120)


def git_repo(base, name):
    d = Path(base) / name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def deliveries(n, needs=None):
    """n deliveries c1..cn; `needs` maps an id to the ids it needs."""
    needs = needs or {}
    out = []
    for i in range(1, n + 1):
        d = {"id": f"c{i}", "title": f"Comando {i}"}
        if f"c{i}" in needs:
            d["needs"] = needs[f"c{i}"]
        out.append(d)
    return out


def save(d, data, name="entregas.json"):
    p = Path(d) / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def split(d, data, *extra, **env_extra):
    p = save(d, data)
    return run(d, "split", "--deliveries", str(p), "--json", *extra, **env_extra)


def out_json(r):
    try:
        return json.loads(r.stdout)
    except ValueError:
        return {}


def tree(d):
    return sorted(str(p.relative_to(d)) for p in Path(d).rglob("*")
                  if ".git" not in p.parts)


def test_sixteen_independent_become_a_queue(base):
    d = git_repo(base, "dezesseis")
    r = split(d, deliveries(16), "--request", "dezesseis comandos")
    o = out_json(r)
    check("16 independentes: exit 0", r.returncode == 0, r.stdout + r.stderr)
    check("16 independentes: propose", o.get("propose") is True, o)
    check("16 independentes: contagem", o.get("deliveries") == 16
          and o.get("independent") == 16 and o.get("threshold") == 4, o)
    items = o.get("items") or []
    check("16 independentes: 16 itens em ordem de entrada",
          [i.get("id") for i in items] == [f"c{i}" for i in range(1, 17)], items)
    first = (items or [{}])[0]
    check("item no formato do write",
          first.get("status") == "pending" and first.get("human_pending") is None
          and first.get("blocked_by") == [] and first.get("title") == "Comando 1"
          and str(first.get("why") or "").strip(), first)
    why = first.get("why", "")
    check("why nao inventa prioridade: diz que a ordem e herdada",
          "herdad" in why and "ninguém priorizou" in why, why)

    saved = Path(d) / "saida.json"
    saved.write_text(r.stdout, encoding="utf-8")
    # 10+ open items need a division or `--no-blocks` (BLOCKS_MIN_OPEN): the
    # command files pass `--no-blocks`, the owner's yes confirming a flat list.
    plain = run(d, "write", "fila", "--items", str(saved), "--source", "x",
                "--when", "2026-12-21", "--repo", ".")
    check("sem --no-blocks, write recusa 10+ itens (o passo 0 precisa do flag)",
          plain.returncode == 2 and "--no-blocks" in plain.stderr, plain.stderr)
    w = run(d, "write", "fila", "--items", str(saved), "--source", "dezesseis comandos",
            "--when", "2026-12-21", "--repo", ".", "--no-blocks")
    check("a saida salva e aceita por write --items", w.returncode == 0,
          w.stdout + w.stderr)
    qf = d / ".claude/queues/fila/queue.yaml"
    q = yaml.safe_load(qf.read_text(encoding="utf-8")) if qf.is_file() else {"items": []}
    check("write gravou 16 itens pending",
          len(q["items"]) == 16 and all(i["status"] == "pending" for i in q["items"]),
          q["items"][:1])
    b = run(d, "batch", "fila", "--json", "--max", "16", "--repo", ".")
    ids = [x["id"] for x in json.loads(b.stdout or "{}").get("batch") or []]
    check("batch lista os 16", ids == [f"c{i}" for i in range(1, 17)], ids)
    return d


def test_one_blocked_does_not_hold_the_rest(base):
    d = git_repo(base, "travado")
    r = split(d, deliveries(16))
    saved = Path(d) / "saida.json"
    saved.write_text(r.stdout, encoding="utf-8")
    run(d, "write", "fila", "--items", str(saved), "--source", "t",
        "--when", "2026-12-21", "--repo", ".", "--no-blocks")
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "fila", "--allow-empty"], check=True)
    s = run(d, "start", "fila", "c1", "--repo", ".")
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "start", "--allow-empty"], check=True)
    f = run(d, "finish", "fila", "c1", "--status", "blocked",
            "--evidence", "o comando 1 nao termina sem uma chave que so o dono tem",
            "--blocker", "falta a chave de acesso ao provedor",
            "--question", "Crio uma chave nova de teste no provedor? Recomendo sim",
            "--pendencia", "a chave de producao nao pode ser usada em teste",
            "--repo", ".")
    check("finish blocked aceito", s.returncode == 0 and f.returncode == 0,
          s.stderr + f.stdout + f.stderr)
    b = run(d, "batch", "fila", "--json", "--max", "16", "--repo", ".")
    ids = [x["id"] for x in json.loads(b.stdout or "{}").get("batch") or []]
    check("c1 travado nao segura os outros 15",
          "c1" not in ids and ids == [f"c{i}" for i in range(2, 17)], ids)


def test_threshold(base):
    d = git_repo(base, "limite")
    r4 = split(d, deliveries(4))
    check("exatamente 4: propose", out_json(r4).get("propose") is True, r4.stdout)
    r3 = split(d, deliveries(3))
    o3 = out_json(r3)
    check("3: nao propoe", r3.returncode == 0 and o3.get("propose") is False
          and o3.get("ask") is False, r3.stdout)
    check("3: sem items", "items" not in o3 or not o3["items"], o3)


def test_chain_is_one(base):
    d = git_repo(base, "cadeia")
    chain = deliveries(5, {"c2": ["c1"], "c3": ["c2"], "c4": ["c3"], "c5": ["c4"]})
    r = split(d, chain)
    o = out_json(r)
    check("cadeia de 5 conta como 1", o.get("independent") == 1
          and o.get("deliveries") == 5 and o.get("propose") is False, o)


def test_components_with_a_dependency(base):
    d = git_repo(base, "componentes")
    data = deliveries(5, {"c2": ["c1"]})  # c1<-c2, c3, c4, c5 => 4 components
    r = split(d, data)
    o = out_json(r)
    check("4 componentes, um com dependencia: propose",
          o.get("independent") == 4 and o.get("propose") is True, o)
    by = {i["id"]: i for i in o.get("items") or []}
    check("blocked_by preservado", by.get("c2", {}).get("blocked_by") == ["c1"]
          and by.get("c1", {}).get("blocked_by") == [], by)
    saved = Path(d) / "saida.json"
    saved.write_text(r.stdout, encoding="utf-8")
    w = run(d, "write", "fila", "--items", str(saved), "--source", "t",
            "--when", "2026-12-21", "--repo", ".")
    check("write aceita a saida com dependencia", w.returncode == 0, w.stderr)


def test_ask_follows_unattended(base):
    d = git_repo(base, "ask")
    data = deliveries(4)
    o = out_json(split(d, data))
    check("sem env desatendido: ask true", o.get("propose") is True
          and o.get("ask") is True, o)
    for var in ("CEPA_RUN", "CEPA_AUTONOMOUS_RUN_ID"):
        o = out_json(split(d, data, **{var: "x"}))
        check(f"{var}: propose true, ask false",
              o.get("propose") is True and o.get("ask") is False, o)
    o3 = out_json(split(d, deliveries(3), CEPA_RUN="x"))
    check("desatendido abaixo do limite: nao propoe", o3.get("propose") is False
          and o3.get("ask") is False, o3)


def test_invalid_input(base):
    d = git_repo(base, "invalido")
    cases = {
        "lista vazia": [],
        "sem titulo": [{"id": "a"}, {"id": "b", "title": "B"}],
        "sem id": [{"title": "A"}],
        "id repetido": [{"id": "a", "title": "A"}, {"id": "a", "title": "B"}],
        "needs desconhecido": [{"id": "a", "title": "A", "needs": ["zz"]}],
        "ciclo": [{"id": "a", "title": "A", "needs": ["b"]},
                  {"id": "b", "title": "B", "needs": ["a"]}],
        "needs nao e lista": [{"id": "a", "title": "A", "needs": "b"}],
        "needs a si mesmo": [{"id": "a", "title": "A", "needs": ["a"]}],
    }
    for label, data in cases.items():
        before = tree(d)
        r = split(d, data)
        check(f"entrada invalida ({label}): exit 2", r.returncode == 2,
              f"rc={r.returncode} {r.stdout}{r.stderr}")
        check(f"entrada invalida ({label}): diz o motivo", bool(r.stderr.strip()), r.stderr)
    r = run(d, "split", "--deliveries", str(Path(d) / "nao-existe.json"))
    check("arquivo inexistente: exit 2", r.returncode == 2, r.stderr)
    r = run(d, "split", "--deliveries", "-", stdin="")
    check("stdin vazio: exit 2", r.returncode == 2, r.stderr)
    r = run(d, "split", "--deliveries", "-", "--json",
            stdin=json.dumps(deliveries(4)))
    check("stdin '-' funciona", r.returncode == 0
          and out_json(r).get("propose") is True, r.stderr)
    # a document with `items:` is accepted (load_items)
    r = split(d, {"items": deliveries(4)})
    check("documento com items: aceito", r.returncode == 0
          and out_json(r).get("propose") is True, r.stderr)


def test_writes_nothing(base):
    d = git_repo(base, "leitura")
    p = save(d, deliveries(16))
    before = tree(d)
    r = run(d, "split", "--deliveries", str(p), "--json")
    r2 = run(d, "split", "--deliveries", str(p))
    check("split roda sem fila existente", r.returncode == 0 and r2.returncode == 0,
          r.stderr + r2.stderr)
    check("split nao grava nada", tree(d) == before, set(tree(d)) ^ set(before))
    st = subprocess.run(["git", "-C", str(d), "status", "--porcelain"],
                        capture_output=True, text=True).stdout
    check("git status limpo alem do arquivo de entrada",
          st.strip() == "?? entregas.json", st)
    check("texto humano diz contagem, limite e proposta",
          "16" in r2.stdout and "4" in r2.stdout and "fila" in r2.stdout.lower(),
          r2.stdout)
    r3 = run(d, "split", "--deliveries", str(save(d, deliveries(2), "duas.json")))
    check("texto humano abaixo do limite diz que nao propoe",
          r3.returncode == 0 and "n" in r3.stdout.lower() and r3.stdout.strip(),
          r3.stdout)
    h = run(d, "split", "--help")
    check("split --help lista exemplos e codigos de saida",
          h.returncode == 0 and "--deliveries" in h.stdout, h.stdout + h.stderr)
    top = run(d, "--help")
    check("o help geral lista split", "split" in top.stdout, top.stdout)


def test_request_is_echoed(base):
    d = git_repo(base, "request")
    o = out_json(split(d, deliveries(4), "--request", "quatro comandos do dono"))
    check("--request: volta no JSON, igual ao texto dado",
          o.get("request") == "quatro comandos do dono", o)
    o = out_json(split(d, deliveries(4)))
    check("sem --request: a chave 'request' nao aparece",
          o.get("propose") is True and "request" not in o, o)
    o = out_json(split(d, deliveries(2), "--request", "so dois"))
    check("--request: ecoado tambem quando nao propoe",
          o.get("request") == "so dois" and o.get("propose") is False, o)
    o = out_json(split(d, deliveries(4), "--request", ""))
    check("--request vazio: a chave 'request' nao aparece",
          o.get("propose") is True and "request" not in o, o)


def test_deliveries_is_required(base):
    d = git_repo(base, "sem-deliveries")
    # valid deliveries on stdin: a `--deliveries` defaulting to `-` would answer 0
    r = run(d, "split", "--json", stdin=json.dumps(deliveries(4)))
    check("split sem --deliveries: exit 2 (uso)", r.returncode == 2, r.stdout + r.stderr)
    check("split sem --deliveries: nomeia a opcao, sem traceback e sem saida",
          "--deliveries" in r.stderr and "Traceback" not in r.stderr
          and not r.stdout.strip(), r.stdout + r.stderr)
    check("split sem --deliveries: nao grava nada", tree(d) == [])


def test_non_object_entries(base):
    d = git_repo(base, "nao-objeto")
    for label, bad, word in (("texto", "c9", "str"), ("null", None, "NoneType"),
                             ("numero", 5, "int"), ("lista", ["c9"], "list")):
        r = split(d, [{"id": "a", "title": "A"}, bad, {"id": "b", "title": "B"}])
        check(f"entrada que nao e objeto ({label}): exit 2", r.returncode == 2,
              r.stdout + r.stderr)
        check(f"entrada que nao e objeto ({label}): sem traceback, nomeia a entrega "
              "2 e o tipo", "Traceback" not in r.stderr and "entrega 2" in r.stderr
              and word in r.stderr and not r.stdout.strip(), r.stderr)


def test_needs_not_a_list_with_a_valid_id(base):
    d = git_repo(base, "needs-texto")
    for label, needs in (("texto com id valido", "c1"), ("numero", 5),
                         ("dicionario", {"c1": 1})):
        data = deliveries(4)
        data[1]["needs"] = needs
        r = split(d, data)
        check(f"needs {label}: exit 2", r.returncode == 2, r.stdout + r.stderr)
        check(f"needs {label}: diz que tem que ser lista",
              "tem que ser lista" in r.stderr and "entrega 2" in r.stderr
              and "Traceback" not in r.stderr, r.stderr)


def test_depends_on_clause_in_why(base):
    d = git_repo(base, "depende")
    data = deliveries(6, {"c2": ["c1"], "c3": ["c1", "c2"]})
    o = out_json(split(d, data))
    by = {i["id"]: i for i in o.get("items") or []}
    check("why de quem tem needs diz 'depende de' com os ids, em ordem",
          "depende de c1, c2" in by.get("c3", {}).get("why", "")
          and "depende de c1" in by.get("c2", {}).get("why", ""), by)
    check("why de quem nao tem needs nao traz 'depende'",
          all("depende de" not in by.get(i, {}).get("why", "depende de")
              for i in ("c1", "c4", "c5", "c6")), by)
    check("why de quem tem needs mantem a frase da ordem herdada",
          "ninguém priorizou" in by.get("c2", {}).get("why", ""), by)
    check("why de quem tem needs termina com a clausula inteira, inclusive a cauda",
          by.get("c3", {}).get("why", "").endswith("; depende de c1, c2, como o pedido diz")
          and by.get("c2", {}).get("why", "").endswith("; depende de c1, como o pedido diz"),
          by)


def test_human_text_both_branches(base):
    d = git_repo(base, "texto")
    p4 = save(d, deliveries(4), "quatro.json")
    p2 = save(d, deliveries(2), "duas.json")
    r = run(d, "split", "--deliveries", str(p4))
    check("texto, propoe: a linha de contagem diz 4 entregas, 4 independentes e o limite",
          r.returncode == 0 and "4 entrega(s), 4 independente(s)" in r.stdout
          and "limite para propor fila é 4" in r.stdout, r.stdout)
    check("texto, propoe: diz 'Propõe fila' e nao 'Não propõe'",
          "Propõe fila:" in r.stdout and "Não propõe" not in r.stdout, r.stdout)
    check("texto, propoe, sem env: nao traz o aviso de run desatendido",
          "Run desatendido" not in r.stdout, r.stdout)
    for var in ("CEPA_RUN", "CEPA_AUTONOMOUS_RUN_ID"):
        r = run(d, "split", "--deliveries", str(p4), **{var: "x"})
        check(f"texto, propoe, {var}: traz o aviso de run desatendido",
              "Run desatendido" in r.stdout and "Propõe fila:" in r.stdout, r.stdout)
    r = run(d, "split", "--deliveries", str(p2))
    check("texto, nao propoe: 'Não propõe fila' e nao 'Propõe fila:'",
          r.returncode == 0 and "Não propõe fila: segue como um item só." in r.stdout
          and "Propõe fila:" not in r.stdout, r.stdout)
    check("texto, nao propoe: 2 entregas, 2 independentes",
          "2 entrega(s), 2 independente(s)" in r.stdout, r.stdout)
    r = run(d, "split", "--deliveries", str(p2), CEPA_RUN="x")
    check("texto, nao propoe com CEPA_RUN: sem aviso de run desatendido",
          "Run desatendido" not in r.stdout and "Não propõe fila" in r.stdout, r.stdout)


def test_strip_and_null_needs(base):
    d = git_repo(base, "strip")
    data = deliveries(5)
    data[0] = {"id": "  c1 ", "title": "  Comando 1  "}
    data[1]["needs"] = ["c1"]
    r = split(d, data)
    o = out_json(r)
    by = {i["id"]: i for i in o.get("items") or []}
    check("id e title com espaco: saem sem espaco nos itens",
          r.returncode == 0 and "c1" in by and by["c1"]["title"] == "Comando 1"
          and [i["id"] for i in o["items"]] == ["c1", "c2", "c3", "c4", "c5"],
          r.stdout + r.stderr)
    check("id com espaco e needs apontando para ele: junta (4 independentes), sem traceback",
          o.get("independent") == 4 and "Traceback" not in r.stderr, o)
    data = deliveries(5)
    data[0]["id"] = " c1"
    data[1]["needs"] = ["c1"]
    o = out_json(split(d, data))
    check("id com espaco e needs: 4 componentes, propoe, blocked_by limpo",
          o.get("independent") == 4 and o.get("propose") is True
          and {i["id"]: i for i in o["items"]}["c2"]["blocked_by"] == ["c1"], o)
    data = [{"id": " a", "title": "A", "needs": ["b"]}] + [
        {"id": k, "title": k.upper()} for k in "bcde"]
    r = split(d, data)
    o = out_json(r)
    a_item = {i["id"]: i for i in o.get("items") or []}.get("a", {})
    check("id ' a' com needs ['b']: exit 0, sem traceback, 4 independentes, propoe, "
          "a bloqueado por b",
          r.returncode == 0 and "Traceback" not in r.stderr
          and o.get("independent") == 4 and o.get("propose") is True
          and a_item.get("blocked_by") == ["b"], r.stdout + r.stderr)
    r = split(d, [{"id": "a", "title": "A"}, {"id": " a ", "title": "B"}])
    check("id repetido so no espaco: exit 2, 'repetido'",
          r.returncode == 2 and "repetido" in r.stderr, r.stderr)
    for label, bad, word in (("id so espaco", {"id": "   ", "title": "A"}, "sem `id`"),
                             ("title so espaco", {"id": "z", "title": " \t "}, "sem `title`")):
        r = split(d, [bad] + deliveries(3))
        check(f"{label}: exit 2 e diz o que falta",
              r.returncode == 2 and word in r.stderr and not r.stdout.strip(), r.stderr)
    data = deliveries(4)
    data[0]["needs"] = None
    r = split(d, data)
    plain = split(d, deliveries(4))
    check("needs: null vale como sem needs (exit 0, mesma saida)",
          r.returncode == 0 and r.stdout == plain.stdout and r.stdout.strip(),
          r.stdout + r.stderr)
    check("needs: null no 1o item: blocked_by vazio e sem 'depende'",
          out_json(r)["items"][0]["blocked_by"] == []
          and "depende de" not in out_json(r)["items"][0]["why"], r.stdout)


def test_help_lists_split_in_commands_group():
    top = subprocess.run([sys.executable, str(CEPA_QUEUE), "--help"], capture_output=True,
                         text=True, env=env(), timeout=120).stdout
    m = re.search(r"^  used by the commands:\n((?:    .*\n|      .*\n)+)", top, re.M)
    group = m.group(1) if m else ""
    check("help geral: 'split' esta no grupo 'used by the commands', com a descricao",
          re.search(r"^    split +counts the independent deliveries", group, re.M)
          is not None, top)


def test_gaps_reported_together_and_load_errors(base):
    d = git_repo(base, "juntas")
    r = split(d, [{"title": "A"}, {"id": "b"}, {"id": "c", "title": "C"},
                  {"id": "c", "title": "C2", "needs": ["c", "q"]},
                  {"id": "e", "title": "E", "needs": ["x", "y"]}])
    err = r.stderr
    check("varias lacunas juntas: exit 2, cabecalho 'nada foi contado'",
          r.returncode == 2 and "nada foi contado" in err and not r.stdout.strip(), err)
    check("varias lacunas juntas: sem id, sem title, id repetido e needs a si mesmo "
          "na mesma resposta",
          "entrega 1: sem `id`" in err and "entrega 2 (b): sem `title`" in err
          and "`id` repetido" in err and "própria entrega" in err, err)
    check("varias lacunas juntas: uma linha '  - ' por lacuna",
          len([l for l in err.splitlines() if l.startswith("  - ")]) == 4, err)
    r = split(d, [{"id": "a", "title": "A", "needs": ["x", "y"]},
                  {"id": "b", "title": "B", "needs": ["z"]}])
    check("needs desconhecidos: todos listados juntos, citando cada id",
          r.returncode == 2 and all(f"'{k}'" in r.stderr for k in "xyz")
          and "entrega a" in r.stderr and "entrega b" in r.stderr, r.stderr)
    r = split(d, [{"id": "a", "title": "A", "needs": ["b"]},
                  {"id": "b", "title": "B", "needs": ["c"]},
                  {"id": "c", "title": "C", "needs": ["a"]}])
    check("ciclo: exit 2 e o ciclo aparece na mensagem",
          r.returncode == 2 and "ciclo em `needs`" in r.stderr
          and all(k in r.stderr for k in "abc"), r.stderr)
    for label, doc in (("documento que e um dicionario sem items", {"a": 1}),
                       ("texto solto", "so um texto"), ("numero", 7)):
        r = split(d, doc)
        check(f"load_items recusa ({label}): exit 2, diz LISTA, sem saida",
              r.returncode == 2 and "LISTA" in r.stderr and not r.stdout.strip()
              and "Traceback" not in r.stderr, r.stdout + r.stderr)
    r = split(d, {"items": "nao e lista"})
    check("items: que nao e lista: exit 2", r.returncode == 2 and "LISTA" in r.stderr,
          r.stderr)
    bad = Path(d) / "quebrado.yaml"
    bad.write_text("a: [1, 2\n  b: : :\n", encoding="utf-8")
    r = run(d, "split", "--deliveries", str(bad))
    check("YAML quebrado: exit 2, sem traceback",
          r.returncode == 2 and "Traceback" not in r.stderr and r.stderr.strip(), r.stderr)
    r = run(d, "split", "--deliveries", str(Path(d) / "nao-existe.json"))
    check("arquivo inexistente: exit 2 com mensagem 'não deu para ler' e sem saida",
          r.returncode == 2 and "não deu para ler" in r.stderr and not r.stdout.strip(),
          r.stderr)
    r = run(d, "split", "--deliveries", "-", stdin="  \n")
    check("stdin so de espaco: exit 2 'veio vazio'", r.returncode == 2
          and "veio vazio" in r.stderr, r.stderr)


def test_threshold_edges_and_ask_all_vars(base):
    d = git_repo(base, "bordas")
    o = out_json(split(d, deliveries(5, {"c3": ["c1", "c2"]})))
    check("uma entrega com dois needs junta as tres (3 componentes em 5)",
          o.get("independent") == 3 and o.get("propose") is False, o)
    ints = [{"id": i, "title": f"T{i}"} for i in range(1, 6)]
    ints[1]["needs"] = [1]
    r = split(d, ints)
    check("ids numericos e needs numerico: casam por texto (4 componentes)",
          r.returncode == 0 and out_json(r).get("independent") == 4
          and "Traceback" not in r.stderr, r.stdout + r.stderr)
    r = run(d, "split", "--deliveries", str(save(d, deliveries(5, {"c2": ["c1"]}), "cinco.json")))
    check("texto: entregas e independentes saem nos lugares certos (5 e 4)",
          "5 entrega(s), 4 independente(s)" in r.stdout, r.stdout)
    r = split(d, [])
    check("lista vazia: a mensagem diz que esta vazia",
          r.returncode == 2 and "vazia" in r.stderr, r.stderr)
    o = out_json(split(d, deliveries(3, {"c2": ["c1"]})))
    check("2 componentes em 3 entregas: conta 2, nao propoe",
          o.get("deliveries") == 3 and o.get("independent") == 2
          and o.get("propose") is False, o)
    o = out_json(split(d, deliveries(1)))
    check("uma entrega so: 1 independente, nao propoe",
          o.get("independent") == 1 and o.get("propose") is False, o)
    # a dependency pointing "forward" (c1 needs c4) still joins the two
    o = out_json(split(d, deliveries(5, {"c1": ["c4"]})))
    check("needs para entrega posterior tambem junta (4 componentes)",
          o.get("independent") == 4 and o.get("propose") is True, o)
    # two chains joined by a shared dependency are one component
    o = out_json(split(d, deliveries(6, {"c2": ["c1"], "c3": ["c1"], "c5": ["c4"]})))
    check("dois dependem do mesmo: 3 componentes em 6 entregas",
          o.get("independent") == 3 and o.get("propose") is False, o)


def test_shims(base):
    src = SHIM_SOURCE.read_bytes()
    elsewhere = Path(base) / "outro-cwd"
    elsewhere.mkdir()
    data = save(elsewhere, deliveries(5))
    for plug in PLUGINS:
        shim = REPO / plug / "bin" / "cepa-queue"
        check(f"{plug}/bin/cepa-queue existe", shim.is_file(), str(shim))
        if not shim.is_file():
            continue
        check(f"{plug}/bin/cepa-queue e copia byte a byte do shim do board-flow",
              shim.read_bytes() == src)
        check(f"{plug}/bin/cepa-queue e executavel", os.access(shim, os.X_OK))
        r = run(elsewhere, "split", "--deliveries", str(data), "--json", binary=shim)
        o = out_json(r)
        check(f"{plug}: o shim roda split de outro cwd",
              r.returncode == 0 and o.get("propose") is True
              and o.get("independent") == 5, r.stdout + r.stderr)


def first_delegation(text):
    m = re.search(r"^Delegate to|^### 1\.", text, re.M)
    return m.start() if m else -1


def test_command_files():
    call = re.compile(r'python3 "\$\{CLAUDE_PLUGIN_ROOT\}/bin/cepa-queue" split')
    for plug in PLUGINS:
        path = REPO / plug / "commands" / "plan-build-validate.md"
        text = path.read_text(encoding="utf-8")
        m = call.search(text)
        check(f"{plug}: o comando chama split pelo shim do plugin", bool(m))
        if not m:
            continue
        check(f"{plug}: a chamada vem antes da primeira delegacao",
              0 <= m.start() < first_delegation(text), (m.start(), first_delegation(text)))
        check(f"{plug}: nao usa o caminho relativo common/bin",
              "common/bin/cepa-queue" not in text)
        check(f"{plug}: passo 0 antes do passo 1", re.search(r"^### 0\.", text, re.M)
              and re.search(r"^### 0\.", text, re.M).start() < first_delegation(text))
        for needle in ("check-name", "write", "--no-blocks", "--source", "/common:queue-run",
                       "Queue proposal", "CEPA_RUN", "CEPA_AUTONOMOUS_RUN_ID"):
            check(f"{plug}: cita `{needle}`", needle in text)
        check(f"{plug}: a pergunta e uma so, em portugues, com Recomendo sim",
              "Recomendo sim" in text)
        step0 = text[text.find("### 0."):text.find("### 1.")]
        shell = [l for l in step0.splitlines() if "cepa-queue" in l and "python3" in l]
        check(f"{plug}: nenhuma linha de shell do passo traz $ARGUMENTS",
              bool(shell) and not any("$ARGUMENTS" in l for l in shell), shell)
        check(f"{plug}: sem pronome de genero para o dono",
              not re.search(r"\b(he|his|him)\b", step0), step0)
        check(f"{plug}: sem travessao no texto novo", "\u2014" not in step0)


def test_no_duplicate_top_level_names():
    import ast
    tree_ = ast.parse(CEPA_QUEUE.read_text(encoding="utf-8"))
    seen, dup = set(), set()
    for n in tree_.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            (dup if n.name in seen else seen).add(n.name)
    check("cepa-queue nao define o mesmo nome no topo duas vezes",
          not dup, f"duplicados: {sorted(dup)}")


def main():
    with tempfile.TemporaryDirectory() as base:
        test_sixteen_independent_become_a_queue(base)
        test_one_blocked_does_not_hold_the_rest(base)
        test_threshold(base)
        test_chain_is_one(base)
        test_components_with_a_dependency(base)
        test_ask_follows_unattended(base)
        test_invalid_input(base)
        test_writes_nothing(base)
        test_request_is_echoed(base)
        test_deliveries_is_required(base)
        test_non_object_entries(base)
        test_needs_not_a_list_with_a_valid_id(base)
        test_depends_on_clause_in_why(base)
        test_human_text_both_branches(base)
        test_strip_and_null_needs(base)
        test_help_lists_split_in_commands_group()
        test_gaps_reported_together_and_load_errors(base)
        test_threshold_edges_and_ask_all_vars(base)
        test_shims(base)
        test_command_files()
        test_no_duplicate_top_level_names()
    if FAILURES:
        print(f"\nFAIL {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nOK tudo verde")


if __name__ == "__main__":
    main()
