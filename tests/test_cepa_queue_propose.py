#!/usr/bin/env python3
"""CS-1 and CS-2 of docs/spec/proximo-passo-sem-fila.md: `cepa queue propose`.

Run with `python3 tests/test_cepa_queue_propose.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess in a throwaway git repo.

What these tests charge:

  - CS-1: with every queue `done` and an Epic whose cycle 2 has no queue, option
    1 comes from the Epic, carries "(recomendado)" and its command is
    `/common:queue <name> --from-epic <file> --cycle 2`; an Epic still in draft
    does not become an option;
  - CS-2: with an Epic cycle without a queue, a `ready-to-build` spec without a
    queue, an owner reminder naming a goal and `dropped` items in the last
    queue, the four options come in that order, the reminder one with its date;
    without the Epic, the spec becomes option 1; a spec a queue already cites
    is not an option;
  - nothing in the repo changes after the call.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []

EPIC = """# Epic: Contratos

**Status:** {status} · **Aberto em:** 2026-10-08 · **Origem:** teste

## Intenção

Um Epic no formato do /common:epic.

## Escada de valor

| Ciclo | Roteiro de demonstração (o que o dono vê) | Efeito em tela | Efeito em backend | O que atravessa | Quando |
|---|---|---|---|---|---|
| 1. Ler | O operador carrega o PDF. | a lista | registro `lido` | O leitor extrai o texto. | já |
| 2. Comparar | O operador vê a diferença. | o diff | evento `comparado` | O comparador de versões. | depois |

## Perguntas em aberto

- [x] alguma? não
"""

SPEC = """# Especificação: tela de upload

**Status:** {status}

## Critérios de sucesso

### CS-1: a tela aceita PDF
**Surface:** ui
**Red test:** carregar um PDF mostra a lista.
"""

REMINDERS = """reminders:
  - at: "2026-11-20"
    text: "PoC web da leitura de guias, começando pela tela de upload"
    context: "teste"
