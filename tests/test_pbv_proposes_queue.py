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
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"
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
        test_shims(base)
        test_command_files()
        test_no_duplicate_top_level_names()
    if FAILURES:
        print(f"\nFAIL {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nOK tudo verde")


if __name__ == "__main__":
    main()
