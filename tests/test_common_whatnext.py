#!/usr/bin/env python3
"""Prose contract of /common:whatnext (spec proximo-passo-sem-fila, CS-10).

Run with `python3 tests/test_common_whatnext.py` (needs nothing installed).

Why it exists: the menu and its ordering come from code (`cepa queue propose`);
this command is only the thin layer that shows the menu and obeys the owner's
`<n>r` / `<n>d` / `<n>` / `0`. Rule in prose has no other test, so each clause
of the contract is checked on its own, by SENTENCE: a check passes only when
the words it needs sit in the same sentence, so an unrelated mention elsewhere
in the file cannot satisfy it, and deleting that one sentence turns it red.

The last check runs the menu for real: in a throwaway git repo, the command
the prose names (`cepa queue propose`, through the `cepa` launcher) prints a
menu, `--detail <n>` prints for option n the same command the menu shows, and
every command the menu offers names a program or a command file that exists in
this repo. Without it the prose could point at a menu that does not exist.

What these tests do NOT prove: the ordering of the menu (CS-1..CS-8, CS-11
test the subcommand) nor that the agent obeys the prose.
"""

import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CMD = REPO / "common" / "commands" / "whatnext.md"
SPEC = REPO / "docs" / "spec" / "proximo-passo-sem-fila.md"
WORKFLOW = REPO / "docs" / "workflow.md"
OLD_NAMES = re.compile(r"cepa[ -](?:plan|until)\b")
BIN = REPO / "common" / "bin"
CEPA = BIN / "cepa"

READY_SPEC = """# Especificação: tela de upload

**Status:** ready-to-build

## Critérios de sucesso

### CS-1: a tela aceita PDF
**Surface:** ui
**Red test:** carregar um PDF mostra a lista.
"""

READY_QUEUE = """schema_version: 2
mode: single-track
queue: leitura
source: manual
items:
- id: L-1
  title: item L-1
  why: teste
  status: pending
  blocked_by: []
  human_pending: null
"""

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def sentences():
    """Body of the command (frontmatter dropped), one lowercase string per
    sentence, whitespace collapsed. Backticks stay: `<n>r` is matched as written."""
    if not CMD.is_file():
        return []
    text = CMD.read_text(encoding="utf-8")
    body = re.sub(r"\A---\n.*?\n---\n", "", text, count=1, flags=re.S)
    body = re.sub(r"^#+ .*$", "", body, flags=re.M)  # a heading is not part of a sentence
    flat = re.sub(r"\s+", " ", body)
    return [s.strip().lower() for s in re.split(r"(?<=[.!?])\s+", flat) if s.strip()]


def has(*needles):
    """Some single sentence contains every needle."""
    ns = [n.lower() for n in needles]
    return any(all(n in s for n in ns) for s in sentences())


def test_file_exists():
    check("o arquivo common/commands/whatnext.md existe", CMD.is_file(), str(CMD))
    if CMD.is_file():
        m = re.match(r"\A---\n(.*?)\n---\n", CMD.read_text(encoding="utf-8"), flags=re.S)
        head = m.group(1) if m else ""
        check("o frontmatter tem description, argument-hint e interaction",
              all(k in head for k in ("description:", "argument-hint:", "interaction:")))
        check("o título é /common:whatnext",
              "# /common:whatnext" in CMD.read_text(encoding="utf-8"))


def test_shows_the_menu_untouched():
    check("manda rodar o `cepa queue propose` e mostrar o menu",
          has("`cepa queue propose`", "menu", "as printed")
          or has("`cepa queue propose`", "menu", "verbatim"),
          "sem isso o comando não tem de onde tirar o menu")
    check("o menu sai sem reordenar nem renumerar",
          has("never reorder the menu", "never renumber"),
          "ordem e numeração vêm do código; reescrever o menu é o desvio que o teste existe para pegar")
    check("sem esconder opção nem recomendação própria",
          has("never hide", "never add a recommendation of your own"),
          "o dono vetou escolha do agente dentro do menu")


def test_showing_the_menu_is_inert():
    check("mostrar o menu não grava fila, não grava intenção e não executa",
          has("writes no queue", "records no intent", "executes nothing"),
          "Q13: o comando só indica o próximo passo")
    check("responde sempre, inclusive com fila que tem item pronto",
          has("always", "ready item"),
          "Q13: a fila com item pronto também recebe o menu")