"""


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args):
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd),
                          stdin=subprocess.DEVNULL)


def git_repo(base, name):
    d = Path(base) / name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    return d


def write(d, rel, text):
    p = d / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def queue(d, name, items, source="manual"):
    plan = {"schema_version": 2, "mode": "single-track", "queue": name,
            "source": source, "items": items}
    return write(d, f".claude/queues/{name}/queue.yaml",
                 yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))


def item(ident, status):
    return {"id": ident, "title": f"item {ident}", "why": "teste",
            "status": status, "blocked_by": [], "human_pending": None}


def snapshot(d):
    out = {}
    for root, dirs, files in os.walk(d):
        if ".git" in dirs:
            dirs.remove(".git")
        for f in files:
            p = Path(root) / f
            out[str(p.relative_to(d))] = p.read_bytes()
    return out


def options(d):
    r = run(d, "propose", "--repo", ".", "--json")
    if r.returncode != 0:
        return None, r
    return json.loads(r.stdout)["options"], r


def test_cs1_epic_cycle(base):
    d = git_repo(base, "cs1")
    write(d, "docs/epics/contratos.md", EPIC.format(status="pronta"))
    queue(d, "contratos-c1", [item("C1-1", "done"), item("C1-2", "done")],
          source="docs/epics/contratos.md, ciclo 1")
    opts, r = options(d)
    check("CS-1: propose sai 0", opts is not None, r.stderr)
    if not opts:
        return
    first = opts[0]
    check("CS-1: a opção 1 vem do Epic", first["source"] == "epic", repr(first))
    check("CS-1: o comando da opção 1 monta a fila do ciclo 2",
          first["command"] == "/common:queue contratos-c2 --from-epic "
                              "docs/epics/contratos.md --cycle 2",
          first["command"])
    check("CS-1: o ciclo 1, que tem fila, não vira opção",
          not any("ciclo 1 " in o["label"] for o in opts), repr(opts))
    text = run(d, "propose", "--repo", ".").stdout.splitlines()
    check("CS-1: no texto, a opção 1 traz (recomendado) e só ela",
          text[0].startswith("1) ") and text[0].endswith("(recomendado)")
          and sum("(recomendado)" in l for l in text) == 1, repr(text))

    draft = git_repo(base, "cs1-draft")
    write(draft, "docs/epics/contratos.md", EPIC.format(status="rascunho"))
    opts, r = options(draft)
    check("CS-1: Epic em rascunho não vira opção",
          opts == [], repr(opts) + r.stderr)


def build_cs2(d, with_epic=True):
    if with_epic:
        write(d, "docs/epics/contratos.md", EPIC.format(status="pronta"))
        queue(d, "contratos-c1", [item("C1-1", "done")],
              source="docs/epics/contratos.md, ciclo 1")
    write(d, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    write(d, "docs/spec/rascunho.md", SPEC.format(status="draft"))
    write(d, "docs/spec/ja-tem-fila.md", SPEC.format(status="ready-to-build"))
    queue(d, "ja-tem-fila", [item("CS-1", "done")],
          source="docs/spec/ja-tem-fila.md (1 critério)")
    write(d, ".claude/reminders", REMINDERS)
    time.sleep(0.05)
    # the last queue written: closed with two dropped items
    queue(d, "kairos", [item("K-1", "done"), item("K-2", "dropped"),
                        item("K-3", "dropped")])


def test_cs2_order(base):
    d = git_repo(base, "cs2")
    build_cs2(d)
    before = snapshot(d)
    opts, r = options(d)
    check("CS-2: propose sai 0", opts is not None, r.stderr)
    if opts is None:
        return
    sources = [o["source"] for o in opts]
    check("CS-2: as quatro opções saem na ordem Epic, especificação, meta, "
          "descartados", sources == ["epic", "spec", "meta", "descartados"],
          repr(sources))
    if len(opts) < 4:
        return
    check("CS-2: a especificação pronta e sem fila é a que vira opção",
          opts[1]["command"] == "/common:queue upload --from-spec "
                                "docs/spec/upload.md", opts[1]["command"])
    check("CS-2: a opção do lembrete traz a data dele",
          opts[2]["date"] == "2026-11-20" and "2026-11-20" in opts[2]["label"],
          repr(opts[2]))
    check("CS-2: a opção de descartados nomeia a última fila e os itens",
          "kairos" in opts[3]["label"] and "K-2, K-3" in opts[3]["why"],
          repr(opts[3]))
    text = run(d, "propose", "--repo", ".").stdout
    check("CS-2: no texto, a data do lembrete aparece na opção 3",
          "3) meta do lembrete de 2026-11-20" in text, text)
    check("CS-2: nenhum arquivo do repositório mudou depois das chamadas",
          snapshot(d) == before)

    no_epic = git_repo(base, "cs2-no-epic")
    build_cs2(no_epic, with_epic=False)
    opts, r = options(no_epic)
    check("CS-2: sem o Epic, a especificação passa a ser a opção 1",
          bool(opts) and opts[0]["source"] == "spec" and opts[0]["recommended"],
          repr(opts) + r.stderr)


def test_commands_and_filters(base):
    d = git_repo(base, "filters")
    build_cs2(d, with_epic=False)
    # a spec whose name starts with `_` is never an option
    write(d, "docs/spec/_interna.md", SPEC.format(status="ready-to-build"))
    # a spec cited only by an ARCHIVED queue already has its queue
    write(d, "docs/spec/arquivada.md", SPEC.format(status="ready-to-build"))
    write(d, ".claude/queues/_archive/velha/queue.yaml", yaml.safe_dump(
        {"schema_version": 2, "mode": "single-track", "queue": "velha",
         "source": "docs/spec/arquivada.md (1 critério)",
         "items": [item("V-1", "done")]}, allow_unicode=True))
    # a WAVES plan citing a spec does not count as its queue
    write(d, "docs/spec/ondas.md", SPEC.format(status="ready-to-build"))
    write(d, ".claude/queues/ondas/queue.yaml", yaml.safe_dump(
        {"schema_version": 2, "mode": "parallel-waves", "program": "ondas",
         "source": "docs/spec/ondas.md", "waves": []}, allow_unicode=True))
    write(d, "BACKLOG.md", "# Backlog\n\n## primeira ideia\n\ntexto\n\n"
                           "## segunda ideia\n\ntexto\n")
    time.sleep(0.05)
    queue(d, "kairos", [item("K-1", "done"), item("K-2", "dropped"),
                        item("K-3", "dropped")])
    opts, r = options(d)
    check("filtros: propose sai 0", opts is not None, r.stderr)
    if opts is None:
        return
    specs = [o["path"] for o in opts if o["source"] == "spec"]
    check("filtros: especificação com `_` e a citada por fila arquivada ficam "
          "de fora; a citada só por plano de ondas entra",
          specs == ["docs/spec/ondas.md", "docs/spec/upload.md"], repr(specs))
    by = {o["source"]: o for o in opts}
    check("comando da meta é /common:spec com o texto do lembrete",
          by.get("meta", {}).get("command") == '/common:spec "PoC web da '
          'leitura de guias, começando pela tela de upload"',
          repr(by.get("meta")))
    check("comando dos descartados é /common:queue <fila>-retomada",
          by.get("descartados", {}).get("command") == "/common:queue "
                                                      "kairos-retomada",
          repr(by.get("descartados")))
    check("BACKLOG.md com 2 entradas é a última opção, com a contagem",
          opts[-1]["source"] == "backlog" and "2 entrada" in opts[-1]["why"]
          and opts[-1]["command"] == "/common:queue", repr(opts[-1]))
    text = run(d, "propose", "--repo", ".").stdout
    check("no texto, cada opção traz a linha do comando",
          text.count("\n   comando: ") == len(opts), text)

    shadow = git_repo(base, "shadow")
    queue(shadow, "kairos", [item("K-1", "done")])
    time.sleep(0.05)
    # an archived queue of the same name, written AFTER the live one: the live
    # one hides it, so its dropped items are not "the last queue"
    write(shadow, ".claude/queues/_archive/kairos/queue.yaml", yaml.safe_dump(
        {"schema_version": 2, "mode": "single-track", "queue": "kairos",
         "source": "manual", "items": [item("K-9", "dropped")]},
        allow_unicode=True))
    opts, r = options(shadow)
    check("fila ativa esconde a arquivada de mesmo nome",
          opts == [], repr(opts) + r.stderr)

    quiet = git_repo(base, "quiet")
    queue(quiet, "limpa", [item("L-1", "done")])
    write(quiet, "BACKLOG.md", "# Backlog\n\nsem entradas\n")
    opts, r = options(quiet)
    check("última fila sem descartados e BACKLOG sem entradas não viram opção",
          opts == [], repr(opts) + r.stderr)


def test_empty(base):
    d = git_repo(base, "empty")
    r = run(d, "propose", "--repo", ".")
    check("sem nenhuma fonte, sai 0", r.returncode == 0, r.stderr)
    check("sem nenhuma fonte, diz que não há candidato",
          r.stdout.strip() == "nenhum candidato a próximo passo encontrado",
          r.stdout)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_cs1_epic_cycle(base)
        test_cs2_order(base)
        test_commands_and_filters(base)
        test_empty(base)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntodos ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
