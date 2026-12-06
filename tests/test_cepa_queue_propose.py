#!/usr/bin/env python3
"""CS-1 to CS-8 of docs/spec/proximo-passo-sem-fila.md: `cepa queue propose`.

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
  - CS-3: with 12 candidates, 3 owner routes and 2 cards outside any queue,
    the text menu shows options 1 to 10 (one "why" line each, only option 1
    "(recomendado)"), then `0) Outra coisa`, then ONE line counting the 2 left
    out (12 - 10) and the 5 that wait on the owner (3 + 2) without naming any,
    and the last line teaches `<n>r` and `<n>d`;
  - CS-4: a repo with no `.claude/queues` gets the same menu as one whose
    queue is finished: option 1 is the ready spec with
    `/common:queue <name> --from-spec <file>`, and `.claude` is not created;
  - CS-6: with two queues that have a ready item, option 1 is
    `cepa run --all --until 06:00` and no "qual fila?" shows up;
  - CS-11: with ONE queue and a ready item B1, option 1 is
    `cepa run <queue> --until 06:00` with B1's why, and the call leaves
    `queue.yaml` byte for byte equal (B1 `pending`, no reservation);
  - CS-7: with no source at all the menu is only `0) Outra coisa`, it says
    "nenhuma fonte" and ends in the question "O que você quer ver funcionando
    aqui?";
  - CS-8: `propose --detail 2` prints, for option 2 of the menu, the path of
    the file it came from, the full why, the command `R` runs and what that
    command changes; `--detail` with no number lists by name the things that
    wait on the owner and did not become an option; `--detail 11` on a 3-option
    menu exits with an error saying how many options there are;
  - CS-9: the dropped-items option prints
    `cepa queue write <queue>-retomada --from-dropped <queue>`; running that
    printed command (live or archived source queue) writes the new queue, and
    `show` gives each item the why "proposta do agente, aceita pelo dono em
    <today>";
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
    check("CS-9: comando dos descartados é o write --from-dropped pronto",
          by.get("descartados", {}).get("command") == "cepa queue write "
          "kairos-retomada --from-dropped kairos",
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


def run_printed(d, command):
    """Runs a menu command the way the owner would type it: `cepa queue X`
    is `common/bin/cepa-queue X` (the `cepa` wrapper only routes)."""
    words = command.split()
    if words[:2] != ["cepa", "queue"]:
        return subprocess.CompletedProcess(words, 99, "",
                                           f"não é um comando cepa queue: {command}")
    return run(d, *words[2:], "--repo", ".")


def test_cs9_dropped_option_runs(base):
    from datetime import date
    today = date.today().isoformat()
    for label, archived in (("viva", False), ("arquivada", True)):
        d = git_repo(base, f"cs9-{label}")
        drop = dict(item("K-2", "dropped"), title="Peça descartada",
                    why="porque sim", evidence="saiu do escopo")
        plan = {"schema_version": 2, "mode": "single-track", "queue": "kairos",
                "source": "manual",
                "items": [item("K-1", "done"), drop, item("K-3", "dropped")]}
        rel = (".claude/queues/_archive/kairos/queue.yaml" if archived
               else ".claude/queues/kairos/queue.yaml")
        write(d, rel, yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
        opts, r = options(d)
        opt = next((o for o in opts or [] if o["source"] == "descartados"), None)
        check(f"CS-9 ({label}): a opção dos descartados existe", opt is not None,
              repr(opts) + r.stderr)
        if opt is None:
            continue
        check(f"CS-9 ({label}): o comando impresso é o write --from-dropped",
              opt["command"] == "cepa queue write kairos-retomada "
                                "--from-dropped kairos", opt["command"])
        before = (d / rel).read_bytes()
        w = run_printed(d, opt["command"])
        check(f"CS-9 ({label}): rodar o comando impresso sai 0",
              w.returncode == 0, w.stdout + w.stderr)
        check(f"CS-9 ({label}): a fila de origem não mudou",
              (d / rel).read_bytes() == before)
        for ident in ("K-2", "K-3"):
            s = run(d, "show", "kairos-retomada", ident, "--repo", ".")
            check(f"CS-9 ({label}): show {ident} diz que é proposta aceita hoje",
                  s.returncode == 0 and "proposta do agente, aceita pelo dono "
                  f"em {today}" in s.stdout, s.stdout + s.stderr)
        k1 = run(d, "show", "kairos-retomada", "K-1", "--repo", ".")
        check(f"CS-9 ({label}): o item done não veio", k1.returncode != 0,
              k1.stdout)


QUESTION = "O que você quer ver funcionando aqui?"


def test_cs7_no_source(base):
    """CS-7: a repo with no Epic, no spec, no reminder, no queue and no
    BACKLOG.md exits 0, says "nenhuma fonte", prints only `0) Outra coisa` (no
    numbered option, no `<n>r` line, which has no option to point at) and the
    question that opens /common:spec. A repo whose sources exist but yield no
    candidate gets the same menu, without claiming there is no source."""
    d = git_repo(base, "cs7")
    before = snapshot(d)
    r = run(d, "propose", "--repo", ".")
    lines = r.stdout.splitlines()
    check("CS-7: sem nenhuma fonte, sai 0", r.returncode == 0, r.stderr)
    check("CS-7: diz \"nenhuma fonte\"", bool(lines) and "nenhuma fonte" in lines[0],
          repr(lines))
    check("CS-7: imprime só a opção 0, sem opção numerada",
          [l for l in lines if l[:1].isdigit()] == ["0) Outra coisa"], repr(lines))
    check("CS-7: a última linha é a pergunta", bool(lines) and lines[-1] == QUESTION,
          repr(lines))
    check("CS-7: não ensina <n>r sem opção para rodar", "<n>r" not in r.stdout,
          r.stdout)
    check("CS-7: nada no repositório mudou e .claude não nasce",
          snapshot(d) == before and not (d / ".claude").exists())
    rj = run(d, "propose", "--repo", ".", "--json")
    data = json.loads(rj.stdout) if rj.returncode == 0 else {}
    check("CS-7: o JSON diz que não há fonte e traz a pergunta",
          data.get("options") == [] and data.get("no_source") is True
          and data.get("question") == QUESTION, rj.stdout + rj.stderr)

    done = git_repo(base, "cs7-done")
    queue(done, "obra", [item("O-1", "done")])
    r = run(done, "propose", "--repo", ".")
    lines = r.stdout.splitlines()
    check("CS-7: com fonte sem candidato, sai 0 e mostra o mesmo menu",
          r.returncode == 0 and [l for l in lines if l[:1].isdigit()]
          == ["0) Outra coisa"] and lines[-1] == QUESTION, r.stdout + r.stderr)
    check("CS-7: com fonte sem candidato, não diz \"nenhuma fonte\"",
          "nenhuma fonte" not in r.stdout, r.stdout)
    rj = run(done, "propose", "--repo", ".", "--json")
    check("CS-7: com fonte sem candidato, o JSON diz no_source false",
          rj.returncode == 0 and json.loads(rj.stdout).get("no_source") is False,
          rj.stdout + rj.stderr)

    # Each source counts on its own: a file that yields no candidate is still
    # a source, and the menu must not claim "nenhuma fonte".
    only = {
        "Epic em rascunho": ("docs/epics/contratos.md",
                             EPIC.format(status="draft")),
        "especificação em rascunho": ("docs/spec/upload.md",
                                      SPEC.format(status="draft")),
        "lembretes vazios": (".claude/reminders", "reminders: []\n"),
        "BACKLOG.md sem entradas": ("BACKLOG.md", "# Backlog\n"),
    }
    for n, (label, (rel, text)) in enumerate(only.items()):
        repo = git_repo(base, f"cs7-src-{n}")
        write(repo, rel, text)
        r = run(repo, "propose", "--repo", ".")
        check(f"CS-7: só {label}: menu só com a opção 0, sem \"nenhuma fonte\"",
              r.returncode == 0 and "nenhuma fonte" not in r.stdout
              and [l for l in r.stdout.splitlines() if l[:1].isdigit()]
              == ["0) Outra coisa"], r.stdout + r.stderr)

    # A route left on a `done` item is not an option (CS-5) but still waits on
    # the owner: the empty menu counts it, before the question.
    left = item("O-1", "done")
    left["human_pending"] = "validar à mão a tela O"
    wait = git_repo(base, "cs7-wait")
    queue(wait, "obra", [left])
    r = run(wait, "propose", "--repo", ".")
    lines = r.stdout.splitlines()
    check("CS-7: menu vazio conta o que espera o dono, antes da pergunta",
          r.returncode == 0 and len(lines) >= 2 and lines[-1] == QUESTION
          and lines[-2] == "mais 1 coisa espera por você", r.stdout + r.stderr)


def test_cs3_menu(base):
    d = git_repo(base, "cs3")
    for n in range(1, 13):
        write(d, f"docs/spec/s{n:02d}.md", SPEC.format(status="ready-to-build"))
    routed = []
    # the 3 routes "do not stop any candidate" (CS-3): they are left on done
    # items, so the queue is not stuck on the owner and they stay counted
    # (a queue where everything left waits on the owner is CS-5's case)
    for n, st in ((1, "done"), (2, "done"), (3, "done")):
        it = item(f"OBRA-{n}", st)
        it["human_pending"] = f"validar à mão a tela {n}"
        routed.append(it)
    queue(d, "obra", routed + [item("OBRA-5", "done")])
    write(d, ".claude/queues/_archive/velha/queue.yaml", yaml.safe_dump(
        {"schema_version": 2, "mode": "single-track", "queue": "velha",
         "source": "manual", "items": [item("VELHO-1", "done")]},
        allow_unicode=True))
    board = write(d, ".scratch/board.json", json.dumps({"cards": [
        # 3 cards that ARE in a queue (one only in an archived queue) and 2
        # that are not: the counts differ, so inverting the filter shows
        {"key": "OBRA-1", "status": "To Do"},
        {"key": "OBRA-5", "status": "Done"},
        {"key": "VELHO-1", "status": "Done"},
        {"key": "SOLTO-1", "status": "To Do"},
        {"key": "SOLTO-2", "status": "To Do"}]}))
    before = snapshot(d)
    r = run(d, "propose", "--repo", ".", "--board", str(board))
    check("CS-3: propose com --board sai 0", r.returncode == 0, r.stderr)
    lines = r.stdout.splitlines()
    heads = [l for l in lines if not l.startswith(" ")]
    check("CS-3: as opções 1 a 10, depois `0) Outra coisa`",
          [h.split(")")[0] for h in heads[:11]]
          == [str(n) for n in range(1, 11)] + ["0"]
          and heads[10] == "0) Outra coisa", repr(heads))
    check("CS-3: só a opção 1 traz (recomendado)",
          bool(heads) and heads[0].endswith("(recomendado)")
          and sum("(recomendado)" in l for l in lines) == 1, repr(heads))
    block = lines[:lines.index("0) Outra coisa")] if "0) Outra coisa" in lines \
        else []
    whys = [l for l in block if l.startswith("   ")
            and not l.startswith("   comando: ")]
    check("CS-3: cada uma das 10 opções tem uma linha de porquê",
          len(whys) == 10, repr(block))
    check("CS-3: a s11 e a s12 ficam fora do menu",
          "s11" not in r.stdout and "s12" not in r.stdout, r.stdout)
    after = heads[11:]
    check("CS-3: depois da opção 0 vêm só duas linhas", len(after) == 2,
          repr(after))
    if len(after) == 2:
        count, teach = after
        check("CS-3: a linha de contagem diz 2 de fora (12 - 10)",
              "2 candidatos ficaram de fora (12 - 10)" in count, count)
        check("CS-3: a linha de contagem diz 5 esperando o dono (3 + 2)",
              "mais 5 coisas esperam por você (3 pendências + 2 cards "
              "fora de fila)" in count, count)
        check("CS-3: a contagem não nomeia nenhuma delas",
              not any(k in count for k in ("OBRA", "SOLTO", "tela")), count)
        check("CS-3: a última linha ensina <n>r e <n>d",
              "<n>r" in teach and "<n>d" in teach, teach)
    j = json.loads(run(d, "propose", "--repo", ".", "--board", str(board),
                       "--json").stdout)
    check("CS-3: o JSON traz as 10 opções e as contagens",
          len(j["options"]) == 10 and j["total"] == 12 and j["left_out"] == 2
          and j["waiting"] == {"routes": 3, "loose_cards": 2, "total": 5},
          repr({k: v for k, v in j.items() if k != "options"}))
    check("CS-3: nenhum arquivo do repositório mudou", snapshot(d) == before)

    nb = run(d, "propose", "--repo", ".").stdout
    check("CS-3: sem --board, a contagem fica só nas pendências",
          "mais 3 coisas esperam por você (3 pendências)" in nb, nb)

    bad = run(d, "propose", "--repo", ".", "--board", ".scratch/nao-existe.json")
    check("CS-3: --board ilegível sai 2 e diz o arquivo",
          bad.returncode == 2 and "nao-existe.json" in bad.stderr,
          f"{bad.returncode} {bad.stderr}")

    one = git_repo(base, "cs3-one")
    write(one, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    solo = item("UM-1", "done")
    solo["human_pending"] = "validar à mão"
    queue(one, "um", [solo])
    text = run(one, "propose", "--repo", ".").stdout
    check("CS-3: com uma só coisa esperando, a contagem fala no singular",
          "mais 1 coisa espera por você (1 pendência)" in text, text)

    small = git_repo(base, "cs3-small")
    write(small, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    lines = run(small, "propose", "--repo", ".").stdout.splitlines()
    check("CS-3: sem nada de fora nem esperando, a opção 0 vem antes do "
          "ensino e não há linha de contagem",
          lines[-2:] == ["0) Outra coisa", lines[-1]] and "<n>r" in lines[-1],
          repr(lines))


def test_cs4_no_queue(base):
    """CS-4: a repo with no `.claude/queues` at all gets the same menu a repo
    with a finished queue gets: option 1 is the ready spec, with
    `/common:queue <name> --from-spec <file>`, and nothing is created."""
    bare = git_repo(base, "cs4-bare")
    write(bare, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    check("CS-4: o repositório de teste não tem `.claude`",
          not (bare / ".claude").exists())
    before = snapshot(bare)
    r = run(bare, "propose", "--repo", ".")
    check("CS-4: sem fila nenhuma, propose sai 0", r.returncode == 0, r.stderr)
    lines = r.stdout.splitlines()
    check("CS-4: a opção 1 é a especificação, recomendada",
          bool(lines) and lines[0]
          == "1) montar a fila da especificação upload (recomendado)",
          r.stdout)
    check("CS-4: o comando da opção 1 é /common:queue <nome> --from-spec",
          "   comando: /common:queue upload --from-spec docs/spec/upload.md"
          in lines, r.stdout)
    check("CS-4: o menu traz a opção 0 e a linha que ensina a responder",
          "0) Outra coisa" in lines and "<n>r" in lines[-1]
          and "<n>d" in lines[-1], r.stdout)
    opts, rj = options(bare)
    check("CS-4: no JSON a opção 1 vem da fonte spec",
          bool(opts) and opts[0]["source"] == "spec"
          and opts[0]["path"] == "docs/spec/upload.md" and len(opts) == 1,
          repr(opts) + rj.stderr)
    check("CS-4: chamar propose não cria `.claude` nem muda nada",
          snapshot(bare) == before and not (bare / ".claude").exists())

    done = git_repo(base, "cs4-done")
    write(done, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    queue(done, "antiga", [item("A-1", "done")])
    check("CS-4: o menu é o mesmo de um repositório com a fila terminada",
          run(done, "propose", "--repo", ".").stdout == r.stdout,
          run(done, "propose", "--repo", ".").stdout)


def test_cs5_stuck_queue(base):
    """CS-5: in a queue where everything left waits on the owner, option 1 is
    the closed question of the route that unblocks the most items (the item
    itself plus every open item that depends on it, directly or not), option
    2 the next one; a tie keeps the queue order. The routes that became
    options leave the count line, the others stay in it."""
    d = git_repo(base, "cs5")
    b = item("B", "pending")
    b["human_pending"] = "validar à mão a tela B"
    b["owner_question"] = "A tela B ficou certa?"
    a = item("A", "pending")
    a["human_pending"] = "rotacionar a senha do portal"
    a["owner_question"] = "Rotaciono a senha do portal?"
    a1 = item("A1", "pending")
    a1["blocked_by"] = ["A"]
    a2 = item("A2", "pending")
    a2["blocked_by"] = ["A1"]
    # B comes BEFORE A in the queue: sorting only by queue order would put B
    # first, so the count is what decides
    queue(d, "obra", [item("F-1", "done"), b, a, a1, a2])
    write(d, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    before = snapshot(d)
    r = run(d, "propose", "--repo", ".")
    check("CS-5: propose sai 0", r.returncode == 0, r.stderr)
    heads = [l for l in r.stdout.splitlines() if not l.startswith(" ")]
    check("CS-5: a opção 1 é a pergunta fechada da pendência de A",
          bool(heads) and heads[0]
          == "1) Rotaciono a senha do portal? (recomendado)", repr(heads))
    check("CS-5: a opção 2 é a pergunta fechada da pendência de B",
          len(heads) > 1 and heads[1] == "2) A tela B ficou certa?", repr(heads))
    check("CS-5: a especificação vem depois das pendências",
          len(heads) > 2 and heads[2].startswith("3) montar a fila da "
                                                 "especificação upload"),
          repr(heads))
    opts, rj = options(d)
    check("CS-5: o JSON diz quantos itens cada pendência destrava, e quais",
          bool(opts) and opts[0]["source"] == "pendencia"
          and opts[0]["unblocks"] == ["A", "A1", "A2"]
          and opts[1]["unblocks"] == ["B"], repr(opts) + rj.stderr)
    check("CS-5: o porquê da opção 1 diz quantos itens ela destrava",
          "destrava 3 itens da fila obra" in r.stdout, r.stdout)
    check("CS-5: o comando da opção 1 grava a resposta do dono no item A",
          '   comando: cepa queue answer obra A --answer "sim"'
          in r.stdout.splitlines(), r.stdout)
    check("CS-5: pendência que virou opção sai da contagem do rodapé",
          "esperam por você" not in r.stdout
          and "espera por você" not in r.stdout, r.stdout)
    check("CS-5: nenhum arquivo do repositório mudou", snapshot(d) == before)

    tie = git_repo(base, "cs5-tie")
    c = item("C", "pending")
    c["human_pending"] = "conferir C"
    c["owner_question"] = "C está certo?"
    e = item("E", "blocked")
    e["owner_question"] = "Libero E?"
    queue(tie, "empate", [c, e])
    heads = [l for l in run(tie, "propose", "--repo", ".").stdout.splitlines()
             if not l.startswith(" ")]
    check("CS-5: empate se resolve pela ordem da fila (C antes de E), e "
          "item travado também é pendência",
          heads[:2] == ["1) C está certo? (recomendado)", "2) Libero E?"],
          repr(heads))

    live = git_repo(base, "cs5-live")
    g = item("G", "pending")
    g["human_pending"] = "conferir G"
    g["owner_question"] = "G está certo?"
    queue(live, "viva", [g, item("H", "pending")])
    write(live, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    text = run(live, "propose", "--repo", ".").stdout
    check("CS-5: fila com item pronto não está travada no dono: a pendência "
          "fica só na contagem",
          "G está certo?" not in text
          and "mais 1 coisa espera por você (1 pendência)" in text, text)

    mixed = git_repo(base, "cs5-stuck-with-done-route")
    m0 = item("M0", "done")
    m0["human_pending"] = "validar à mão a tela antiga"
    m0["owner_question"] = "A tela antiga ficou certa?"
    m1 = item("M1", "pending")
    m1["human_pending"] = "conferir M1"
    m1["owner_question"] = "M1 está certo?"
    queue(mixed, "mista", [m0, m1])
    text = run(mixed, "propose", "--repo", ".").stdout
    check("CS-5: numa fila travada, a tarefa que sobrou em item concluído não "
          "vira opção e fica na contagem",
          text.splitlines()[0] == "1) M1 está certo? (recomendado)"
          and "A tela antiga ficou certa?" not in text
          and "mais 1 coisa espera por você (1 pendência)" in text, text)

    cyc = git_repo(base, "cs5-cycle")
    ca = item("CA", "pending")
    ca["blocked_by"] = ["CB", "CC"]
    cb = item("CB", "pending")
    cb["blocked_by"] = ["CA"]
    cc = item("CC", "pending")
    cc["human_pending"] = "conferir CC"
    cc["owner_question"] = "CC está certo?"
    # CA is read first: inside the cycle CB looks not-waiting for a moment,
    # and keeping that partial answer would call the queue not stuck
    queue(cyc, "ciclo", [ca, cb, cc])
    text = run(cyc, "propose", "--repo", ".").stdout
    check("CS-5: um ciclo em blocked_by não esconde a fila travada no dono",
          text.splitlines()[0] == "1) CC está certo? (recomendado)", text)

    late = git_repo(base, "cs5-done-route")
    k = item("K", "done")
    k["human_pending"] = "validar à mão"
    queue(late, "fim", [k])
    write(late, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    text = run(late, "propose", "--repo", ".").stdout
    check("CS-5: tarefa que sobrou em item concluído não destrava nada e "
          "fica só na contagem",
          text.splitlines()[0].startswith("1) montar a fila da especificação")
          and "mais 1 coisa espera por você (1 pendência)" in text, text)


def test_cs6_many_ready_queues(base):
    """CS-6: with two queues that have a ready item, option 1 runs all of them
    with the supervisor (`cepa run --all --until 06:00`, the name `cepa until`
    has today) and no "qual fila?" question shows up. One queue with a ready
    item, or a second queue whose only open item waits on the owner, is not
    "várias filas": no `--all` option."""
    d = git_repo(base, "cs6")
    queue(d, "obra", [item("O-1", "done"), item("O-2", "pending")])
    waits = item("C-1", "pending")
    waits["human_pending"] = "validar à mão a tela C"
    queue(d, "contratos", [waits, item("C-2", "pending"), item("C-3", "pending")])
    write(d, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    before = snapshot(d)
    r = run(d, "propose", "--repo", ".")
    check("CS-6: propose sai 0", r.returncode == 0, r.stderr)
    heads = [l for l in r.stdout.splitlines() if not l.startswith(" ")]
    check("CS-6: a opção 1 roda as filas com item pronto e é a recomendada",
          bool(heads) and heads[0].startswith("1) rodar ")
          and heads[0].endswith("(recomendado)"), repr(heads))
    opts, rj = options(d)
    check("CS-6: o comando da opção 1 é cepa run --all --until 06:00",
          bool(opts) and opts[0]["command"] == "cepa run --all --until 06:00",
          repr(opts and opts[0]) + rj.stderr)
    check("CS-6: o porquê da opção 1 nomeia as duas filas",
          bool(opts) and "obra" in opts[0]["why"]
          and "contratos" in opts[0]["why"], repr(opts and opts[0]))
    check("CS-6: a especificação continua no menu, depois",
          bool(opts) and len(opts) == 2 and opts[1]["source"] == "spec",
          repr(opts))
    check("CS-6: nenhuma pergunta 'qual fila?' aparece",
          "qual fila" not in r.stdout.lower()
          and "qual fila" not in rj.stdout.lower(), r.stdout)
    check("CS-6: nenhum arquivo do repositório mudou", snapshot(d) == before)

    one = git_repo(base, "cs6-one")
    queue(one, "obra", [item("O-1", "pending")])
    only = item("X-1", "pending")
    only["human_pending"] = "validar à mão"
    queue(one, "espera", [only])
    opts, rj = options(one)
    check("CS-6: com uma fila só de item pronto (a outra espera o dono), não "
          "há opção --all",
          opts is not None and not any("--all" in o["command"] for o in opts),
          repr(opts) + rj.stderr)


def test_cs11_one_ready_queue(base):
    """CS-11: with ONE live queue and a ready item B1, option 1 runs that
    queue with the supervisor (`cepa run <fila> --until 06:00`), its why is
    B1's why, and showing the menu (text or json) leaves `queue.yaml` byte for
    byte as it was, with B1 still `pending` and no reservation."""
    d = git_repo(base, "cs11")
    b1 = item("B1", "pending")
    b1["why"] = "o upload é o que o operador usa primeiro"
    qfile = queue(d, "obra", [item("B0", "done"), b1, item("B2", "pending")])
    write(d, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    before = snapshot(d)
    raw = qfile.read_bytes()
    r = run(d, "propose", "--repo", ".")
    check("CS-11: propose sai 0", r.returncode == 0, r.stderr)
    heads = [l for l in r.stdout.splitlines() if not l.startswith(" ")]
    check("CS-11: a opção 1 roda a fila e é a recomendada",
          bool(heads) and heads[0].startswith("1) rodar a fila obra")
          and heads[0].endswith("(recomendado)"), repr(heads))
    opts, rj = options(d)
    check("CS-11: o comando da opção 1 é cepa run obra --until 06:00",
          bool(opts) and opts[0]["command"] == "cepa run obra --until 06:00",
          repr(opts and opts[0]) + rj.stderr)
    check("CS-11: o porquê da opção 1 é o do item B1",
          bool(opts) and opts[0]["why"] == b1["why"], repr(opts and opts[0]))
    check("CS-11: a opção 1 não é --all",
          bool(opts) and "--all" not in opts[0]["command"], repr(opts))
    check("CS-11: a especificação continua no menu, depois",
          bool(opts) and len(opts) == 2 and opts[1]["source"] == "spec",
          repr(opts))
    r = run(d, "propose", "--repo", ".", "--detail", "1")
    check("CS-11: --detail 1 sai 0 e traz o comando",
          r.returncode == 0 and "cepa run obra --until 06:00" in r.stdout,
          r.stdout + r.stderr)
    check("CS-11: o detalhe diz que a rodada começa por B1 e conta os 2 prontos",
          "começando por B1 (2 itens prontos)" in r.stdout, r.stdout)
    check("CS-11: o queue.yaml está byte a byte igual", qfile.read_bytes() == raw)
    check("CS-11: nenhum arquivo do repositório mudou", snapshot(d) == before)
    plan = yaml.safe_load(raw)
    after = {i["id"]: i for i in plan["items"]}["B1"]
    check("CS-11: B1 continua pending, sem reserva",
          after["status"] == "pending" and not after.get("claimed_by"),
          repr(after))

    blank = git_repo(base, "cs11-blank-why")
    nowhy = item("N1", "pending")
    nowhy["why"] = ""
    queue(blank, "obra", [nowhy])
    opts, rj = options(blank)
    check("CS-11: item pronto sem porquê ganha um porquê que nomeia o item e a fila",
          bool(opts) and opts[0]["why"] == "N1 é o próximo item pronto da fila obra",
          repr(opts and opts[0]) + rj.stderr)

    late = git_repo(base, "cs11-none")
    queue(late, "obra", [item("B0", "done")])
    opts, rj = options(late)
    check("CS-11: fila sem item pronto não vira opção de rodar",
          opts is not None and not any(o["source"] == "rodar" for o in opts),
          repr(opts) + rj.stderr)


def test_cs8_detail(base):
    """CS-8: the detail of one option shows its source (with the file path),
    the full why, the exact command `R` runs and what that command changes;
    `--detail` alone names what waits on the owner outside the menu; an option
    past the end is an error that says how many there are. Nothing is written."""
    d = git_repo(base, "cs8")
    write(d, "docs/spec/upload.md", SPEC.format(status="ready-to-build"))
    write(d, ".claude/reminders", REMINDERS)
    # a route on a done item: waits on the owner, but is not an option
    routed = item("OBRA-1", "done")
    routed["human_pending"] = "validar à mão a tela de upload"
    queue(d, "obra", [routed])
    time.sleep(0.05)
    queue(d, "kairos", [item("K-1", "done"), item("K-2", "dropped")])
    board = write(d, ".scratch/board.json", json.dumps({"cards": [
        {"key": "OBRA-1", "status": "Done"},
        {"key": "SOLTO-7", "status": "To Do"}]}))
    before = snapshot(d)

    opts, r = options(d)
    check("CS-8: o menu de teste tem 3 opções (especificação, meta, "
          "descartados)", opts is not None
          and [o["source"] for o in opts] == ["spec", "meta", "descartados"],
          repr(opts) + r.stderr)
    if not opts or len(opts) != 3:
        return
    two = opts[1]

    r = run(d, "propose", "--repo", ".", "--detail", "2")
    check("CS-8: --detail 2 sai 0", r.returncode == 0, r.stderr)
    out = r.stdout
    check("CS-8: o detalhe traz o caminho do arquivo de onde a opção veio",
          ".claude/reminders" in out, out)
    check("CS-8: o detalhe traz o porquê completo", two["why"] in out, out)
    check("CS-8: o detalhe traz o comando exato que o R roda",
          two["command"] in out, out)
    check("CS-8: o detalhe diz o que o comando altera",
          "altera" in out.lower(), out)
    check("CS-8: o detalhe é só da opção 2, não do menu inteiro",
          opts[0]["command"] not in out and "0) Outra coisa" not in out, out)

    j = run(d, "propose", "--repo", ".", "--detail", "2", "--json")
    det = json.loads(j.stdout) if j.returncode == 0 else {}
    check("CS-8: --detail 2 --json devolve a opção 2 com fonte, caminho, "
          "porquê, comando e o que altera",
          det.get("n") == 2 and det.get("source") == "meta"
          and det.get("path") == ".claude/reminders"
          and det.get("why") == two["why"]
          and det.get("command") == two["command"]
          and bool(det.get("changes")) and det.get("changes") != two["why"],
          j.stdout + j.stderr)
    for n, o in enumerate(opts, 1):
        jj = run(d, "propose", "--repo", ".", "--detail", str(n), "--json")
        ch = json.loads(jj.stdout).get("changes") if jj.returncode == 0 else ""
        check(f"CS-8: a opção {n} ({o['source']}) diz o que o comando altera",
              bool(ch), jj.stdout + jj.stderr)
    one = json.loads(run(d, "propose", "--repo", ".", "--detail", "1",
                         "--json").stdout or "{}")
    check("CS-8: montar a fila da especificação altera o queue.yaml dela",
          ".claude/queues/upload/queue.yaml" in str(one.get("changes")),
          repr(one))
    three = json.loads(run(d, "propose", "--repo", ".", "--detail", "3",
                           "--json").stdout or "{}")
    check("CS-8: rever os descartados cria a fila de retomada",
          ".claude/queues/kairos-retomada/queue.yaml"
          in str(three.get("changes")), repr(three))

    r = run(d, "propose", "--repo", ".", "--detail", "--board", str(board))
    check("CS-8: --detail sem número sai 0", r.returncode == 0, r.stderr)
    out = r.stdout
    check("CS-8: --detail sem número nomeia a pendência que não virou opção",
          "OBRA-1" in out and "validar à mão a tela de upload" in out, out)
    check("CS-8: --detail sem número nomeia o card fora de fila",
          "SOLTO-7" in out, out)
    check("CS-8: --detail sem número não lista as opções do menu",
          not any(o["command"] in out for o in opts), out)
    nb = run(d, "propose", "--repo", ".", "--detail").stdout
    check("CS-8: sem --board, a lista fica só nas pendências",
          "OBRA-1" in nb and "SOLTO-7" not in nb, nb)

    r = run(d, "propose", "--repo", ".", "--detail", "11")
    check("CS-8: --detail 11 num menu de 3 opções sai com erro",
          r.returncode == 2, f"{r.returncode} {r.stdout}")
    check("CS-8: o erro diz quantas opções existem",
          "3 opções" in r.stderr, r.stderr)
    r = run(d, "propose", "--repo", ".", "--detail", "0")
    check("CS-8: --detail 0 (Outra coisa) não é opção numerada: erro",
          r.returncode == 2 and "3 opções" in r.stderr,
          f"{r.returncode} {r.stderr}")
    r = run(d, "propose", "--repo", ".", "--detail", "dois")
    check("CS-8: --detail com texto que não é número sai 2",
          r.returncode == 2, f"{r.returncode} {r.stderr}")
    check("CS-8: nenhum arquivo do repositório mudou depois das chamadas",
          snapshot(d) == before)

    r = run(d, "propose", "--repo", ".", "--detail", "2")
    check("CS-8: o detalhe abre com o número e o rótulo da opção",
          r.stdout.startswith(f"opção 2: {two['label']}"), r.stdout)
    r = run(d, "propose", "--repo", ".", "--detail", "11")
    check("CS-8: o erro diz o intervalo válido (1 a 3)",
          "(1 a 3)" in r.stderr, r.stderr)
    jl = run(d, "propose", "--repo", ".", "--detail", "--json", "--board",
             str(board))
    named = json.loads(jl.stdout) if jl.returncode == 0 else {}
    check("CS-8: --detail --json devolve as pendências e os cards pelo nome",
          [(x.get("queue"), x.get("id")) for x in named.get("routes", [])]
          == [("obra", "OBRA-1")] and named.get("loose_cards") == ["SOLTO-7"],
          jl.stdout + jl.stderr)
    bad = run(d, "propose", "--repo", ".", "--detail", "--board",
              ".scratch/nao-existe.json")
    check("CS-8: --detail com --board ilegível sai 2 e diz o arquivo",
          bad.returncode == 2 and "nao-existe.json" in bad.stderr,
          f"{bad.returncode} {bad.stderr}")

    # the other four sources: run-all, owner route, Epic cycle, BACKLOG.md
    o4 = git_repo(base, "cs8-other-sources")
    queue(o4, "obra", [item("O-1", "pending")])
    queue(o4, "contratos", [item("C-1", "pending")])
    stuck = item("E-1", "pending")
    stuck["human_pending"] = "validar à mão a tela E"
    queue(o4, "espera", [stuck])
    write(o4, "docs/epics/contratos.md", EPIC.format(status="pronta"))
    queue(o4, "contratos-c1", [item("C1-1", "done")],
          source="docs/epics/contratos.md, ciclo 1")
    write(o4, "BACKLOG.md", "# Backlog\n\n## ideia\n\ntexto\n")
    before4 = snapshot(o4)
    opts4, r = options(o4)
    srcs = [o["source"] for o in (opts4 or [])]
    check("CS-8: o segundo menu tem rodar, pendência, Epic e BACKLOG",
          srcs == ["rodar", "pendencia", "epic", "backlog"],
          repr(srcs) + r.stderr)
    want = {"rodar": ("obra", "contratos", "until/", "sem merge"),
            "pendencia": (".claude/queues/espera/queue.yaml", "commita"),
            "epic": (".claude/queues/contratos-c2/queue.yaml",),
            "backlog": (".claude/queues/", "BACKLOG.md")}
    for n, src in enumerate(srcs, 1):
        jj = run(o4, "propose", "--repo", ".", "--detail", str(n), "--json")
        ch = json.loads(jj.stdout).get("changes", "") if jj.returncode == 0 \
            else ""
        check(f"CS-8: o que altera a opção {src} nomeia o que ela toca",
              all(w in ch for w in want.get(src, ("?",))), repr(ch))
    check("CS-8: nenhum arquivo mudou no segundo repositório",
          snapshot(o4) == before4)

    empty = git_repo(base, "cs8-empty")
    r = run(empty, "propose", "--repo", ".", "--detail", "1")
    check("CS-8: sem opção nenhuma, --detail 1 sai 2 e diz 0 opções",
          r.returncode == 2 and "0 opções" in r.stderr,
          f"{r.returncode} {r.stderr}")
    r = run(empty, "propose", "--repo", ".", "--detail")
    check("CS-8: sem nada esperando, --detail sem número diz que nada espera",
          r.returncode == 0 and "nada" in r.stdout.lower(), r.stdout + r.stderr)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_cs1_epic_cycle(base)
        test_cs2_order(base)
        test_commands_and_filters(base)
        test_cs3_menu(base)
        test_cs4_no_queue(base)
        test_cs5_stuck_queue(base)
        test_cs6_many_ready_queues(base)
        test_cs11_one_ready_queue(base)
        test_cs7_no_source(base)
        test_cs8_detail(base)
        test_cs9_dropped_option_runs(base)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntodos ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