def test_owner_answers():
    check("`<n>r` roda o comando que `--detail <n>` imprime, e nenhum outro",
          has("`<n>r`", "cepa queue propose --detail <n>", "no other"),
          "rodar um comando redigido pelo agente contorna o menu")
    check("`<n>r` roda na própria sessão",
          has("`<n>r`", "this same session"))
    check("um `cepa run` escolhido com `<n>r` começa em segundo plano",
          has("is a `cepa run` run, start it in the background"),
          "o run leva horas; em primeiro plano a sessão fica presa")
    check("o detalhe diz o comando exato e o que ele altera",
          has("`<n>d`", "exact command", "what that command changes"),
          "CS-8: o dono decide o `<n>r` sabendo o que muda")
    check("`d` sem número lista o que espera o dono e não virou opção",
          has("`d` without a number shows `cepa queue propose --detail`",
              "waits for the owner", "did not become an option"),
          "CS-8: `--detail` sem número é a lista do que ficou fora do menu")
    check("`<n>d` mostra o detalhe",
          has("`<n>d`", "shows the detail", "cepa queue propose --detail <n>"))
    check("`<n>` sozinho também mostra o detalhe, não roda",
          has("`<n>`", "alone", "detail", "does not run")
          or has("`<n>`", "alone", "detail", "never runs"),
          "um número digitado por engano não pode iniciar um cepa run de horas")
    check("número sozinho nunca inicia um run de horas",
          has("`<n>` alone", "never starts a run"),
          "o porquê da regra precisa ficar escrito ao lado dela")
    check("`0` faz a pergunta e a resposta abre /common:spec",
          has('"O que você quer ver funcionando aqui?"', "`0`", "/common:spec"),
          "a pergunta é o contrato do CS-7 e da opção Outra coisa")
    check("`0` traz sugestões tiradas da leitura do código",
          has("`0`", "suggestions", "reading the code"))


def test_nothing_runs_before_the_owner():
    check("nada é executado antes de um `<n>r` do dono",
          has("nothing is executed before", "`<n>r`", "owner"),
          "só o `<n>r` do dono executa")
    check("o comando nunca grava fila, intenção nem arquivo",
          has("never writes the queue", "session intent", "any file"),
          "Q13: quem grava é o comando que o `<n>r` roda")
    check("a fila que nasce de um run é gravada pelo comando rodado",
          has("the queue born from a run is written by the command that `<n>r` runs"))
    check("nunca edita a saída do propose",
          has("never edits the output of `cepa queue propose`"),
          "o menu é do código")
    check("nunca escolhe a opção pelo dono",
          has("never picks an option for the owner"),
          "o dono vetou a escolha do agente")


def names_something_that_exists(command):
    """`cepa <sub> ...` needs common/bin/cepa-<sub>; `/common:<x> ...` needs
    common/commands/<x>.md. Anything else is not a command this repo ships."""
    words = command.split()
    if len(words) >= 2 and words[0] == "cepa":
        return (BIN / f"cepa-{words[1]}").is_file()
    m = re.match(r"/common:([a-z0-9-]+)$", words[0]) if words else None
    if m:
        return (REPO / "common" / "commands" / f"{m.group(1)}.md").is_file()
    return False


