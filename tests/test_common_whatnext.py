#!/usr/bin/env python3
"""Prose contract of /common:whatnext (spec proximo-passo-sem-fila, CS-10).

Run with `python3 tests/test_common_whatnext.py` (needs nothing installed).

Why it exists: the menu and its ordering come from code (`cepa queue propose`);
this command is only the thin layer that shows the menu and obeys the owner's
`<n>r` / `<n>d` / `<n>` / `0`. Rule in prose has no other test, so each clause
of the contract is checked on its own, by SENTENCE: a check passes only when
the words it needs sit in the same sentence, so an unrelated mention elsewhere
in the file cannot satisfy it, and deleting that one sentence turns it red.

What these tests do NOT prove: the menu itself (CS-1..CS-8, CS-11 test the
subcommand) nor that the agent obeys the prose.
"""

import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CMD = REPO / "common" / "commands" / "whatnext.md"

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


def main():
    for fn in (test_file_exists, test_shows_the_menu_untouched,
               test_showing_the_menu_is_inert, test_owner_answers,
               test_nothing_runs_before_the_owner):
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