def test_the_cited_menu_runs():
    cited = sorted(set(re.findall(r"`(cepa [a-z-]+ [a-z-]+)",
                                  CMD.read_text(encoding="utf-8"))
                       if CMD.is_file() else []))
    check("a prosa cita o `cepa queue propose`",
          "cepa queue propose" in cited, repr(cited))
    for c in cited:
        sub, verb = c.split()[1:3]
        helped = subprocess.run([sys.executable, str(BIN / f"cepa-{sub}"), verb,
                                 "--help"], capture_output=True, text=True,
                                stdin=subprocess.DEVNULL, timeout=60) \
            if names_something_that_exists(c) else None
        check(f"`{c}` existe neste repositório (o `--help` dele sai 0)",
              helped is not None and helped.returncode == 0,
              c if helped is None else helped.stderr)

    with tempfile.TemporaryDirectory() as base:
        d = Path(base) / "repo"
        d.mkdir()
        subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
        (d / "docs" / "spec").mkdir(parents=True)
        (d / "docs" / "spec" / "upload.md").write_text(READY_SPEC, encoding="utf-8")
        # two queues with a ready item: the menu offers `cepa run --all` (CS-6),
        # so the `cepa run` the prose starts in the background is exercised too
        for name in ("leitura", "escrita"):
            (d / ".claude" / "queues" / name).mkdir(parents=True)
            (d / ".claude" / "queues" / name / "queue.yaml").write_text(
                READY_QUEUE.replace("queue: leitura", f"queue: {name}"),
                encoding="utf-8")

        def cepa(*args):
            return subprocess.run(["sh", str(CEPA), "queue", "propose",
                                   "--repo", "."] + list(args),
                                  capture_output=True, text=True, cwd=str(d),
                                  stdin=subprocess.DEVNULL, timeout=60)

        menu = cepa()
        check("`cepa queue propose` roda de verdade e sai 0",
              menu.returncode == 0, menu.stderr)
        lines = menu.stdout.splitlines()
        offered = [l.split("comando: ", 1)[1] for l in lines
                   if l.startswith("   comando: ")]
        check("o menu de verdade tem opções numeradas, a 0 e a linha do <n>r/<n>d",
              len(offered) >= 2 and "0) Outra coisa" in lines
              and bool(lines) and "<n>r" in lines[-1] and "<n>d" in lines[-1],
              menu.stdout)
        check("o menu oferece rodar as filas prontas e montar a fila da especificação",
              any(c.startswith("/common:queue upload --from-spec") for c in offered)
              and any(c.startswith("cepa run --all") for c in offered),
              repr(offered))
        for c in offered:
            check(f"o comando oferecido `{' '.join(c.split()[:2]) if c.startswith('cepa ') else c.split()[0]}`"
                  " existe neste repositório",
                  names_something_that_exists(c), c)

        for n, expected in enumerate(offered, start=1):
            det = cepa("--detail", str(n))
            got = [l.split(": ", 1)[1] for l in det.stdout.splitlines()
                   if l.startswith(f"comando (o que o {n}r roda): ")]
            check(f"`--detail {n}` imprime o mesmo comando que o `{n}r` roda",
                  det.returncode == 0 and got == [expected],
                  det.stdout + det.stderr)

        alone = cepa("--detail")
        check("`--detail` sem número sai 0 (o que o `d` sozinho mostra)",
              alone.returncode == 0, alone.stderr)


def test_spec_uses_current_names():
    """The spec of this command names `cepa queue` and `cepa run`, the names
    the programs answer to today. Only three places keep the old names on
    purpose: the owner's own words (inside double quotes), the line listing the
    sources read when the spec was written, and the one note saying the rename
    happened."""
    stale = []
    for n, line in enumerate(SPEC.read_text(encoding="utf-8").splitlines(), 1):
        if line.startswith("**Fontes lidas:**") or line.startswith("- O renome de"):
            continue
        outside_quotes = re.sub(r'"[^"]*"', "", line)
        if OLD_NAMES.search(outside_quotes):
            stale.append(n)
    check("a especificação usa `cepa queue` e `cepa run` fora das falas do dono",
          not stale, f"linhas com o nome antigo: {stale}")


def test_workflow_routes_the_lost_owner_here():
    rows = [l for l in WORKFLOW.read_text(encoding="utf-8").splitlines()
            if l.startswith("|") and "no idea what to do" in l]
    check("o docs/workflow.md manda quem não sabe o que fazer para /common:whatnext",
          len(rows) == 1 and rows[0].rstrip().endswith("| `/common:whatnext` |"),
          repr(rows))


def main():
    for fn in (test_file_exists, test_shows_the_menu_untouched,
               test_showing_the_menu_is_inert, test_owner_answers,
               test_nothing_runs_before_the_owner, test_the_cited_menu_runs,
               test_spec_uses_current_names,
               test_workflow_routes_the_lost_owner_here):
        print(f"\n{fn.__name__}")
        fn()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s): {FAILURES}")
        return 1
    print("all green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
