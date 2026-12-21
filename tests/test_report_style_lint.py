#!/usr/bin/env python3
"""Tests of the report-format meter (common/hooks/report-style-lint.py).

The defect it measures (reported by the user on 2026-08-03): reports that
require two readings — internal jargon in the opening, mechanism before the result,
no point where it is possible to stop reading.

Guarantees:
  - a turn that CHANGED something + a report outside the format -> deviation recorded, and the
    warning shows up in the next UserPromptSubmit;
  - a report inside the format -> no warning;
  - a CONVERSATION turn (nothing changed) -> never measured, however bad it is;
  - a short report -> never measured (it is a note, not a report);
  - jargon in the technical detail block -> allowed; in the opening -> flagged;
  - hygiene ("clean tree", "updated memory") at the top -> flagged; the
    same sentence in the technical detail -> allowed;
  - the final list `### Decisões e próximos passos` is mandatory, is the last
    section, has list items (or "Nada pendente.") and stays outside the 200-word
    ceiling;
  - each item of the final list is numbered, asks a closed question and carries
    "Recomendo sim/não" -> an item that only names the subject is flagged;
  - everything the `Pra você:` announces appears as a numbered item at the end ("Nada
    pendente." only holds when the top says "nothing"), and every owner-task item
    ("Você ...") carries a command or file and "Pronto quando" — the report of
    2026-10-14 ("close the two human routes ... Nada pendente.") is blocked;
  - a reference code (E2, P1, CR2, PR8) used without a definition in the same
    message is flagged; defined inline on first mention, in a legend line, or
    inside backticks -> allowed (2026-10-31, fb-20261031-1);
  - a subagent's answer (sidechain) is never mistaken for the report;
  - the hook NEVER blocks: exit 0 in all cases.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "report-style-lint.py"

FAILURES = []
TMP = Path(tempfile.mkdtemp(prefix="report-style-"))
STATE = TMP / "state"
TELEM = TMP / "telemetry"

# The list at the end, mandatory since 2026-08-03. Since every completed-work
# report needs it, it enters all the fixtures; tests that measure ANOTHER
# thing must not fail for lack of it.
STEPS = ("\n\n### Decisões e próximos passos\n"
          "*Responda por número: sim, não, ou \"vamos falar\".*\n"
          "1. **Você roda `bin/install.sh --clean` agora?**\n"
          "   Onde: raiz do clone do cepa.\n"
          "   Comando:\n"
          "   ```\n"
          "   bin/install.sh --clean\n"
          "   ```\n"
          "   Pronto quando: o terminal imprime `instalado` e eu recebo o aviso "
          "de volta.\n"
          "   Recomendo **sim** — sem isso a mudança não vale.\n")


GOOD = ("O verificador de provas aceitava qualquer palavra fora de uma lista de "
       "proibidas, então um erro de digitação virava aprovação. Agora ele só "
       "aceita as palavras previstas para cada checagem, e recusa o resto.\n\n"
       "**Pra você:** nada pra decidir agora; precisa reinstalar pra valer.\n\n"
       "### Detalhe técnico\n"
       "O portão passou a comparar contra um enum fechado por nível; o dublê "
       "segue barrado e cada perturbação foi ao vermelho sozinha. " * 6
       + STEPS)

BAD = ("O portão agora falha fechado. Cada status é conferido contra o enum "
        "fechado do seu nível, não contra uma lista de proibidos. O coletor "
        "virou consciente do caminho para isso ser possível, e o dublê segue "
        "barrado como antes. A perturbação de cada garantia foi ao vermelho "
        "sozinha, o que mantém tudo load-bearing.\n\n"
        "Fiz também a parte do glossário e mexi na altitude do relato, "
        "porque o fio condutor pedia. " * 4)


def msg(role, content, sidechain=False, mtype="assistant", meta=False):
    row = {"type": mtype, "isSidechain": sidechain,
           "message": {"role": role, "content": content}}
    if meta:
        row["isMeta"] = True
    return row


def transcript(*rows) -> str:
    p = TMP / f"t{len(list(TMP.glob('t*.jsonl')))}.jsonl"
    p.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                 encoding="utf-8")
    return str(p)


def turn(report, changed=True, sidechain_extra=None):
    """A complete turn: user prompt, work, final report."""
    rows = [msg("user", [{"type": "text", "text": "faça a coisa"}], mtype="user")]
    if changed:
        rows.append(msg("assistant", [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "x.py"}}]))
    rows.append(msg("assistant", [{"type": "text", "text": report}]))
    if sidechain_extra:
        # AFTER the report on purpose: that is how a background subagent, which
        # finishes after the main answer, lands in the transcript.
        # A sidechain before the report proves nothing — the order would already solve it.
        rows.append(msg("assistant", [{"type": "text", "text": sidechain_extra}],
                        sidechain=True))
    return transcript(*rows)


def run(event, transcript_path="", session="s1", stop_hook_active=False):
    payload = json.dumps({"hook_event_name": event, "session_id": session,
                          "transcript_path": transcript_path, "cwd": str(TMP),
                          "stop_hook_active": stop_hook_active})
    env = dict(os.environ, CEPA_REPORT_STYLE_DIR=str(STATE),
               CEPA_TELEMETRY_DIR=str(TELEM))
    return subprocess.run([sys.executable, str(HOOK)], input=payload,
                          capture_output=True, text=True, env=env)


def block_reason(output: str) -> str:
    """The deviation text when the Stop blocks; empty string when it does not."""
    if not output.strip():
        return ""
    try:
        datum = json.loads(output)
    except json.JSONDecodeError:
        return ""
    return datum.get("reason", "") if datum.get("decision") == "block" else ""


def cycle(report, **kw):
    """Stop (measures and, if there is a deviation, blocks) followed by UserPromptSubmit.

    Returns the deviation text whichever path it comes by — block at the
    Stop (the normal since 2026-08-25) or warning on the next turn (recurrence).
    The cases below check WHAT the hook says, not through which door it says it.
    """
    r1 = run("Stop", turn(report, **kw))
    check(f"Stop sai com rc=0 mesmo bloqueando — {report[:24]!r}",
          r1.returncode == 0, f"rc={r1.returncode} {r1.stderr[:200]}")
    block = block_reason(r1.stdout)
    r2 = run("UserPromptSubmit")
    check("UserPromptSubmit nunca bloqueia (rc=0)", r2.returncode == 0,
          f"rc={r2.returncode}")
    return block or r2.stdout


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


# ── the case that motivated everything ─────────────────────────────────────
warning = cycle(BAD)
check("relatório com jargão na abertura → cobra o formato",
      "plain-report" in warning, repr(warning[:200]))
check("…e nomeia os termos que precisam de tradução",
      "portão" in warning and "falha fechado" in warning, repr(warning[:400]))
check("…e cobra a linha For you", "For you" in warning, repr(warning[:400]))

# ── the same content, inside the format ────────────────────────────────────
warning = cycle(GOOD)
check("relatório no formato → nenhum aviso", warning.strip() == "", repr(warning[:300]))

# ── jargon is allowed in the technical block ───────────────────────────────
check("jargão no detalhe técnico não é sinalizado",
      "portão" in GOOD and "dublê" in GOOD)

# ── conversation is never measured ─────────────────────────────────────────
warning = cycle(BAD, changed=False)
check("turno sem alteração → não mede, mesmo com relatório ruim",
      warning.strip() == "", repr(warning[:300]))

# ── a short note is never measured ─────────────────────────────────────────
warning = cycle("O portão agora falha fechado e o dublê segue barrado.")
check("relatório curto → não mede", warning.strip() == "", repr(warning[:300]))

# ── opening too long ───────────────────────────────────────────────────────
warning = cycle("Primeira frase de resultado. Segunda frase. Terceira frase. "
              "Quarta frase que já passou do limite. Quinta.\n\n"
              "**Pra você:** nada.\n\n### Detalhe técnico\n" + "x " * 90)
check("abertura com 5 frases → avisa", "frases" in warning, repr(warning[:300]))

# ── the Pra você is missing ────────────────────────────────────────────────
warning = cycle("Resultado dito de forma clara e sem termo interno nenhum, "
              "em uma frase só.\n\n### Detalhe técnico\n" + "x " * 90)
check("sem a linha For you → avisa", "For you" in warning, repr(warning[:300]))

# ── word ceiling before the technical part ─────────────────────────────────
warning = cycle("Resultado em uma frase clara.\n\n**Pra você:** nada.\n\n" +
              "palavra " * 210 + "\n\n### Detalhe técnico\nx")
check("mais de 200 palavras antes do detalhe técnico → avisa",
      "palavras antes do detalhe" in warning, repr(warning[:300]))

# ── abstraction in place of the fact (applies to the WHOLE text) ───────────
# The technical block was a free zone in v1, and that is exactly where the user
# found the three obscure sentences on 2026-08-03.
warning = cycle("Resultado dito de forma clara em uma frase.\n\n"
              "**Pra você:** nada.\n\n"
              "### Detalhe técnico\n"
              "O escopo virou um sinal mecânico e o aviso chega por um "
              "caminho indireto. " + "detalhe " * 70)
check("abstração DENTRO do detalhe técnico → avisa", "abstração" in warning,
      repr(warning[:300]))
check("…e cita as expressões encontradas",
      "sinal mecânico" in warning and "caminho indireto" in warning, repr(warning[:400]))

warning = cycle("Resultado dito de forma clara em uma frase.\n\n"
              "**Pra você:** nada.\n\n### Detalhe técnico\n" + "detalhe " * 90
              + STEPS)
check("detalhe técnico sem abstração → nenhum aviso", warning.strip() == "",
      repr(warning[:300]))

# ── hygiene reported as a result ───────────────────────────────────────────
# 2026-08-03: a report inside the format, and the user still asked
# "so what?" — four lines of it said the tree was left clean, that no
# worktree was left over and that the memory was updated.
warning = cycle("Os três cards que estavam presos passaram e foram para Done. "
              "A árvore de trabalho ficou limpa e nenhum worktree sobrou.\n\n"
              "**Pra você:** nada pra decidir. Memória atualizada.\n\n"
              "### Detalhe técnico\n" + "detalhe " * 90 + STEPS)
check("higiene na abertura → avisa", "higiene" in warning, repr(warning[:300]))
check("…e cita as frases encontradas",
      "árvore de trabalho limpa" in warning or "nenhum worktree" in warning,
      repr(warning[:400]))

warning = cycle("Os três cards que estavam presos passaram, agora com prova "
              "refeita do zero.\n\n**Pra você:** nada pra decidir.\n\n"
              "### Detalhe técnico\n"
              "Commit feito; a árvore de trabalho ficou limpa e nenhum "
              "worktree sobrou. " + "detalhe " * 80 + STEPS)
check("mesma higiene DENTRO do detalhe técnico → não avisa",
      warning.strip() == "", repr(warning[:300]))

# ── passive voice: density, not hunting ────────────────────────────────────
warning = cycle("Resultado dito de forma clara em uma frase.\n\n"
              "**Pra você:** nada.\n\n### Detalhe técnico\n"
              "O arquivo foi criado, o teste foi rodado, a regra é aplicada "
              "e a saída é verificada pelo hook. " + "detalhe " * 70)
check("quatro passivas → avisa", "passivas" in warning, repr(warning[:300]))

warning = cycle("Resultado dito de forma clara em uma frase.\n\n"
              "**Pra você:** nada.\n\n### Detalhe técnico\n"
              "O arquivo foi criado pelo hook. " + "detalhe " * 80 + STEPS)
check("uma passiva só → não avisa (é português normal)", warning.strip() == "",
      repr(warning[:300]))

# ── the list at the end ────────────────────────────────────────────────────
# User request on 2026-08-03: "at the end of each report, an objective list
# of decisions to be made or next steps to be followed".
BODY = ("Resultado dito de forma clara em uma frase.\n\n"
         "**Pra você:** um passo manual — lista no fim.\n\n"
         "### Detalhe técnico\n" + "detalhe " * 90)

warning = cycle(BODY)
check("sem a seção final → avisa", "Decisions and next steps" in warning,
      repr(warning[:300]))

warning = cycle(BODY + STEPS +
              "\n### Uma observação final\nnão devia existir aqui.\n")
check("seção final que não é a última → avisa",
      "não é a última seção" in warning, repr(warning[:400]))

warning = cycle(BODY + "\n\n### Decisões e próximos passos\n"
              "Precisa reinstalar e depois decidir se aperta.\n")
check("lista do fim escrita em prosa → avisa",
      "itens de lista" in warning, repr(warning[:400]))

warning = cycle(BODY.replace("um passo manual — lista no fim.",
                            "nada pra decidir.")
              + "\n\n### Próximos passos\nNada pendente.\n")
check("\"Nada pendente.\" satisfaz a lista", warning.strip() == "",
      repr(warning[:300]))

# The 200-word ceiling applies up to the technical detail; the list at the end does not enter
# it, not even when the report has no technical block at all.
warning = cycle("Resultado em uma frase clara.\n\n**Pra você:** um passo.\n\n"
              "### Decisões e próximos passos\n"
              + "- **Você faz —** rodar o install.\n" * 40)
check("lista longa sem bloco técnico → não estoura o teto",
      "palavras antes do detalhe" not in warning, repr(warning[:300]))

# ── each item is a closed question with a recommendation ───────────────────
# Second correction from the user on the same day: "what actually is the decision I have
# to make? The way it is, I need to interpret the text, access the card,
# understand the whole context". The real item he rejected is in the first case.
warning = cycle(BODY + "\n\n### Decisões e próximos passos\n"
              "1. **Decidir —** WEGO-1631, critério 6 (recusar pedido de "
              "documento com tipo nulo). Se não tiver opinião, mantenha e "
              "confira o volume em produção antes de implementar.\n")
check("item que nomeia o assunto sem perguntar → avisa",
      "pergunta fechada" in warning, repr(warning[:400]))

warning = cycle(BODY + "\n\n### Decisões e próximos passos\n"
              "1. **Mantenho no WEGO-1631 o critério que recusa pedido sem "
              "tipo de documento?** Ele passa a barrar os pedidos legados.\n")
check("pergunta sem recomendação → avisa", "I recommend" in warning,
      repr(warning[:400]))

warning = cycle(BODY + "\n\n### Decisões e próximos passos\n"
              "- **Você roda o install agora?** Recomendo **sim**.\n")
check("lista com marcador em vez de número → avisa",
      "numerada" in warning, repr(warning[:400]))

warning = cycle(BODY + "\n\n### Decisões e próximos passos\n"
              "*Responda por número: sim, não, ou \"vamos falar\".*\n"
              "1. **Mantenho no WEGO-1631 o critério que recusa pedido sem "
              "tipo de documento?**\n"
              "   Recomendo **sim** — é a sua regra \"sem tipo, não emite\".\n"
              "   Se **não**: tiro o critério 6 do card.\n\n"
              "2. **Rodo o prove-drain nos dois cards de In Review?** "
              "Recomendo **não** — a triagem roteou por evidência.\n")
check("item mastigado, com a recomendação na linha seguinte → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))

# ── the owner's task comes with the step by step (2026-10-15) ──────────────
# 2026-10-14: the Pra você said "close the two human routes ... and the seven
# holes of the RIPD" and the end said "Nada pendente." The owner: "What, after all, do
# I have to do? Give me the step by step."
TOP_14_10 = ("Resultado dito de forma clara em uma frase.\n\n"
              "**Pra você:** fechar as duas rotas humanas no `wego-digitacao-backend` "
              "(o comando do S3-port e a conferência dos 50 documentos) e os sete "
              "buracos do RIPD. Nada mais pendente comigo nesta sessão.\n\n"
              "### Detalhe técnico\n" + "detalhe " * 90)
warning = cycle(TOP_14_10 + "\n\n### Decisões e próximos passos\n\nNada pendente.\n")
check("14/10: Pra você com categorias + \"Nada pendente.\" → avisa",
      "For you" in warning and "item numerado" in warning, repr(warning[:400]))

warning = cycle(BODY.replace("um passo manual — lista no fim.", "nada pra decidir.")
              + "\n\n### Decisões e próximos passos\nNada pendente.\n")
check("Pra você \"nada\" + \"Nada pendente.\" → nenhum aviso",
      warning.strip() == "", repr(warning[:300]))

warning = cycle(BODY.replace("um passo manual — lista no fim.",
                            "nada pra decidir; um commit ficou na branch.")
              + "\n\n### Decisões e próximos passos\nNada pendente.\n")
check("Pra você \"nada ...; um commit\" + \"Nada pendente.\" → nenhum aviso",
      warning.strip() == "", repr(warning[:300]))

HEAD_T = ("Resultado dito de forma clara em uma frase.\n\n"
            "**Pra você:** uma tarefa sua — lista no fim.\n\n"
            "### Detalhe técnico\n" + "detalhe " * 90
            + "\n\n### Decisões e próximos passos\n")

warning = cycle(HEAD_T + "1. **Você confere os 50 documentos?** Recomendo **sim** — "
              "sem ela o S5 (a etapa de medir o acerto) não fecha.\n")
check("tarefa \"Você ...\" sem comando, arquivo nem Pronto quando → avisa",
      "passo a passo" in warning, repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Você roda o comando do S3-port?**\n"
              "   Onde: raiz do clone.\n"
              "   Comando:\n"
              "   ```\n"
              "   bin/ler-lote.sh --porta s3 inob/282243\n"
              "   ```\n"
              "   Pronto quando: o terminal imprime 20 lotes lidos.\n"
              "   Recomendo **sim** — destrava o S5 (a etapa de medir o acerto).\n")
check("tarefa com comando em bloco cercado + Pronto quando → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Você roda o script com linha em branco?**\n"
              "   Comando:\n"
              "   ```\n"
              "   bin/a.sh\n"
              "\n"
              "   bin/b.sh\n"
              "   ```\n"
              "   Pronto quando: o terminal imprime ok.\n"
              "   Recomendo **sim** — destrava o S5 (a etapa de medir o acerto).\n")
check("linha em branco dentro de bloco cercado não fecha o item → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Você preenche os sete campos do RIPD?**\n"
              "   Onde: docs/lgpd/ripd.md, seção 9.\n"
              "   Pronto quando: não sobra campo vazio; me diga \"RIPD pronto\".\n"
              "   Recomendo **sim** — dois campos só você sabe.\n")
check("tarefa com caminho de arquivo sem crase + Pronto quando → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Você confere os 50 documentos da amostra?**\n"
              "   Pronto quando: as 50 linhas têm a classe real preenchida.\n"
              "   Recomendo **sim** — sem ela o S5 (a etapa de medir o acerto) não fecha.\n")
check("tarefa sem comando nem arquivo, com Pronto quando → avisa \"comando ou arquivo\"",
      "comando ou arquivo" in warning, repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Você roda `bin/x.sh`?** Recomendo **sim** — destrava.\n")
check("tarefa com comando mas sem Pronto quando → avisa",
      "Done when" in warning, repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Mantenho o critério X?** Recomendo **sim** — "
              "é a sua regra de entrada.\n")
check("pergunta de mérito sem comando → nenhum aviso (regra só vale p/ \"Você\")",
      warning.strip() == "", repr(warning[:400]))

warning = cycle(HEAD_T + "1. **Rodo o prove-drain nos dois cards?** Recomendo "
              "**não** — a triagem roteou por evidência.\n")
check("trabalho meu esperando o vai, sem comando → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))

# ── a subagent's answer is not the report ──────────────────────────────────
warning = cycle(GOOD, sidechain_extra=BAD)
check("texto de subagente (sidechain) é ignorado", warning.strip() == "",
      repr(warning[:300]))

# ── the pending item is consumed only once ─────────────────────────────────
# A pending item only exists on the warning path (recurrence); the block fixes
# the text in the turn itself and leaves no note for the next turn.
run("Stop", turn(BAD), session="s-uma-vez", stop_hook_active=True)
first = run("UserPromptSubmit", session="s-uma-vez").stdout
second = run("UserPromptSubmit", session="s-uma-vez").stdout
check("aviso é entregue uma vez só", first.strip() != "" and second.strip() == "",
      repr(second[:200]))

# ── the tightening of 2026-08-25: the Stop blocks ──────────────────────────
r = run("Stop", turn(BAD), session="s-bloqueio")
check("relatório fora do formato → Stop devolve decision=block",
      block_reason(r.stdout) != "", repr(r.stdout[:200]))
check("…e o motivo manda reescrever agora, não no próximo turno",
      "Reescreva o relatório inteiro" in block_reason(r.stdout),
      repr(r.stdout[:400]))
check("…e não deixa pendência para o turno seguinte (o texto já foi corrigido)",
      run("UserPromptSubmit", session="s-bloqueio").stdout.strip() == "")

r = run("Stop", turn(GOOD), session="s-bloqueio-bom")
check("relatório no formato → Stop não bloqueia",
      block_reason(r.stdout) == "", repr(r.stdout[:200]))

# ── anti-loop lock: a rewrite that still deviates does not block again ─────
r = run("Stop", turn(BAD), session="s-loop", stop_hook_active=True)
check("parada já vinda de bloqueio → não bloqueia de novo",
      block_reason(r.stdout) == "", repr(r.stdout[:200]))
warning = run("UserPromptSubmit", session="s-loop").stdout
check("…e cai no caminho de aviso, no turno seguinte",
      "plain-report" in warning, repr(warning[:200]))

# ── session ended by the wrap-up (2026-10-16, fb-20261016-4) ───────────────
CMD_WRAP = ("<command-message>wrap-up</command-message>\n"
            "<command-name>/common:wrap-up</command-name>")
END_WRAP = ("Tudo integrado e enviado; o handoff está escrito.\n\n"
            "Safe to `exit`.")
NO_QUESTION = GOOD.replace(STEPS, "\n\n### Decisões e próximos passos\n"
                           "Nada pendente. Próxima sessão começa por X.\n")
assert NO_QUESTION != GOOD


def text(t, sidechain=False):
    return msg("assistant", [{"type": "text", "text": t}], sidechain=sidechain)


def multi_turn(opening, end_wrap, report, changed_final=False,
                sidechain_wrap=False):
    """wrap-up -> closing report -> "sim" -> final-turn report."""
    rows = [msg("user", [{"type": "text", "text": "wrap up"}], mtype="user")]
    if opening == "comando":
        rows[0] = msg("user", CMD_WRAP, mtype="user")
    elif opening == "skill":
        rows.append(msg("assistant", [{"type": "tool_use", "name": "Skill",
                                       "input": {"skill": "common:wrap-up"}}]))
    rows.append(msg("assistant", [{"type": "tool_use", "name": "Bash",
                                   "input": {"command": "git commit -m x"}}]))
    if end_wrap:
        rows.append(text(end_wrap, sidechain=sidechain_wrap))
    rows.append(msg("user", [{"type": "text", "text": "sim"}], mtype="user"))
    if changed_final:
        rows.append(msg("assistant", [{"type": "tool_use", "name": "Bash",
                                       "input": {"command": "git commit -m y"}}]))
    rows.append(text(report))
    return transcript(*rows)


r = run("Stop", multi_turn("comando", END_WRAP, GOOD), session="s-wrap-a")
check("(a) wrap-up + Safe to exit + metrics sem Edit com pergunta → bloqueia "
      "citando o wrap-up", "wrap-up" in block_reason(r.stdout),
      repr(r.stdout[:300]))
reason_a = block_reason(r.stdout)
check("(a) o bloqueio pós-wrap-up manda \"Nada pendente\", sem pedir pergunta",
      "Nothing pending" in reason_a
      and "uma pergunta fechada por item" not in reason_a, repr(reason_a[-300:]))

r = run("Stop", multi_turn("comando", END_WRAP, GOOD), session="s-wrap-aw",
        stop_hook_active=True)
check("(a2) Stop com stop_hook_active em sessão encerrada → não bloqueia",
      block_reason(r.stdout) == "", repr(r.stdout[:300]))
r2 = run("UserPromptSubmit", session="s-wrap-aw")
check("(a2) aviso do turno seguinte usa o formato de sessão encerrada",
      "Nothing pending" in r2.stdout
      and "uma pergunta fechada por item" not in r2.stdout, repr(r2.stdout[:400]))

r = run("Stop", multi_turn("comando", END_WRAP, NO_QUESTION), session="s-wrap-b")
check("(b) mesma sequência com \"Nada pendente.\" e Pra você nada → não bloqueia",
      block_reason(r.stdout) == "", repr(r.stdout[:300]))

r = run("Stop", multi_turn("comando", "Parei: conflito de merge em x.py.", GOOD),
        session="s-wrap-c")
check("(c) wrap-up sem Safe to exit (travou) → pergunta NÃO é barrada como pós-wrap-up",
      "wrap-up" not in block_reason(r.stdout), repr(r.stdout[:300]))

end_with_question = END_WRAP + "\n\n" + GOOD
r = run("Stop", multi_turn("comando", None, end_with_question, changed_final=True),
        session="s-wrap-d")
check("(d) o relatório do próprio wrap-up (Safe to exit + pergunta, com commit) → bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

rows_e = [msg("user", [{"type": "text", "text": "faça"}], mtype="user"),
          msg("user", CMD_WRAP, mtype="user", sidechain=True),
          text(END_WRAP, sidechain=True),
          msg("assistant", [{"type": "tool_use", "name": "Edit",
                             "input": {"file_path": "x.py"}}]),
          text(GOOD)]
r = run("Stop", transcript(*rows_e), session="s-wrap-e")
check("(e) wrap-up e Safe to exit só em sidechain → não encerra",
      "wrap-up" not in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", multi_turn("skill", END_WRAP, GOOD), session="s-wrap-f")
check("(f) invocação por tool_use Skill common:wrap-up → encerrada, bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

# ── telemetry ──────────────────────────────────────────────────────────────
events = []
for f in TELEM.glob("events-*.jsonl"):
    events += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]
check("cada medição vira evento de telemetria",
      any(e.get("event") == "report_style" for e in events), str(events[:2]))
check("…com relatório bom registrando zero desvios",
      any(e.get("event") == "report_style" and e.get("desvios") == 0 for e in events))
check("…e o evento diz se aquela medição bloqueou",
      any(e.get("event") == "report_style" and e.get("bloqueou") is True
          for e in events) and
      any(e.get("event") == "report_style" and e.get("bloqueou") is False
          for e in events), str([e.get("bloqueou") for e in events][:6]))

check("(g) telemetria carrega pos_wrap_up=true no caso (a)",
      any(e.get("event") == "report_style" and e.get("pos_wrap_up") is True
          and e.get("tipos") == ["pergunta-pos-wrap-up"] for e in events),
      str([(e.get("pos_wrap_up"), e.get("tipos")) for e in events][-6:]))
check("…e false nas medições comuns",
      any(e.get("event") == "report_style" and e.get("pos_wrap_up") is False
          for e in events))

# (h) Pra você announces something and the list says "Nada pendente." (no question)
ANNOUNCES = GOOD.replace("nada pra decidir agora; precisa reinstalar pra valer.",
                      "uma decisão sua, lista no fim.").replace(
    STEPS, "\n\n### Decisões e próximos passos\nNada pendente.\n")
assert ANNOUNCES != GOOD and "uma decisão sua" in ANNOUNCES
r = run("Stop", multi_turn("comando", END_WRAP, ANNOUNCES), session="s-wrap-h")
check("(h) pós-wrap-up com Pra você anunciando algo e \"Nada pendente.\" → bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

CLOSED = GOOD.replace(STEPS, "\n\n### Decisões e próximos passos\n"
                      "Nada pendente. Próxima sessão começa por X.\n")
r = run("Stop", multi_turn("comando", END_WRAP, CLOSED), session="s-wrap-h2")
check("(h2) pós-wrap-up com Pra você nada e \"Próxima sessão começa por X.\" → não bloqueia",
      block_reason(r.stdout) == "", repr(r.stdout[:300]))

# (h3) final turn CHANGED something (Edit): the pra-voce-sem-lista rule is
# suppressed after the wrap-up; only the closed-session message appears.
rows_h3 = [msg("user", CMD_WRAP, mtype="user"),
           msg("assistant", [{"type": "tool_use", "name": "Bash",
                              "input": {"command": "git commit -m x"}}]),
           text(END_WRAP),
           msg("user", [{"type": "text", "text": "sim"}], mtype="user"),
           msg("assistant", [{"type": "tool_use", "name": "Edit",
                              "input": {"file_path": "x.py"}}]),
           text(ANNOUNCES)]
r = run("Stop", transcript(*rows_h3), session="s-wrap-h3")
reason_h3 = block_reason(r.stdout)
check("(h3) pós-wrap-up com Edit, Pra você anunciando e \"Nada pendente.\" → "
      "bloqueia citando wrap-up, sem pra-voce-sem-lista",
      "wrap-up" in reason_h3 and "item numerado nenhum" not in reason_h3
      and "pra-voce-sem-lista" not in reason_h3, repr(r.stdout[:400]))

# ── a new request after "Safe to exit" reopens the session (2026-11-05) ────
NEW_ASK = "Agora faça a triagem da coluna To Do e me pergunte o que decidir"
EDIT = msg("assistant", [{"type": "tool_use", "name": "Edit",
                          "input": {"file_path": "x.py"}}])


def after_wrap(*tail):
    return transcript(msg("user", CMD_WRAP, mtype="user"),
                      msg("assistant", [{"type": "tool_use", "name": "Bash",
                                         "input": {"command": "git commit -m x"}}]),
                      text(END_WRAP), *tail)


def user(t):
    return msg("user", [{"type": "text", "text": t}], mtype="user")


def report_events():
    ev = []
    for f in TELEM.glob("events-*.jsonl"):
        ev += [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines()
               if l.strip()]
    return [e for e in ev if e.get("event") == "report_style"]


n_before = len(report_events())
r = run("Stop", after_wrap(user(NEW_ASK), EDIT, text(GOOD)), session="s-wrap-i")
check("(i) pedido novo após Safe to exit + Edit + relatório com pergunta → não bloqueia",
      block_reason(r.stdout) == "" and "wrap-up" not in r.stdout,
      repr(r.stdout[:300]))
ev_i = report_events()[n_before:]
check("(l) telemetria do caso (i) tem pos_wrap_up=false",
      bool(ev_i) and all(e.get("pos_wrap_up") is False for e in ev_i), str(ev_i))

cmd_next = ("<command-message>next</command-message>\n"
            "<command-name>/common:next</command-name>")
r = run("Stop", after_wrap(msg("user", cmd_next, mtype="user"), EDIT, text(GOOD)),
        session="s-wrap-i2")
check("(i2) slash command após Safe to exit reabre → não bloqueia",
      block_reason(r.stdout) == "" and "wrap-up" not in r.stdout,
      repr(r.stdout[:300]))

# (i3)/(i3b) Pra você ANNOUNCES something + closed question in the list: the
# only thing that could block it is the wrap-up rule.
ANNOUNCES_Q = GOOD.replace("nada pra decidir agora; precisa reinstalar pra valer.",
                           "uma decisão sua, lista no fim.")
assert ANNOUNCES_Q != GOOD and "uma decisão sua" in ANNOUNCES_Q and STEPS in ANNOUNCES_Q
r = run("Stop", after_wrap(user(NEW_ASK), EDIT, text(ANNOUNCES_Q)), session="s-wrap-i3")
check("(i3) pedido novo após Safe to exit + Pra você anunciando + pergunta fechada → não bloqueia nada",
      block_reason(r.stdout) == "" and "wrap-up" not in r.stdout and r.returncode == 0,
      repr(r.stdout[:300]))
r = run("Stop", after_wrap(user("sim"), EDIT, text(ANNOUNCES_Q)), session="s-wrap-i3b")
check("(i3b) mesmo relatório sem pedido novo (\"sim\") → bloqueia citando wrap-up",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(user("1. sim"), text(GOOD)), session="s-wrap-j")
check("(j) \"1. sim\" após Safe to exit não reabre → bloqueia citando wrap-up",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(user(NEW_ASK), EDIT, text("feito."),
                           msg("user", CMD_WRAP, mtype="user"), text(END_WRAP),
                           user("sim"), text(GOOD)), session="s-wrap-k")
check("(k) novo wrap-up + Safe to exit depois do pedido novo → fecha de novo, bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(user(NEW_ASK), EDIT, text("Safe to `exit`."),
                           user("sim"), text(GOOD)), session="s-wrap-o")
check("(o) Safe to exit sem novo wrap-up após pedido novo não fecha → não bloqueia citando wrap-up",
      "wrap-up" not in r.stdout, repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    msg("user", "Stop hook feedback:\n[report-style] relatório com pergunta fechada...",
        mtype="user", meta=True),
    user("sim"), text(GOOD)), session="s-wrap-m")
check("(m) linha isMeta de feedback do Stop hook não reabre → bloqueia citando wrap-up",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    msg("user", "Stop hook feedback:\n[report-style] relatório com pergunta fechada...",
        mtype="user"),
    user("sim"), text(GOOD)), session="s-wrap-m2")
check("(m2) feedback do Stop hook sem isMeta (só o prefixo) não reabre → bloqueia citando wrap-up",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    user("faça agora a triagem da coluna To Do"), EDIT, text("feito."),
    msg("user", CMD_WRAP, mtype="user"),
    msg("user", "# /common:wrap-up\n\nEnd-of-session one-shot ... Safe to exit ...",
        mtype="user", meta=True),
    text(END_WRAP), user("sim"), text(GOOD)), session="s-wrap-n")
check("(n) corpo isMeta do comando após o wrap-up não anula o fechamento → bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    msg("user", CMD_WRAP, mtype="user"),
    msg("user", "# /common:wrap-up\n\nEnd-of-session one-shot ... Safe to exit ...",
        mtype="user", meta=True),
    text(END_WRAP), user("sim"), text(GOOD)), session="s-wrap-n2")
check("(n2) sessão já fechada + /wrap-up de novo: corpo isMeta não zera o invoked → bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    msg("assistant", [{"type": "tool_use", "id": "t1", "name": "Bash",
                       "input": {"command": "git status"}}]),
    msg("user", [{"type": "tool_result", "tool_use_id": "t1", "content": "ok"}],
        mtype="user"),
    user("sim"), text(GOOD)), session="s-wrap-p")
check("(p) tool_result (user sem texto) não reabre → bloqueia citando wrap-up",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(
    msg("user", "# /common:metrics\n\nTelemetry report on the harness itself ...",
        mtype="user", meta=True),
    user("sim"), text(GOOD)), session="s-wrap-q")
check("(q) corpo isMeta de comando (sem prefixo Stop hook, não aceitação) não reabre → bloqueia",
      "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

for _sfx, _txt in (("r", "sim/ok"), ("r2", "sim;ok")):
    r = run("Stop", after_wrap(user(_txt), text(GOOD)), session="s-wrap-" + _sfx)
    check("(%s) \"%s\" é aceitação (separador / ou ;) → não reabre, bloqueia citando wrap-up" % (_sfx, _txt),
          "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

for _sfx, _txt in (("s", "Sim"), ("s2", "OK")):
    r = run("Stop", after_wrap(user(_txt), text(GOOD)), session="s-wrap-" + _sfx)
    check("(%s) \"%s\" (maiúscula) é aceitação → não reabre, bloqueia citando wrap-up" % (_sfx, _txt),
          "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

for _sfx, _txt in (("t", "sim - ok"), ("t2", "...")):
    r = run("Stop", after_wrap(user(_txt), text(GOOD)), session="s-wrap-" + _sfx)
    check("(%s) \"%s\" (token só de pontuação) não reabre → bloqueia citando wrap-up" % (_sfx, _txt),
          "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

# (u) machine rows landing as non-isMeta user rows with a plain-string content
# (fb-20261122-1): a finished background task, a system reminder and another
# session's message are not the owner talking and never reopen the session.
TASK_NOTIF = ("<task-notification>\n<task-id>b7k2x9</task-id>\n"
              "<tool-use-id>toolu_01Abc</tool-use-id>\n"
              "<output-file>/tmp/tasks/b7k2x9.output</output-file>\n"
              "<status>completed</status>\n"
              "<summary>Background command \"run tests\" completed (exit code 0)"
              "</summary>\n</task-notification>")
SYS_REMINDER = ("<system-reminder>\nThe task tools haven't been used recently."
                "\n</system-reminder>")
AGENT_MSG = ('<agent-message from="x">\nterminei a revisao, sem achados.'
             "\n</agent-message>")
for _sfx, _txt in (("u", TASK_NOTIF), ("u2", SYS_REMINDER), ("u3", AGENT_MSG)):
    r = run("Stop", after_wrap(msg("user", _txt, mtype="user"), text(GOOD)),
            session="s-wrap-" + _sfx)
    check("(%s) linha de máquina (%s) após Safe to exit não reabre → bloqueia citando wrap-up"
          % (_sfx, _txt[1:14]),
          "wrap-up" in block_reason(r.stdout), repr(r.stdout[:300]))

r = run("Stop", after_wrap(msg("user", TASK_NOTIF, mtype="user"), user(NEW_ASK),
                           EDIT, text(GOOD)), session="s-wrap-u4")
check("(u4) notificação seguida de pedido real do dono + Edit reabre → não bloqueia",
      block_reason(r.stdout) == "" and "wrap-up" not in r.stdout,
      repr(r.stdout[:300]))

# ── the prose that sustains the rule says what the hook charges ────────────
def read_rel(rel):
    return (REPO / rel).read_text(encoding="utf-8")

pr = read_rel("common/skills/plain-report/SKILL.md")
check("spec: plain-report tem o título \"Depois do wrap-up\"",
      any(l.startswith("#") and "Depois do wrap-up" in l for l in pr.splitlines()))
check("spec: plain-report manda \"Nothing pending. Próxima sessão começa por\"",
      "Nothing pending. Próxima sessão começa por" in pr)

mt = read_rel("common/commands/metrics.md")
check("spec: metrics.md trata \"sessão já encerrada\" e cita pergunta-pos-wrap-up",
      "session already closed" in mt and "Safe to exit" in mt
      and "pergunta-pos-wrap-up" in mt)

wu = read_rel("common/commands/wrap-up.md")
check("spec: wrap-up.md cita pergunta-pos-wrap-up e \"Próxima sessão começa por\"",
      "pergunta-pos-wrap-up" in wu and "Próxima sessão começa por" in wu)

dy = read_rel("common/skills/default-yes/SKILL.md")
sec = dy.split("## Keep the thread of the session", 1)[-1].split("\n## ", 1)[0]
check("spec: default-yes, seção \"Keep the thread of the session\" tem \"After the wrap-up\"",
      "## Keep the thread of the session" in dy and "After the wrap-up" in sec)

# ── English labels (interface-in-english, 2026-10-23) ──────────────────────
# The lint accepts the new labels and the old ones; the message orders writing the new ones.
STEPS_EN = ("\n\n### Decisions and next steps\n"
             "*Answer by number: yes, no, or \"let's talk\".*\n"
             "1. **Do you run `bin/install.sh --clean` now?**\n"
             "   Where: root of the cepa clone.\n"
             "   Command:\n"
             "   ```\n"
             "   bin/install.sh --clean\n"
             "   ```\n"
             "   Done when: the terminal prints `installed`.\n"
             "   I recommend **yes** — without it the change does not apply.\n")
GOOD_EN = GOOD.replace(STEPS, STEPS_EN).replace(
    "**Pra você:**", "**For you:**").replace("### Detalhe técnico", "### Technical detail")
check("EN: relatório com For you / Technical detail / Decisions and next steps / "
      "I recommend yes → nenhum aviso", cycle(GOOD_EN).strip() == "", cycle(GOOD_EN)[:300])
check("EN: BOM_EN não tem nenhum rótulo pt-BR (o teste prova a leitura em inglês)",
      not any(x in GOOD_EN for x in ("Pra você", "Detalhe técnico", "Decisões", "Recomendo")))
# mixed (old label at the top, new at the end) also passes
MIXED = GOOD.replace(STEPS, STEPS_EN)
check("EN+pt-BR misto → nenhum aviso", cycle(MIXED).strip() == "", cycle(MIXED)[:300])
check("pt-BR antigo continua passando → nenhum aviso", cycle(GOOD).strip() == "",
      cycle(GOOD)[:300])

warning = cycle(GOOD_EN.replace("**For you:**", "Resumo:"))
check("EN: sem a linha For you → avisa citando o rótulo novo",
      "`**For you:**`" in warning, repr(warning[:300]))
warning = cycle(GOOD_EN.replace(STEPS_EN, ""))
check("EN: sem a seção final → avisa citando Decisions and next steps",
      "### Decisions and next steps" in warning, repr(warning[:300]))
warning = cycle(GOOD_EN.replace("   I recommend **yes** — without it the change does not apply.\n", ""))
check("EN: item sem I recommend → avisa (RECOMENDACAO lê o inglês)",
      "I recommend yes/no" in warning and "item-sem-recomendacao" not in warning
      and "não trazem" in warning, repr(warning[:300]))
warning = cycle(GOOD_EN.replace("Do you run", "You run").replace(
    "   Done when: the terminal prints `installed`.\n", ""))
check("EN: tarefa \"You ...\" sem Done when → avisa (ITEM_VOCE lê o inglês)",
      "Done when" in warning, repr(warning[:300]))
warning = cycle(GOOD_EN.replace("Do you run", "Run").replace(
    "   Done when: the terminal prints `installed`.\n", ""))
check("EN: item que não é \"You ...\" não exige Done when", "Done when" not in warning,
      repr(warning[:300]))
check("EN: For you \"nothing\" + \"Nothing pending.\" → nenhum aviso",
      cycle(GOOD_EN.replace("nada pra decidir agora; precisa reinstalar pra valer.",
                           "nothing to decide.")
            .replace(STEPS_EN, "\n\n### Decisions and next steps\nNothing pending.\n")
            ).strip() == "")
warning = cycle(GOOD_EN.replace("nada pra decidir agora; precisa reinstalar pra valer.",
                             "one manual step.").replace(
    STEPS_EN, "\n\n### Decisions and next steps\nNothing pending.\n"))
check("EN: For you anunciando + Nothing pending. → pra-voce-sem-lista",
      "item numerado" in warning and "For you" in warning, repr(warning[:400]))

# ── reference code without a legend (2026-10-31, fb-20261031-1) ───────────
CODED = GOOD.replace(
    "nada pra decidir agora; precisa reinstalar pra valer.",
    "uma decisão — lista no fim.").replace(
    STEPS,
    "\n\n### Decisões e próximos passos\n"
    "1. **Mantenho E2 como recomendação de P1, com a comparação reescrita "
    "por PR8?**\n   Recomendo **sim** — nenhuma lente derrubou E2.\n")
warning = cycle(CODED)
check("código sem legenda na lista final → codigo-sem-legenda",
      "sem legenda" in warning and "E2" in warning and "PR8" in warning,
      repr(warning[:400]))
LEGEND = ("\n\nLegenda:\n- **E2**: exportar o XML pelo Konsist\n"
          "- **P1**: a proposta de construir a camada 1 primeiro\n"
          "| PR8 | a comparação entre os dois caminhos reescrita pela lente de produto |\n")
warning = cycle(CODED.replace("\n\n### Decisões", LEGEND + "\n\n### Decisões"))
check("mesmos códigos com legenda na mensagem → nenhum aviso sobre código",
      "sem legenda" not in warning, repr(warning[:400]))
warning = cycle(CODED.replace("Mantenho E2 como", "Mantenho E2 (exportar o XML "
                              "pelo Konsist) como")
                .replace("por PR8?", "por PR8 (a lente de produto)?")
                .replace("de P1,", "de P1 (construir a camada 1 primeiro),"))
check("definição inline na primeira menção basta",
      "sem legenda" not in warning, repr(warning[:400]))
warning = cycle(CODED.replace("E2", "`E2`").replace("P1", "`P1`")
                .replace("PR8", "`PR8`"))
check("código entre crases é código, não rótulo → não cobra",
      "sem legenda" not in warning, repr(warning[:400]))
warning = cycle(GOOD.replace("por nível;", "por nível (S3, MD5, L4, UTF8);"))
check("S3, MD5, L4, UTF8 não são códigos de referência",
      "sem legenda" not in warning, repr(warning[:400]))

# ── the batch of 2026-10-31: no edit in the turn, eight inline parentheses ──
BATCH = ("Aqui estão, para responder em lote. Cada resposta vai para a seção 12 "
         "do documento antes do commit.\n\n"
         "1. Mantenho E2 (Digitação como primeira fatia) como recomendação de P1 "
         "(o nome do produto), reescrevendo a comparação com E1 e E3 como manda "
         "a PR8? Recomendo sim: nenhuma lente derrubou E2.\n"
         "2. Inverto P2 (o caminho de integração) de C1 (a WeGo entrega JSON) "
         "para C2 (a WeGo gera o XML)? Recomendo sim: C2 usa o adapter.\n"
         "3. O código das fases F2 a F6 (conferência, criação, envio) nasce num "
         "repositório só da ferramenta? Recomendo sim: evita três backends.\n"
         "4. Confiro na amostra se a guia traz valor por procedimento? Recomendo "
         "sim: o XSD exige o valor.\n" + "Depois das quatro, o sim continua pendente. " * 6)
warning = cycle(BATCH, changed=False)
check("turno sem edição + lista de decisões com código indefinido → mede",
      "sem legenda" in warning and "PR8" in warning and "E1" in warning,
      repr(warning[:400]))
check("…e cobra bloco de legenda quando há mais de 3 códigos só entre parênteses",
      "legenda-inline" not in warning and "Legenda:" in warning, repr(warning[:600]))
check("…sem cobrar o resto do formato num turno que não alterou nada",
      "For you" not in warning and "abertura" not in warning, repr(warning[:600]))
BATCH_LEGEND = BATCH.replace("\n\n1. ", "\n\nLegenda:\n"
    "- **E1**: a fatia de conferência\n- **E2**: Digitação como primeira fatia\n"
    "- **E3**: a fatia de envio\n- **P1**: o nome do produto\n"
    "- **P2**: o caminho de integração\n- **PR8**: a proposta de reescrever a comparação\n"
    "- **C1**: a WeGo entrega JSON\n- **C2**: a WeGo gera o XML\n"
    "- **F2**: conferência\n- **F6**: anexos\n\n1. ")
warning = cycle(BATCH_LEGEND, changed=False)
check("mesma lista com bloco Legenda → nenhum aviso",
      warning.strip() == "", repr(warning[:400]))
warning = cycle(BATCH.replace("Recomendo sim", "assim"), changed=False)
check("turno sem edição e sem lista de decisões → segue não medido",
      warning.strip() == "", repr(warning[:300]))

# ── interview turn (epic and spec) is spared; anything else is measured ────
INTERVIEW = ("Entendi a ideia: a pessoa quer que o verificador pare de aceitar "
             "qualquer palavra fora da lista, e eu registrei isso no documento "
             "como a primeira resposta da rodada. Falta decidir como tratar o "
             "erro de digitação, porque hoje ele vira aprovação e ninguém "
             "percebe, e também se a recusa deve parar o fluxo inteiro ou só "
             "avisar quem escreveu a checagem, o que muda bastante o custo "
             "para quem usa no dia a dia do projeto.\n\n"
             "Devo recusar a palavra desconhecida e parar o fluxo? "
             "Recomendo sim, porque um erro de digitação aprovado em silêncio "
             "é pior que uma parada visível.")


def interview(*actions):
    rows = [msg("user", [{"type": "text", "text": "me entreviste"}], mtype="user")]
    for name, inp in actions:
        rows.append(msg("assistant", [{"type": "tool_use", "name": name, "input": inp}]))
    rows.append(msg("assistant", [{"type": "text", "text": INTERVIEW}]))
    r = run("Stop", transcript(*rows))
    block = block_reason(r.stdout)
    run("UserPromptSubmit")
    return block


check("MIN_WORDS: a fala da entrevista é longa o bastante para ser medida",
      len(INTERVIEW.split()) >= 80, str(len(INTERVIEW.split())))
check("entrevista escreve só docs/spec/<slug>.md → poupada",
      interview(("Write", {"file_path": "docs/spec/minha-ideia.md"})).strip() == "")
check("entrevista escreve só docs/epics/x.md → segue poupada",
      interview(("Edit", {"file_path": "docs/epics/x.md"})).strip() == "")
check("docs/spec/ + src/x.py → não poupada",
      interview(("Write", {"file_path": "docs/spec/minha-ideia.md"}),
                ("Edit", {"file_path": "src/x.py"})).strip() != "")
check("docs/spec/ + git commit → não poupada",
      interview(("Write", {"file_path": "docs/spec/minha-ideia.md"}),
                ("Bash", {"command": "git commit -m x"})).strip() != "")
check("docs/specs/x.md (plural) → não poupada",
      interview(("Write", {"file_path": "docs/specs/x.md"})).strip() != "")
check("docs/spec/x.yaml (extensão errada) → não poupada",
      interview(("Write", {"file_path": "docs/spec/x.yaml"})).strip() != "")
check("docs/spec/sub/x.md → não poupada",
      interview(("Write", {"file_path": "docs/spec/sub/x.md"})).strip() != "")

# ── corrupted entry does not take down the turn ────────────────────────────
r = run("Stop", str(TMP / "nao-existe.jsonl"))
check("transcript ausente → rc=0", r.returncode == 0, f"rc={r.returncode}")
r = subprocess.run([sys.executable, str(HOOK)], input="{lixo",
                   capture_output=True, text=True)
check("payload ilegível → rc=0", r.returncode == 0, f"rc={r.returncode}")

# ── a new decision list over an unanswered one must say it replaces it ───
# (2026-11-21, feedback fb-20261110-2, lista-de-decisoes-substituida-declarada)
CAT_SUBST = "lista-substituida-sem-aviso"
HEAD_STEPS = "### Decisões e próximos passos\n"
GOOD_SUBST = GOOD.replace(
    HEAD_STEPS, HEAD_STEPS + "Esta lista substitui a anterior; vale o "
    "item 1, que continua o mesmo.\n")
assert GOOD_SUBST != GOOD
NOTIF = msg("user", "<task-notification>\n<task-id>abc</task-id>\n"
            "<status>completed</status>\n</task-notification>", mtype="user")
XSESSION = msg("user", [{"type": "text", "text":
               '<cross-session-message from="outra">terminei o item</cross-session-message>'}],
               mtype="user")
HOOK_BLOCK = msg("user", "Stop hook feedback:\nSeu relatório final saiu do "
                 "formato `plain-report`:\n  - falta a linha `**For you:**`\n"
                 "Reescreva o relatório inteiro.", mtype="user")
TOOL_RESULT = msg("user", [{"type": "tool_result", "tool_use_id": "t1",
                            "content": "ok"}], mtype="user")


def subst(*rows, session):
    r = run("Stop", transcript(user("faça a coisa"), *rows), session=session)
    return block_reason(r.stdout)


def has_subst(reason):
    return "substitui" in reason and "anterior" in reason


check("(a) lista, notificação, lista sem a linha → bloqueia pedindo a linha",
      has_subst(subst(text(GOOD), NOTIF, text(GOOD), session="s-sub-a")))
check("(a2) lista, mensagem de outra sessão, lista sem a linha → bloqueia",
      has_subst(subst(text(GOOD), XSESSION, text(GOOD), session="s-sub-a2")))
check("(a3) tool_result entre as listas não é resposta → bloqueia",
      has_subst(subst(text(GOOD), TOOL_RESULT, text(GOOD), session="s-sub-a3")))
check("(b) mesma situação com 'Esta lista substitui a anterior' → não pede a linha",
      not has_subst(subst(text(GOOD), NOTIF, text(GOOD_SUBST), session="s-sub-b")))
check("(c) lista, resposta real do dono, lista → não pede a linha",
      not has_subst(subst(text(GOOD), user("1. sim"), text(GOOD), session="s-sub-c")))
check("(d) lista, só o bloqueio do próprio hook, reescrita → isenta",
      not has_subst(subst(text(GOOD), HOOK_BLOCK, text(GOOD), session="s-sub-d")))
check("(e) lista, bloqueio, reescrita, notificação, lista sem a linha → bloqueia",
      has_subst(subst(text(GOOD), HOOK_BLOCK, text(GOOD), NOTIF, text(GOOD),
                      session="s-sub-e")))
check("(e2) lista, notificação, bloqueio, reescrita → não isenta (houve não-dono)",
      has_subst(subst(text(GOOD), NOTIF, HOOK_BLOCK, text(GOOD), session="s-sub-e2")))
NADA = ("O trabalho terminou e não sobrou nada para você decidir agora. " * 4
        + "\n\n**Pra você:** nada.\n\n### Detalhe técnico\n"
        + "Tudo foi conferido com os testes do próprio módulo. " * 12
        + "\n\n### Decisões e próximos passos\nNada pendente.\n")
check("(f) mensagem anterior com 'Nada pendente.' não conta como lista → não pede",
      not has_subst(subst(text(NADA), NOTIF, text(GOOD), session="s-sub-f")))
READ_ONLY = msg("assistant", [{"type": "tool_use", "name": "Bash",
                               "input": {"command": "ls docs"}}])
check("(g) turno só de lista, com leitura (Bash só de leitura) no turno → bloqueia",
      has_subst(subst(text(GOOD), NOTIF, READ_ONLY, text(GOOD), session="s-sub-g")))
check("(h) linha isMeta entre as listas não é resposta → bloqueia",
      has_subst(subst(text(GOOD), msg("user", "corpo de skill injetado",
                                      mtype="user", meta=True),
                      text(GOOD), session="s-sub-h")))
check("(i) 'This list replaces the previous one' é aceito",
      not has_subst(subst(text(GOOD), NOTIF, text(GOOD.replace(
          HEAD_STEPS, HEAD_STEPS + "This list replaces the previous one.\n")),
          session="s-sub-i")))
check("(i2) 'replaces the previous list' é aceito",
      not has_subst(subst(text(GOOD), NOTIF, text(GOOD.replace(
          HEAD_STEPS, HEAD_STEPS + "Note: replaces the previous list.\n")),
          session="s-sub-i2")))
check("(j) primeira lista da conversa → nada a fazer",
      not has_subst(subst(text(GOOD), session="s-sub-j")))
check("(k) com Edit no turno também bloqueia",
      has_subst(subst(text(GOOD), NOTIF, EDIT, text(GOOD), session="s-sub-k")))
# review fixes: the list-only gate keeps the old measurements untouched
LISTONLY = ("Separei os pontos que dependem de você e deixei cada um como uma "
            "pergunta curta, para a resposta caber em uma palavra só. " * 3
            + "\n\n**Pra você:** 2 perguntas.\n\n### Detalhe técnico\n"
            + "Nada foi alterado neste turno; só reuni o que estava aberto. " * 8
            + "\n\n### Decisões e próximos passos\n"
            "1. Mato o PR8 e o E1 antigos?\n"
            "2. Apago o branch E3?\n")
_ev_before_m = len(report_events())
check("(m) lista sem recomendação, sem lista anterior → nenhum bloqueio",
      block_reason(run("Stop", transcript(user("o que falta?"), text(LISTONLY)),
                       session="s-sub-m").stdout) == "")
check("(m1) ... e nenhum evento de telemetria (turno que nunca foi medido)",
      len(report_events()) == _ev_before_m,
      f"{len(report_events()) - _ev_before_m} evento(s) novo(s)")
reason_m2 = subst(text(GOOD), NOTIF, text(LISTONLY), session="s-sub-m2")
check("(m2) lista sem recomendação sobre lista anterior sem resposta → só a categoria nova",
      has_subst(reason_m2) and "legenda" not in reason_m2
      and "código de referência" not in reason_m2, repr(reason_m2[:300]))

# review fixes: the replacement line must be in the closing section
IN_DETAIL = GOOD.replace("### Detalhe técnico\n", "### Detalhe técnico\n"
                         "O novo parser substitui o anterior. ")
assert IN_DETAIL != GOOD
check("(n) 'substitui o anterior' só no detalhe técnico → continua bloqueando",
      has_subst(subst(text(GOOD), NOTIF, text(IN_DETAIL), session="s-sub-n")))

# review fixes: an owner's slash command lands as <command-message>
CMD_ROW = msg("user", "<command-message>common:next</command-message>\n"
              "<command-name>/common:next</command-name>", mtype="user")
check("(o) comando do dono (<command-message>) entre as listas é resposta → não pede",
      not has_subst(subst(text(GOOD), CMD_ROW, text(GOOD), session="s-sub-o")))

# review fixes: closed session (wrap-up) never gets the new category
rows_p = [msg("user", CMD_WRAP, mtype="user"),
          msg("assistant", [{"type": "tool_use", "name": "Bash",
                             "input": {"command": "git commit -m x"}}]),
          text(GOOD), text(END_WRAP), TOOL_RESULT, text(GOOD)]
check("(p) sessão fechada pelo wrap-up + nova lista → categoria nova não aparece",
      not has_subst(block_reason(run("Stop", transcript(*rows_p),
                                     session="s-sub-p").stdout)))

r = run("Stop", transcript(user("faça a coisa"), text(GOOD), NOTIF, text(GOOD)),
        session="s-sub-tel")
check("(l) telemetria carrega a categoria em tipos",
      CAT_SUBST in json.dumps([e.get("tipos") for e in report_events()]))

# ── proof survivors S1..S11 of the replaced-decision-list rule ─────────────
# S1: a numbered `?` list with NO closing heading is not a decision list
FILLER = "O trabalho segue e o resto está registrado no documento de apoio. " * 12
NOHEAD = (FILLER + "\n\n1. Você roda o instalador agora?\n"
          "   Recomendo **sim** — sem isso a mudança não vale.\n")
check("(S1a) lista anterior sem o título de fechamento não conta → não pede a linha",
      not has_subst(subst(text(NOHEAD), NOTIF, text(GOOD), session="s-sub-s1a")))
check("(S1b) lista atual sem o título de fechamento não é lista de decisões → não pede",
      not has_subst(subst(text(GOOD), NOTIF, text(NOHEAD), session="s-sub-s1b")))

# S2: items without `?` are not decisions
NOQ = GOOD.replace("1. **Você roda `bin/install.sh --clean` agora?**",
                   "1. **Rode `bin/install.sh --clean` agora.**")
assert NOQ != GOOD
check("(S2) lista anterior com itens numerados sem `?` não conta → não pede a linha",
      not has_subst(subst(text(NOQ), NOTIF, text(GOOD), session="s-sub-s2")))

# S3: a <system-reminder> row is the machine, not the owner
SYSREM = msg("user", "<system-reminder>\nlembrete injetado pelo harness\n"
             "</system-reminder>", mtype="user")
check("(S3) <system-reminder> entre as listas não é resposta → bloqueia",
      has_subst(subst(text(GOOD), SYSREM, text(GOOD), session="s-sub-s3")))

# S4: feedback from ANOTHER hook is not our block
OTHER_HOOK = msg("user", "Stop hook feedback:\nOutro hook: faltou rodar os "
                 "testes antes de encerrar.", mtype="user")
check("(S4) feedback de OUTRO hook entre as listas não isenta → bloqueia",
      has_subst(subst(text(GOOD), OTHER_HOOK, text(GOOD), session="s-sub-s4")))

# S5: the block about codes without legend is also ours
CODES_BLOCK = msg("user", "Stop hook feedback:\nSua lista de decisões usa "
                  "código de referência que o leitor não consegue resolver:\n"
                  "  - código de referência sem legenda nesta mensagem: E1\n"
                  "Reenvie a MESMA lista com um bloco `Legenda:`.", mtype="user")
check("(S5) bloqueio de código sem legenda + reescrita da lista → isenta",
      not has_subst(subst(text(GOOD), CODES_BLOCK, text(GOOD), session="s-sub-s5")))

# S6: a tool_result (empty text) between our block and the rewrite is no owner
check("(S6) bloqueio, tool_result sem texto, reescrita → isenta",
      not has_subst(subst(text(GOOD), HOOK_BLOCK, TOOL_RESULT, text(GOOD),
                          session="s-sub-s6")))

# S7: the replacement line is matched without accents
for n, phrase in enumerate(("Esta lista substituí a anterior.",
                            "A lista anterior está substituída por esta.")):
    check(f"(S7.{n}) linha de substituição com acento é aceita: {phrase!r}",
          not has_subst(subst(text(GOOD), NOTIF, text(GOOD.replace(
              HEAD_STEPS, HEAD_STEPS + phrase + "\n")),
              session=f"s-sub-s7-{n}")))

# S8: an "owner-like" row from a subagent (sidechain) is not the owner
SIDE_OWNER = msg("user", [{"type": "text", "text": "1. sim"}], sidechain=True,
                 mtype="user")
check("(S8) linha de subagente (sidechain) parecida com resposta não é o dono → bloqueia",
      has_subst(subst(text(GOOD), SIDE_OWNER, NOTIF, text(GOOD), session="s-sub-s8")))
check("(S8b) bloqueio do hook + linha de subagente com texto + reescrita → isenta "
      "(a linha de subagente nem entra na conta)",
      not has_subst(subst(text(GOOD), HOOK_BLOCK, SIDE_OWNER, text(GOOD),
                          session="s-sub-s8b")))

# S9: a final report that is not a decision list never gets the new category
reason_s9 = subst(text(GOOD), NOTIF, EDIT, text(NADA), session="s-sub-s9")
check("(S9) relatório de trabalho sem lista de decisões sobre lista anterior → sem a categoria nova",
      not has_subst(reason_s9), repr(reason_s9[:300]))

# S10: the wording of the list-only block vs the full-report block
reason_s10a = subst(text(GOOD), NOTIF, text(GOOD), session="s-sub-s10a")
check("(S10a) turno só de lista → texto de lista, 'Reenvie a MESMA lista'",
      "Sua lista de decisões saiu do formato `plain-report`" in reason_s10a
      and "Reenvie a MESMA lista corrigindo só isso" in reason_s10a
      and "Reescreva o relatório inteiro" not in reason_s10a,
      repr(reason_s10a[:300]))
reason_s10b = subst(text(GOOD), NOTIF, EDIT, text(GOOD), session="s-sub-s10b")
check("(S10b) turno com edição → texto do relatório inteiro",
      "Reescreva o relatório inteiro" in reason_s10b
      and "Reenvie a MESMA lista" not in reason_s10b, repr(reason_s10b[:300]))

# S11: codes_only means ALL deviations are code ones
BATCH_LIST = BATCH + ("\n\n### Decisões e próximos passos\n"
                     "1. Mantenho E2 como base da proposta? Recomendo sim.\n")
reason_s11a = subst(text(GOOD), NOTIF, text(BATCH_LIST), session="s-sub-s11a")
check("(S11a) códigos sem legenda + lista substituída → texto de lista com as duas queixas",
      "Sua lista de decisões saiu do formato `plain-report`" in reason_s11a
      and "sem legenda" in reason_s11a and has_subst(reason_s11a)
      and "usa código de referência" not in reason_s11a, repr(reason_s11a[:500]))
reason_s11b = subst(text(BATCH), session="s-sub-s11b")
check("(S11b) só códigos sem legenda → texto de código, pede o bloco `Legenda:`",
      "usa código de referência" in reason_s11b
      and "Reenvie a MESMA lista com um bloco `Legenda:`" in reason_s11b
      and "saiu do formato" not in reason_s11b, repr(reason_s11b[:500]))

# ── second-round proof survivors N1..N7 ────────────────────────────────────
def with_line(line):
    return GOOD.replace(HEAD_STEPS, HEAD_STEPS + line + "\n")


# N1: the previous list is the NEAREST one, not the oldest
check("(N1) lista1, resposta do dono, lista2, notificação, lista3 sem a linha → bloqueia",
      has_subst(subst(text(GOOD), user("1. sim"), text(GOOD), NOTIF, text(GOOD),
                      session="s-sub-n1")))

# N2: ONE owner answer between is enough, other non-owner rows do not undo it
check("(N2) lista, resposta do dono, notificação, lista sem a linha → não pede",
      not has_subst(subst(text(GOOD), user("1. sim"), NOTIF, text(GOOD),
                          session="s-sub-n2")))

# N3: an assistant row between our block and the rewrite is not an "other" user row
check("(N3) lista, bloqueio, fala do assistente, reescrita → isenta",
      not has_subst(subst(text(GOOD), HOOK_BLOCK,
                          text("Vou reescrever a lista agora, corrigindo o formato."),
                          text(GOOD), session="s-sub-n3")))

# N4: a user row shaped like a decision list is not a previous assistant list
USER_LIST = msg("user", [{"type": "text", "text": GOOD}], mtype="user", meta=True)
check("(N4) linha de usuário com texto de lista não é lista anterior → não pede",
      not has_subst(subst(text(NADA), USER_LIST, text(GOOD), session="s-sub-n4")))

# N5: the replacement line is matched case-insensitively
for n, phrase in enumerate(("Esta lista Substitui a anterior.",
                            "ESTA LISTA SUBSTITUI A ANTERIOR.")):
    check(f"(N5.{n}) linha de substituição em maiúsculas é aceita: {phrase!r}",
          not has_subst(subst(text(GOOD), NOTIF, text(with_line(phrase)),
                              session=f"s-sub-n5-{n}")))

# N6: English "previous list is replaced/superseded"
for n, phrase in enumerate(("The previous list is superseded by this one.",
                            "The previous decision list was replaced.")):
    check(f"(N6.{n}) linha em inglês aceita: {phrase!r}",
          not has_subst(subst(text(GOOD), NOTIF, text(with_line(phrase)),
                              session=f"s-sub-n6-{n}")))

# N7: only a real `Stop hook feedback:` row is our block, not a quote of it
QUOTE_ROW = msg("user", "<task-notification>\nO agente citou: Seu relatório final "
                "saiu do formato `plain-report`\n</task-notification>", mtype="user")
check("(N7) notificação que cita o texto do bloqueio não isenta → bloqueia",
      has_subst(subst(text(GOOD), QUOTE_ROW, text(GOOD), session="s-sub-n7")))

# ── third proof round (X survivors) ────────────────────────────────────────
# X30: a numbered `?` BEFORE the closing heading is not a decision list; only
# the closing section counts. The previous report asks in the technical
# detail and closes with "Nada pendente." -> nothing to replace.
ASKS_IN_DETAIL = GOOD.split(HEAD_STEPS)[0].replace(
    "### Detalhe técnico\n", "### Detalhe técnico\n"
    "1. Por que o portão aceitava digitação errada?\n"
    "2. Quem chamava o verificador?\n\n") + HEAD_STEPS + "Nada pendente.\n"
assert "?" in ASKS_IN_DETAIL.split(HEAD_STEPS)[0]
check("(X30) pergunta numerada só antes do título final não é lista → não pede",
      not has_subst(subst(text(ASKS_IN_DETAIL), NOTIF, text(GOOD),
                          session="s-sub-x30")))

# X10..X18: every wording REPLACES_LINE promises is accepted in the closing section
for i, phrase in enumerate([
        "Substitui o bloco anterior.",                       # o + bloco
        "Esta lista substituiu as anteriores.",              # substituiu + as
        "Esta lista substitui a lista de decisões anterior.",  # de decisões
        "A lista anterior fica superada por esta.",          # superad
        "This list supersedes the previous one.",            # supersedes
        "This replaces the previous decision block.",        # block
        ]):
    check(f"(X.{i}) {phrase!r} na seção final é aceita",
          not has_subst(subst(text(GOOD), NOTIF, text(GOOD.replace(
              HEAD_STEPS, HEAD_STEPS + phrase + "\n")), session=f"s-sub-x{i}")))

# X7: our block feedback with leading whitespace is still our block -> exempt
check("(X7) bloqueio do hook com espaço no começo ainda isenta a reescrita",
      not has_subst(subst(text(GOOD), msg("user", "\n  " + HOOK_BLOCK["message"]
                                          ["content"], mtype="user"),
                          text(GOOD), session="s-sub-x7")))
# X8: a user row with only whitespace is not the owner answering
check("(X8) linha de usuário só com espaços não é resposta → bloqueia",
      has_subst(subst(text(GOOD), msg("user", [{"type": "text", "text": "  \n "}],
                                      mtype="user"), NOTIF, text(GOOD),
                      session="s-sub-x8")))
# X4: a message's text blocks join with a newline, so a closing heading that
# opens the second block still starts a line
_top, _tail = GOOD.split(HEAD_STEPS)
SPLIT_PREV = msg("assistant", [{"type": "text", "text": _top.rstrip()},
                               {"type": "text", "text": HEAD_STEPS + _tail}])
check("(X4) lista anterior em dois blocos de texto ainda é lista → bloqueia",
      has_subst(subst(SPLIT_PREV, NOTIF, text(GOOD), session="s-sub-x4")))

# ── fourth proof round ──────────────────────────────────────────────────────
# G6: a list-only turn WITH a recommendation and no deviation was measured
# before this rule (telemetry event with 0 deviations), and still is.
_ev_before_g6 = len(report_events())
r = run("Stop", transcript(user("o que falta?"), text(GOOD)), session="s-sub-g6")
check("(G6) lista com recomendação, sem desvio, turno só de lista → ainda emite telemetria",
      block_reason(r.stdout) == "" and len(report_events()) == _ev_before_g6 + 1,
      f"{len(report_events()) - _ev_before_g6} evento(s)")
# X1: an assistant row whose content is not a list is skipped, not a crash
check("(X1) linha de assistente sem lista de conteúdo entre as listas → ainda bloqueia",
      has_subst(subst(text(GOOD), {"type": "assistant", "isSidechain": False,
                                   "message": {"role": "assistant", "content": None}},
                      NOTIF, text(GOOD), session="s-sub-x1")))
# X3: a tool-only assistant row after the report is not "the current
# message"; otherwise the report would be compared with itself and the first
# list of the conversation would be asked for a replacement line
TOOL_ONLY = msg("assistant", [{"type": "tool_use", "name": "Bash",
                               "input": {"command": "ls"}}])
check("(X3) primeira lista seguida de chamada de ferramenta → não pede a linha",
      not has_subst(subst(NOTIF, text(GOOD), TOOL_ONLY, session="s-sub-x3")))
check("(X3b) lista sem resposta, lista, chamada de ferramenta → bloqueia",
      has_subst(subst(text(GOOD), NOTIF, text(GOOD), TOOL_ONLY, session="s-sub-x3b")))

# ── a run cited as in progress with no live record (fb-20261124-2) ────────────
# 2026-11-24: the report of a /common:spec turn said the queue waited for "o seu
# `cepa until --all`" to finish, and no run existed. The hook now compares the
# claim with the run records (`_state.runs`, the one liveness rule).
import socket
from datetime import datetime, timedelta, timezone

REAL_LINE = ("A fila de construção fica para depois que o seu `cepa until --all` "
             "terminar. O comando será `/common:queue proximo-passo-sem-fila "
             "--from-spec`.")


def claim_report(line):
    """GOOD (no other deviation) with `line` as the first sentence of the technical detail."""
    return GOOD.replace("### Detalhe técnico\n", "### Detalhe técnico\n" + line + " ", 1)


def run_repo(*records):
    """A temp git repo with one real `<run>.estado.json` per record dict."""
    repo = Path(tempfile.mkdtemp(prefix="repo-", dir=TMP))
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    d = repo / ".claude" / "queues" / "q" / "until"
    d.mkdir(parents=True)
    for r in records:
        est = {"run": r["run"], "estado": r.get("estado", "rodando"),
               "host": r.get("host", socket.gethostname()),
               "pid": r.get("pid", os.getpid()),
               "heartbeat": (datetime.now(timezone.utc)
                             - timedelta(seconds=r.get("age", 5))).isoformat()}
        if r.get("no_heartbeat"):
            del est["heartbeat"]
        (d / f"{r.get('file', r['run'])}.estado.json").write_text(json.dumps(est), encoding="utf-8")
    return repo


def stop_in(repo, report, changed=True, active=False, session="s-run", tpath=None):
    payload = json.dumps({"hook_event_name": "Stop", "session_id": session,
                          "transcript_path": tpath or turn(report, changed=changed),
                          "cwd": str(repo), "stop_hook_active": active})
    env = dict(os.environ, CEPA_REPORT_STYLE_DIR=str(STATE),
               CEPA_TELEMETRY_DIR=str(TELEM))
    r = subprocess.run([sys.executable, str(HOOK)], input=payload,
                       capture_output=True, text=True, env=env)
    return block_reason(r.stdout)


def claimed(reason):
    return "nenhum registro de run deste repositório está vivo" in reason


NO_RECORD = run_repo()
LIVE = run_repo({"run": "2026-12-01-0900"})
check("(R0) relatório sem citar run, repo sem registro → não bloqueia",
      stop_in(NO_RECORD, GOOD) == "")
reason_r1 = stop_in(NO_RECORD, claim_report(REAL_LINE))
check("(R1) a frase real de 2026-11-24, sem registro de run → bloqueia",
      claimed(reason_r1) and "depois que o seu" in reason_r1, repr(reason_r1[:400]))
check("(R2) a mesma frase com run vivo (pid do teste, heartbeat fresco) → passa",
      stop_in(LIVE, claim_report(REAL_LINE)) == "")
check("(R3) pid morto → bloqueia",
      claimed(stop_in(run_repo({"run": "2026-12-01-0900", "pid": 99999999}),
                      claim_report(REAL_LINE))))
check("(R4) heartbeat velho → bloqueia",
      claimed(stop_in(run_repo({"run": "2026-12-01-0900", "age": 7200}),
                      claim_report(REAL_LINE))))
check("(R5) esperando-dono não sustenta a frase → bloqueia",
      claimed(stop_in(run_repo({"run": "2026-12-01-0900", "estado": "esperando-dono"}),
                      claim_report(REAL_LINE))))
two = run_repo({"run": "2026-12-01-0900"}, {"run": "2026-12-02-1000", "pid": 99999999})
check("(R6) a frase cita a run 2026-12-02-1000 (morta) e outra está viva → bloqueia",
      claimed(stop_in(two, claim_report(
          "A run 2026-12-02-1000 está rodando e termina logo."))))
check("(R6b) a frase cita a run 2026-12-01-0900 (viva) → passa",
      stop_in(two, claim_report("A run 2026-12-01-0900 está rodando e termina logo.")) == "")
check("(R7) \"há um run rodando\" sem registro vivo → bloqueia",
      claimed(stop_in(run_repo({"run": "2026-12-02-1000", "pid": 99999999}),
                      claim_report("Há um run rodando neste repositório agora."))))
check("(R8) forma em inglês sem registro vivo → bloqueia",
      claimed(stop_in(NO_RECORD, claim_report(
          "Your `cepa until` is still running, so the queue waits."))))
check("(R8b) \"there is a run in progress\" com registro vivo → passa",
      stop_in(LIVE, claim_report("There is a run in progress for this repo.")) == "")

DEAD = run_repo({"run": "2026-12-02-1000", "pid": 99999999})
# Each pair is (blocked sentence, same sentence without the blocking words). The
# twin must block in a repo holding only a dead record, so the quiet sentence
# passing proves the blocking family (not the missing record) did the work.
NOT_CLAIMS = {
    "negação (nao)": ("O seu run não está rodando agora.",
                      "O seu run está rodando agora."),
    "negação (no run)": ("Your run is running with no run queued behind it.",
                         "Your run is running with one run queued behind it."),
    "negação em inglês (not)": ("Your run is not running now.",
                                "Your run is running now."),
    "condicional (se)": ("Se o seu run está rodando agora, espere.",
                         "O seu run está rodando agora, espere."),
    "condicional (caso/if)": ("If your run is running now, wait.",
                              "Your run is running now, wait."),
    "passado": ("O seu run estava rodando agora cedo.",
                "O seu run está rodando agora cedo."),
    "passado em inglês": ("Your run was running when I started.",
                          "Your run is running while I write."),
    "registro de run morto": ("O seu run está rodando no registro, mas o processo morreu.",
                              "O seu run está rodando no registro, e o processo segue."),
    "oração relativa genérica": ("A fila que tem o seu run em andamento fica de fora.",
                                 "A fila tem o seu run em andamento e fica de fora."),
    "CI": ("O seu run do GitHub Actions está em andamento.",
           "O seu run do Cepa está em andamento."),
    "pipeline": ("The pipeline run is still running on the workflow.",
                 "The run is still running on the machine."),
    "aspas retas": ('O dono escreveu "o seu `cepa until` está rodando" e eu confirmei.',
                    'O dono escreveu o seu `cepa until` está rodando e eu confirmei.'),
    "aspas curvas": ("O dono escreveu \u201co seu `cepa until` está rodando\u201d e eu confirmei.",
                     "O dono escreveu o seu `cepa until` está rodando e eu confirmei."),
    "aspas francesas": ("O dono escreveu \u00abo seu `cepa until` está rodando\u00bb e eu confirmei.",
                        "O dono escreveu o seu `cepa until` está rodando e eu confirmei."),
    "bloco de código": ("Veja o que sobrou:\n```\no seu `cepa until` está rodando\n```\nFim.",
                        "Veja o que sobrou:\no seu `cepa until` está rodando\nFim."),
    "citação em bloco (>)": ("O dono disse:\n> o seu `cepa until --all` está rodando\nFim.",
                             "O dono disse:\no seu `cepa until --all` está rodando\nFim."),
}
for label, (quiet, twin) in NOT_CLAIMS.items():
    check(f"(R9) não é afirmação ({label}) → passa com só um registro morto",
          stop_in(DEAD, claim_report(quiet)) == "", quiet)
    check(f"(R9) gêmea sem o bloqueio ({label}) → bloqueia com o mesmo registro morto",
          claimed(stop_in(DEAD, claim_report(twin))), twin)
check("(R9d) comando citado em crase, sem estado → passa",
      stop_in(DEAD, claim_report("Confira com `cepa run pending` o que está em andamento.")) == "")
# Presupposing form: plain `run` with a mere article is behaviour description.
check("(R9e) \"até o run acabar\" (artigo, run solto) → passa",
      stop_in(DEAD, claim_report("O caffeinate impede o Mac de dormir até o run acabar.")) == "")
check("(R9f) \"até o seu run acabar\" (possessivo) → bloqueia",
      claimed(stop_in(DEAD, claim_report("O caffeinate segura o Mac até o seu run acabar."))))
check("(R9g) \"until this run finishes\" (demonstrativo) → bloqueia",
      claimed(stop_in(DEAD, claim_report("The queue waits until this run finishes."))))
check("(R9h) \"quando o run 2026-12-02-1000 terminar\" (id, morto) → bloqueia",
      claimed(stop_in(DEAD, claim_report("A fila segue quando o run 2026-12-02-1000 terminar."))))
check("(R9i) \"depois que o `cepa until` terminar\" (artigo, comando) → bloqueia",
      claimed(stop_in(DEAD, claim_report("A fila espera depois que o `cepa until` terminar."))))
NOHB = run_repo({"run": "2026-12-03-1100", "no_heartbeat": True})
check("(R9j) `rodando` sem heartbeat (desconhecido) não sustenta a frase → bloqueia",
      claimed(stop_in(NOHB, claim_report(REAL_LINE))))
closed_t = multi_turn("comando", END_WRAP, claim_report(
    REAL_LINE).replace(STEPS, "\n\n### Decisões e próximos passos\nNada pendente.\n"),
    changed_final=True)
check("(R9k) turno que mudou algo com a sessão fechada pelo wrap-up → a frase é conferida",
      claimed(stop_in(NO_RECORD, "", tpath=closed_t, session="s-run-closed")))
check("(R10) \"run\" solta, repo sem nenhum registro de run → passa",
      stop_in(NO_RECORD, claim_report("O seu run está rodando agora.")) == "")
check("(R10b) \"run\" solta, repo com registros mortos → bloqueia",
      claimed(stop_in(run_repo({"run": "2026-12-02-1000", "pid": 99999999}),
                      claim_report("O seu run está rodando agora."))))
check("(R11) turno que não mudou nada → não é medido",
      stop_in(NO_RECORD, claim_report(REAL_LINE), changed=False) == "")
check("(R12) reescrita depois do bloqueio (stop_hook_active) → não bloqueia de novo",
      stop_in(NO_RECORD, claim_report(REAL_LINE), active=True) == "")
check("(R13) cwd fora de um repositório git → nunca bloqueia",
      stop_in(Path(tempfile.mkdtemp(prefix="nogit-")), claim_report(REAL_LINE)) == "")

# Perturbation survivors of the proof (A6, A7, D1, D9, E4, C6, C7) and the
# reviewer's false positive (plural `runs` with a mere article).
check("(R14) `rodando` só como valor de campo em crase → passa",
      stop_in(DEAD, claim_report("O seu `cepa until` fica com `rodando` no campo.")) == "")
check("(R14b) gêmea sem as crases no valor → bloqueia",
      claimed(stop_in(DEAD, claim_report("O seu `cepa until` fica com rodando no campo."))))
check("(R15) \"O `cepa run pending` ... em andamento\" (subcomando) → passa",
      stop_in(DEAD, claim_report("O `cepa run pending` mostra o que está em andamento.")) == "")
check("(R15b) gêmea sem o subcomando → bloqueia",
      claimed(stop_in(DEAD, claim_report("O `cepa run` mostra o que está em andamento."))))
check("(R16) \"Os runs em andamento aparecem em `cepa until status`\" (descrição geral) → passa",
      stop_in(DEAD, claim_report("Os runs em andamento aparecem em `cepa until status`.")) == "")
check("(R16b) \"Os runs A e B estão rodando\" → bloqueia",
      claimed(stop_in(DEAD, claim_report("Os runs A e B estão rodando agora."))))
check("(R16c) \"The runs are still running\" → bloqueia",
      claimed(stop_in(DEAD, claim_report("The runs are still running now."))))

for _i, _txt in enumerate([
        "Os runs em andamento aparecem em `cepa until status`.",
        "As runs em curso aparecem na tela.",
        "The runs in progress show up on the screen.",
        "Os runs em execução aparecem na tela."]):
    check(f"(R16-pass{_i}) plural genérico com o estado colado → passa: {_txt}",
          stop_in(DEAD, claim_report(_txt)) == "")
for _i, _txt in enumerate([
        "Os runs seguem rodando.",
        "Os runs A e B estão rodando agora.",
        "The runs are running now.",
        "Os runs estão em andamento agora.",
        "Ainda há 3 runs em andamento.",
        "Seus runs em andamento terminam hoje.",
        "O run em andamento termina hoje.",
        "Os dois runs em andamento terminam hoje.",
        "O seu run está rodando e os runs em andamento aparecem na tela."]):
    check(f"(R16-block{_i}) afirmação sobre run com estado → bloqueia: {_txt}",
          claimed(stop_in(DEAD, claim_report(_txt))))

# Survivors of the proof (round 3): U5 the generic-plural exemption anchors at the noun
# phrase, not at the start of the sentence; G9 only the plural `runs` is exempt;
# N4/N8/N9 the state must sit within _STATE_REACH (80) characters after the noun.
check("(U5) \"Hoje, os runs em andamento aparecem na tela.\" (plural genérico no meio da frase) → passa",
      stop_in(DEAD, claim_report("Hoje, os runs em andamento aparecem na tela.")) == "")
check("(G9) \"The run in progress ends today.\" (singular com artigo) → bloqueia",
      claimed(stop_in(DEAD, claim_report("The run in progress ends today."))))

# The regexes themselves, through the module (the subprocess cases above stay the
# end-to-end cover); loaded once, called as a function.
import importlib.util
_spec = importlib.util.spec_from_file_location("report_style_lint_mod", HOOK)
RSL = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(RSL)
_REACH = RSL._STATE_REACH


def _state_gap(n):
    """\"O seu run\" + filler + \"rodando\" where `rodando` ENDS n characters after the noun."""
    k = n - len(" ") - len(" rodando")
    s = "O seu run " + "x" * k + " rodando."
    noun_end = s.index("run") + len("run")
    return s, s.index("rodando") + len("rodando") - noun_end


_s80, _g80 = _state_gap(_REACH)
_s81, _g81 = _state_gap(_REACH + 1)
check("(N4/N8/N9) estado terminando a exatamente 80 caracteres do substantivo → bloqueia",
      _REACH == 80 and _g80 == 80 and bool(RSL.run_claims(_s80)), repr((_g80, _s80)))
check("(N4/N8/N9) estado terminando a 81 caracteres do substantivo → passa",
      _g81 == 81 and RSL.run_claims(_s81) == [], repr((_g81, _s81)))
check("(N8/N9 e2e) estado a 80 caracteres bloqueia, a 81 passa, no hook inteiro",
      claimed(stop_in(DEAD, claim_report(_s80))) and stop_in(DEAD, claim_report(_s81)) == "")


# The two `.{0,60}?` windows of CLAIM_PRESUPPOSED. The gap counts the characters
# strictly between the end of the previous token and the start of the next one
# (the single separating space included); `\b` and `_LEAD` add nothing, because the
# lead starts at the determiner itself and the window ends right after the noun.
def _presup(k1, k2, conn="quando"):
    s = f"A fila segue {conn} " + "x" * k1 + (" " if k1 else "") + "seu run " \
        + "y" * k2 + (" " if k2 else "") + "terminar."
    g1 = s.index("seu run") - (s.index(conn) + len(conn))
    g2 = s.index("terminar") - (s.index("run") + len("run"))
    return s, g1, g2


_a, _g1, _g2 = _presup(58, 0)       # first gap 1 + 58 + 1 = 60, second gap 1
_b, _h1, _h2 = _presup(59, 0)       # first gap 61
_c, _i1, _i2 = _presup(0, 58)       # first gap 1, second gap 1 + 58 + 1 = 60
_d, _j1, _j2 = _presup(0, 59)       # second gap 61
check("(P1) conector a exatamente 60 caracteres do sintagma → bloqueia",
      _g1 == 60 and bool(RSL.run_claims(_a)), repr((_g1, _a)))
check("(P1) conector a 61 caracteres do sintagma → passa",
      _h1 == 61 and RSL.run_claims(_b) == [], repr((_h1, _b)))
# `ate que` is the one alternative a shorter one (`ate`) almost covers: with `ate`
# alone the ` que` eats 4 characters of the 60, so only the boundary tells them apart.
_e, _k1, _ = _presup(58, 0, "ate que")
check("(P1) \"ate que\" a exatamente 60 caracteres do sintagma → bloqueia",
      _k1 == 60 and bool(RSL.run_claims(_e)), repr((_k1, _e)))
check("(P2) verbo de término a exatamente 60 caracteres do substantivo → bloqueia",
      _i2 == 60 and bool(RSL.run_claims(_c)), repr((_i2, _c)))
check("(P2) verbo de término a 61 caracteres do substantivo → passa",
      _j2 == 61 and RSL.run_claims(_d) == [], repr((_j2, _d)))

# One sentence per vocabulary alternative, so dropping any one of them goes red.
# (sentence, is it a claim?). `ja ha`, `ainda ha` and the `a` of _THERE were covered
# by a shorter alternative that matches at the same place (`ha`, the `a` of _DET), so
# no sentence told them apart and they were deleted (2026-12-21); `your` of _OWNED
# went the same way (`our` matches inside it). `ate que` stays: the (P1) cases pin it.
VOCAB = []
for _w in ("o", "a", "seu", "sua", "este", "esta", "esse", "essa", "aquele", "aquela",
           "nosso", "nossa"):
    VOCAB.append((f"det {_w}", f"{_w.capitalize()} run segue rodando.", True))
for _w in ("os", "as", "seus", "suas"):
    VOCAB.append((f"det {_w}", f"{_w.capitalize()} runs seguem rodando.", True))
for _w in ("the", "your", "this", "that", "its", "my", "our"):
    VOCAB.append((f"det {_w}", f"{_w.capitalize()} run is running.", True))
for _w, _t in (("ha", "Ha um run rodando."), ("existe", "Existe um run rodando."),
               ("existem", "Existem 2 runs rodando."), ("tem", "Tem um run rodando."),
               ("temos", "Temos um run rodando."),
               ("you have", "You have one run in progress."),
               ("there is", "There is one run in progress."),
               ("there's", "There's one run in progress."),
               ("there are", "There are 2 runs in progress."),
               ("there + um", "Ha um run rodando."), ("there + uma", "Ha uma run rodando."),
               ("there + an", "There is an old run in progress."),
               ("there + one", "There is one run in progress."),
               ("there + digits", "Ha 3 runs rodando.")):
    VOCAB.append((f"there {_w}", _t, True))
for _w in ("pending", "decide", "show", "list", "ls", "status", "digest", "review",
           "start", "stop", "resume", "abort", "kill", "log", "logs", "stats", "land",
           "close", "prove"):
    VOCAB.append((f"subcmd {_w}", f"O `cepa run {_w}` mostra o que esta em andamento.",
                  False))
for _w, _t in (("rodando", "O seu run segue rodando."),
               ("em andamento", "O seu run segue em andamento."),
               ("em curso", "O seu run segue em curso."),
               ("em execucao", "O seu run segue em execucao."),
               ("is running", "Your run is running."),
               ("are running", "Your runs are running."),
               ("still running", "Your run, still running, ends soon."),
               ("currently running", "Your run, currently running, ends soon."),
               ("already running", "Your run, already running, ends soon."),
               ("in progress", "Your run is in progress.")):
    VOCAB.append((f"state {_w}", _t, True))
for _w in ("depois que", "depois de", "apos", "quando", "assim que", "ate", "after",
           "once", "when", "until", "as soon as"):
    VOCAB.append((f"connector {_w}", f"A fila segue {_w} seu run terminar.", True))
for _w in ("terminar", "termine", "acabar", "acabe", "finalizar", "encerrar", "concluir",
           "finishes", "ends", "completes"):
    VOCAB.append((f"finish {_w}", f"A fila segue quando seu run {_w}.", True))
for _w, _t in (("desatendida", "A rodada desatendida segue rodando."),
               ("automatica", "A rodada automatica segue rodando."),
               ("do cepa until", "A rodada do cepa until segue rodando."),
               ("desatendidas", "As rodadas desatendidas seguem rodando."),
               ("automaticas", "As rodadas automaticas seguem rodando.")):
    VOCAB.append((f"rodadas {_w}", _t, True))
_bad = [n for n, t, c in VOCAB if bool(RSL.run_claims(t)) != c]
check(f"(V) {len(VOCAB)} frases de vocabulário, uma por alternativa, se comportam como esperado",
      not _bad, repr(_bad))

# Round-4 survivors of the proof (V23 V24 V27 V28 V29 V30 V32 R5 R6 R8 R11) and the
# documented limit: (sentence, is it a claim?), straight through `run_claims`.
VOCAB2 = [
    ("V23 hyphen cepa-until", "O cepa-until esta rodando.", True),
    ("V23 hyphen cepa-run", "O seu cepa-run esta em andamento.", True),
    ("V24 run's", "O seu run's log esta rodando.", False),
    ("V24 run\u2019s", "O seu run\u2019s log esta rodando.", False),
    ("V27 lead of two words", "O seu novo grande run esta rodando.", False),
    ("V27 there + two words", "Ha um velho grande run rodando.", False),
    ("V27 control: one word", "O seu novo run esta rodando.", True),
    ("V28 my", "Wait until my run finishes.", True),
    ("V29 our", "Wait until our run finishes.", True),
    ("V30 nossa", "Espere ate a nossa run acabar.", True),
    ("V32 id with a 5-digit year", "Espere ate o run 12026-12-02-10001 acabar.", False),
    ("V32 id with a 5-digit time", "Espere ate o run 2026-12-02-10001 acabar.", False),
    ("V32 id glued to a letter", "Espere ate o run x2026-12-02-1000 acabar.", False),
    ("V32 control: bare id", "Espere ate o run 2026-12-02-1000 acabar.", True),
    ("R5 ellipsis ends the sentence", "Nao sei\u2026 O seu run esta rodando.", True),
    ("R6 question mark ends the sentence", "Nao? O seu run esta rodando.", True),
    ("R11 exclamation ends the sentence", "Nao! O seu run esta rodando.", True),
    ("R8 presupposing form after a found noun", "Quando o run acabar, o run esta rodando.", True),
    ("R8 found noun first", "O run esta rodando e acaba quando o run terminar.", True),
    ("limit: generic plural with a state after it passes",
     "Os runs em andamento est\u00e3o rodando agora.", False),
]
_bad2 = [n for n, t, c in VOCAB2 if bool(RSL.run_claims(t)) != c]
check(f"(V2) {len(VOCAB2)} frases dos sobreviventes da rodada 4 e do limite documentado",
      not _bad2, repr(_bad2))
_mixed = RSL.run_claims("O run esta rodando e o seu cepa until esta rodando.")
check("(R1) frase com `run` solto e `cepa until` tem explicit=True (any, nao all)",
      [e for _, e in _mixed] == [True], repr(_mixed))
check("(R1) o mesmo, no hook, em repo sem registro de run → bloqueia",
      claimed(stop_in(NO_RECORD, claim_report(
          "O run est\u00e1 rodando e o seu `cepa until` est\u00e1 rodando."))))

# S14/S16: every id of a sentence and every claimed sentence is looked at.
LIVE2 = run_repo({"run": "2026-12-20-0900"})
check("(S14) duas ids na frase, a viva e a segunda → passa (qualquer id viva sustenta)",
      stop_in(LIVE2, claim_report(
          "O seu run 2026-12-01-0800 e o run 2026-12-20-0900 estao rodando.")) == "")
check("(S14) controle: as duas ids mortas → bloqueia",
      claimed(stop_in(LIVE2, claim_report(
          "O seu run 2026-12-01-0800 e o run 2026-12-02-0800 estao rodando."))))
check("(S16) primeira frase viva e segunda morta → bloqueia (todas as frases sao conferidas)",
      claimed(stop_in(LIVE2, claim_report(
          "O seu run 2026-12-20-0900 esta rodando. O seu run 2026-12-01-0800 esta rodando."))))
check("(S16) controle: as duas frases vivas → passa",
      stop_in(LIVE2, claim_report(
          "O seu run 2026-12-20-0900 esta rodando. O seu run 2026-12-20-0900 segue rodando.")) == "")

# S4: a read-only turn in a session closed by wrap-up is measured only by
# `pergunta-pos-wrap-up`, never for run claims (R9k is the changed twin).
_NO_PEND = "\n\n### Decisões e próximos passos\nNada pendente.\n"
closed_ro = multi_turn("comando", END_WRAP,
                       claim_report(REAL_LINE).replace(STEPS, _NO_PEND),
                       changed_final=False)
check("(S4) turno so de leitura numa sessao fechada pelo wrap-up → frase de run nao e conferida",
      stop_in(NO_RECORD, "", tpath=closed_ro, session="s-run-closed-ro") == "")

# ── exhaustive sweep of the run-claim detector (2026-12-21) ────────────────────
# Every word of `_NOT_CLAIM` makes a sentence "not a claim"; each is pinned by one
# sentence that is a claim without it. `BASE` alone is a claim.
BASE = "O seu run esta rodando"
check("(X0) a frase base e uma afirmacao", bool(RSL.run_claims(BASE + ".")))
EXEMPT = []     # sentences that must NOT be a claim
STILL = []      # sentences that must STILL be a claim (a boundary or a bound that does not exempt)
for _w in ("nao", "nenhum", "nenhuma", "nunca", "sem", "not", "never", "none", "nobody"):
    EXEMPT.append((f"neg {_w}", f"{BASE}, {_w}."))
EXEMPT.append(("neg n't", f"{BASE}, don't worry."))
for _p in ("no run queued", "no runs queued", "no until queued", "no live run",
           "no active run", "no cepa run", "no cepa until", "no  run", "no  live  run",
           "no  active  run", "no  cepa  run", "no cepa  until"):
    EXEMPT.append((f"no-run {_p}", f"{BASE}, {_p}."))
for _w in ("algum", "alguma", "um", "uma", "o", "a", "os", "as", "voce", "ele", "ela",
           "ja", "ha", "quiser", "precisar"):
    EXEMPT.append((f"se {_w}", f"{BASE}, se {_w}."))
EXEMPT.append(("se  um (two spaces)", f"{BASE}, se  um."))
for _w in ("caso", "if", "unless", "whether", "houver", "existir", "estiver", "estejam",
           "tiver", "sempre que", "whenever", "every time", "cada vez que"):
    EXEMPT.append((f"cond {_w}", f"{BASE}, {_w}."))
for _w in ("estava", "estavam", "esteve", "estiveram", "was", "were", "had", "rodou",
           "rodaram", "terminou", "terminaram", "acabou", "finished", "ended",
           "completed", "concluiu"):
    EXEMPT.append((f"past {_w}", f"{BASE}, {_w}."))
for _w in ("morreu", "morto", "morta", "mortos", "dead", "died", "orfao", "stale",
           "marcado", "marcada", "marcados", "marcadas", "marked"):
    EXEMPT.append((f"dead {_w}", f"{BASE}, {_w}."))
for _w in ("que", "that", "which", "where", "onde"):
    EXEMPT.append((f"rel {_w} tem", f"{BASE}, {_w} tem."))
for _w in ("tem", "ha", "existe", "has", "have"):
    EXEMPT.append((f"rel que {_w}", f"{BASE}, que {_w}."))
EXEMPT.append(("rel que  tem (two spaces)", f"{BASE}, que  tem."))
for _w in ("ci", "github", "actions", "pipeline", "workflow", "workflows"):
    EXEMPT.append((f"ci {_w}", f"{BASE}, {_w}."))
# bounds that must not exempt: glued words, one space missing, one repetition too many
for _t in ("norun", "nolive run", "no liverun", "no activerun", "no ceparun",
           "nocepa run", "no live live run", "no runss", "no untilx", "no runway",
           "casino run", "seum", "se umx", "esse um", "quetem", "xque tem", "que temx",
           "marcadoss", "xnao", "naox", "xnot", "notx", "xnone", "nonex", "xsem", "semx",
           "semana", "diff", "iffy", "xcaso", "casox", "swas", "wasx", "xdead", "deadx",
           "xci", "cix", "xgithub", "githubx", "xworkflow", "workflowsx",
           "xthat has", "that hasx", "xmorreu", "morreux", "xestava", "estavax",
           "xonde tem", "onde temx", "xmarked", "markedx"):
    STILL.append((f"still {_t}", f"{BASE}, {_t}."))
_bad_ex = [n for n, t in EXEMPT if RSL.run_claims(t)]
check(f"(X1) {len(EXEMPT)} frases com uma palavra de _NOT_CLAIM cada nao sao afirmacao",
      not _bad_ex, repr(_bad_ex))
_bad_st = [n for n, t in STILL if not RSL.run_claims(t)]
check(f"(X2) {len(STILL)} frases com palavra colada, espaco faltando ou repeticao a mais seguem sendo afirmacao",
      not _bad_st, repr(_bad_st))

# Sentence tails: (sentence, is it a claim?).
SWEEP = [
    # _LEAD
    ("lead: hyphen in the optional word", "O seu pre-existente run esta rodando.", True),
    ("lead: no space between det and word", "Veja seuvelho run esta rodando.", False),
    ("lead: no space between word and noun", "O seu novorun esta rodando.", False),
    ("lead: two spaces after det", "Seu  run esta rodando.", True),
    ("lead: two spaces after the word", "O seu novo  run esta rodando.", True),
    ("lead: two backticks", "O seu ``cepa until`` esta rodando.", False),
    ("lead: one backtick", "O seu `cepa until` esta rodando.", True),
    # _THERE
    ("there: digits and two spaces", "Ha  runs rodando.", False),
    ("there: two digits", "Ha 12 runs rodando.", True),
    ("there: no space", "Haum run rodando.", False),
    ("there: two spaces before um", "Ha  um run rodando.", True),
    ("there: a run (via det)", "Ha a run rodando.", True),
    ("there: ja ha (via ha)", "Ja ha um run rodando.", True),
    ("there: ainda ha (via ha)", "Ainda ha um run rodando.", True),
    # _NOUN
    ("noun: cepa untilx", "O seu cepa untilx esta rodando.", False),
    ("noun: cepa runx", "O seu cepa runx esta rodando.", False),
    ("noun: runway", "O seu runway segue rodando.", False),
    ("noun: runss", "O seu runss segue rodando.", False),
    ("noun: rodadass", "A rodadass desatendida segue rodando.", False),
    ("noun: rodada desatendidass", "A rodada desatendidass segue rodando.", False),
    ("noun: rodada automaticass", "A rodada automaticass segue rodando.", False),
    ("noun: rodada automaticax", "A rodada automaticax segue rodando.", False),
    ("noun: rodada do cepa untilx", "A rodada do cepa untilx segue rodando.", False),
    ("noun: rodada do cepa-until", "A rodada do cepa-until segue rodando.", True),
    ("noun: rodada docepa until", "A rodada docepa until segue rodando.", False),
    ("noun: rodada do  cepa until", "A rodada do  cepa until segue rodando.", True),
    ("noun: rodadadesatendida glued", "A rodadadesatendida segue rodando.", False),
    ("noun: rodada  desatendida two spaces", "A rodada  desatendida segue rodando.", True),
    # _SUBCMD
    ("subcmd: prove glued to more letters", "O `cepa run proved` mostra o que esta em andamento.", True),
    ("subcmd: two spaces before the subcommand", "O `cepa run  pending` mostra o que esta em andamento.", False),
    # CLAIM_STATE
    ("state: glued before", "O seu run segue xrodando.", False),
    ("state: glued after", "O seu run segue rodandox.", False),
    ("state: only the opening backtick", "O seu run segue `rodando.", False),
    ("state: only the closing backtick", "O seu run segue rodando`.", False),
    ("state: isrunning glued", "Your run isrunning.", False),
    ("state: is  running two spaces", "Your run is  running.", True),
    ("state: word inside the lead is not a state", "O seu rodando run esta parado.", False),
    # _GENERIC_PLURAL
    ("generic: two spaces after the article", "Os  runs em andamento aparecem na tela.", False),
    ("generic: two spaces after runs", "Os runs  em andamento aparecem na tela.", False),
    ("generic: state glued to more letters", "Os runs em andamentos rodando agora.", True),
    # RUN_ID separators
    ("id: first separator", "Espere ate o run 2026x12-02-1000 acabar.", False),
    ("id: second separator", "Espere ate o run 2026-12x02-1000 acabar.", False),
    ("id: third separator", "Espere ate o run 2026-12-02x1000 acabar.", False),
    # _OWNED words in the presupposing form (plain `run` needs an owner)
    ("owned: myth is not my", "A fila segue quando o myth run terminar.", False),
    ("owned: owner word outside the noun phrase", "Seu amigo disse que a fila segue quando o run terminar.", False),
    ("presup: uppercase noun still read", "Depois que O Seu `cepa until` terminar.", True),
    # CLAIM_PRESUPPOSED boundaries
    ("presup: connector glued before", "A fila segue xate seu run terminar.", False),
    ("presup: connector glued after", "A fila segue ateh seu run terminar.", False),
    ("presup: lead glued in the middle of a word", "Quando taseu run terminar, veja o `cepa until`.", False),
    ("presup: verb glued before", "A fila segue quando seu run xterminar.", False),
    ("presup: verb glued after", "A fila segue quando seu run terminarx.", False),
    # run_claims: sentence splitting, merging after the quotes, edge whitespace
    ("split: no space after the full stop", "Nao.O seu run esta rodando.", False),
    ("split: two spaces after the full stop", "Nao.  O seu run esta rodando.", True),
    ("quotes: glue after a removed quote", 'O seu"x"run esta rodando.', True),
    ("quotes: empty quotes", 'O seu""run esta rodando.', True),
    ("quotes: curly empty", "O seu\u201c\u201drun esta rodando.", True),
    ("quotes: french empty", "O seu\u00ab\u00bbrun esta rodando.", True),
    ("quotes: two quoted spans do not hide what is between",
     'O dono disse "x" e o seu `cepa until` esta rodando "y".', True),
    ("quotes: curly, between", "O dono disse \u201cx\u201d e o seu `cepa until` esta rodando \u201cy\u201d.", True),
    ("quotes: french, between", "O dono disse \u00abx\u00bb e o seu `cepa until` esta rodando \u00aby\u00bb.", True),
    ("quotes: a quote does not span lines", 'Aspas soltas " aqui\no seu `cepa until` esta rodando\ne outra " ali', True),
    ("quotes: curly does not span lines", "Aspas \u201c aqui\no seu `cepa until` esta rodando\ne outra \u201d ali", True),
    ("quotes: french does not span lines", "Aspas \u00ab aqui\no seu `cepa until` esta rodando\ne outra \u00bb ali", True),
    # blockquote lines and fences
    ("quoteline: > in the middle of a line", "x > o seu `cepa until` esta rodando.", True),
    ("quoteline: two spaces of indent", "O dono disse:\n  > o seu `cepa until` esta rodando\nFim.", False),
    ("quoteline: tab indent", "O dono disse:\n\t> o seu `cepa until` esta rodando\nFim.", False),
    ("quoteline: one space of indent", "O dono disse:\n > o seu `cepa until` esta rodando\nFim.", False),
    ("fence: inline triple backticks are not a fence", "Veja ``` o seu `cepa until` esta rodando agora.", True),
    ("fence: indented by four spaces both ends", "A\n    ```\n    o seu `cepa until` esta rodando\n    ```\nFim.", False),
    ("fence: claim after a fence closed with an indent", "A\n```\nx\n    ```\no seu `cepa until` esta rodando.", True),
    ("fence: claim after a fence closed at column 0", "A\n```\nx\n```\no seu `cepa until` esta rodando.", True),
    ("fence: opening indented with a space", "A\n ```\no seu `cepa until` esta rodando\n```\nFim.", False),
    ("fence: opening indented with a tab", "A\n\t```\no seu `cepa until` esta rodando\n```\nFim.", False),
    ("fence: closing indented with a space", "A\n```\nx\n ```\no seu `cepa until` esta rodando.", True),
    ("fence: closing indented with a tab", "A\n```\nx\n\t```\no seu `cepa until` esta rodando.", True),
    ("fence: never closed hides to the end", "A\n```\no seu `cepa until` esta rodando", False),
    ("fence: claim between two fences", "```\na\n```\no seu `cepa until` esta rodando.\n```\nb\n```", True),
    ("fence: two backticks are not a fence", "A\n``\no seu `cepa until` esta rodando\n``\nFim.", True),
    ("fence: two backticks do not close one", "```\nx\n``\no seu `cepa until` esta rodando\n```", False),
    ("fence: closing marker mid-line does not close", "```\nx ``` o seu `cepa until` esta rodando\n```\nz", False),
    ("edge whitespace: leading and trailing spaces are not part of the sentence",
     "   O seu run esta rodando.   ", True),
]
_bad_sw = [n for n, t, c in SWEEP if bool(RSL.run_claims(t)) != c]
check(f"(X3) {len(SWEEP)} frases do varrimento exaustivo se comportam como esperado",
      not _bad_sw, repr(_bad_sw))
# The owner words of the presupposing form: plain `run` is a claim only with one of them.
_OWNERS = ("seu", "sua", "seus", "suas", "este", "esta", "esse", "essa", "aquele",
           "aquela", "nosso", "nossa", "your", "this", "that", "my", "our")
_bad_ow = [w for w in _OWNERS if not RSL.run_claims(f"A fila segue quando {w} run terminar.")]
check("(X4) cada possessivo/demonstrativo de _OWNED faz o `run` solto virar afirmacao",
      not _bad_ow, repr(_bad_ow))
check("(X4b) controle: so o artigo nao basta", RSL.run_claims("A fila segue quando o run terminar.") == [])
_two = RSL.run_claims("O seu run esta rodando. O seu run segue rodando.")
check("(X5) duas frases afirmativas voltam as duas, em ordem, sem espaco nas pontas",
      _two == [("O seu run esta rodando.", False), ("O seu run segue rodando.", False)], repr(_two))
_edge = RSL.run_claims("   O seu run esta rodando.   ")
check("(X5b) espacos nas pontas da linha nao entram na frase devolvida",
      _edge == [("O seu run esta rodando.", False)], repr(_edge))
_dbl = RSL.run_claims("Nao.  O seu run esta rodando.")
check("(X5c) dois espacos depois do ponto nao entram na frase devolvida",
      _dbl == [("O seu run esta rodando.", False)], repr(_dbl))
_expl = RSL.run_claims("O seu cepa until esta rodando. O run esta rodando.")
check("(X5d) explicit=True so para `cepa until`, False para `run` solto",
      [e for _, e in _expl] == [True, False], repr(_expl))
_mix = RSL.run_claims("O run esta rodando e o seu cepa until esta rodando.")
check("(X5e) frase com os dois: explicit=True", [e for _, e in _mix] == [True], repr(_mix))
_mix2 = RSL.run_claims("O seu cepa until esta rodando e o run esta rodando.")
check("(X5f) frase com os dois, `cepa until` primeiro: explicit=True", [e for _, e in _mix2] == [True], repr(_mix2))
_rod = RSL.run_claims("A rodada desatendida segue rodando.")
check("(X5g) rodada qualificada e explicita", [e for _, e in _rod] == [True], repr(_rod))
_runs = RSL.run_claims("Os runs seguem rodando.")
check("(X5h) `runs` plural solto nao e explicito", [e for _, e in _runs] == [False], repr(_runs))
_pre = RSL.run_claims("Depois que o `cepa until` terminar.")
check("(X5i) forma presumida com `cepa until` e explicita", [e for _, e in _pre] == [True], repr(_pre))
_pre2 = RSL.run_claims("A fila segue quando seu run terminar.")
check("(X5j) forma presumida com `run` solto e nao explicita", [e for _, e in _pre2] == [False], repr(_pre2))

# ── the hook wiring, exhaustive sweep (2026-12-21) ─────────────────────────────
def raw_stop(report, payload_cwd="", proc_cwd=None, env_extra=None, hook=HOOK,
             pyargs=(), session="s-raw"):
    """The hook as a subprocess with full control: `payload_cwd` None drops the key,
    `proc_cwd` is the process directory, `pyargs` the interpreter flags."""
    payload = {"hook_event_name": "Stop", "session_id": session,
               "transcript_path": turn(report, changed=True), "stop_hook_active": False}
    if payload_cwd is not None:
        payload["cwd"] = str(payload_cwd)
    env = dict(os.environ, CEPA_REPORT_STYLE_DIR=str(STATE), CEPA_TELEMETRY_DIR=str(TELEM))
    env.update(env_extra or {})
    r = subprocess.run([sys.executable, *pyargs, str(hook)], input=json.dumps(payload),
                       capture_output=True, text=True, env=env,
                       cwd=str(proc_cwd) if proc_cwd else None)
    return block_reason(r.stdout)


_RUN_SENT = "O seu run está rodando agora."
_msg_run = stop_in(DEAD, claim_report(_RUN_SENT))
_EXPECTED = ('  - o relatório diz que há um run em andamento ("' + _RUN_SENT + '"), mas '
             'nenhum registro de run deste repositório está vivo (conferi '
             '.claude/queues/*/until/*.estado.json do clone principal) — tire ou '
             'corrija a frase; se o run é de outro repositório, diga qual\n')
check("(W1) a mensagem do desvio de run sai inteira, com a frase entre aspas",
      _EXPECTED in _msg_run, repr(_msg_run[:600]))

check("(W2) duas ids na frase, a viva primeiro e a morta depois → passa",
      stop_in(LIVE2, claim_report(
          "O seu run 2026-12-20-0900 e o run 2026-12-01-0800 estao rodando.")) == "")
_r16 = stop_in(LIVE2, claim_report(
    "O seu run 2026-12-20-0900 esta rodando. O seu run 2026-12-01-0800 esta rodando."))
check("(W3) a mensagem mostra a frase que falhou (a segunda), nao a primeira",
      claimed(_r16) and '("O seu run 2026-12-01-0800 esta rodando.")' in _r16
      and "2026-12-20-0900 esta rodando" not in _r16, repr(_r16[:400]))
check("(W4) frase de `run` solto pulada (sem registro) nao impede conferir a seguinte",
      claimed(stop_in(NO_RECORD, claim_report(
          "O seu run está rodando. O seu `cepa until` está rodando."))))
_r_both = stop_in(NO_RECORD, BAD + REAL_LINE, session="s-run-order")
check("(W5) o desvio de run vem depois dos outros desvios na mensagem",
      claimed(_r_both) and 0 < _r_both.index("jargão na abertura")
      < _r_both.index("o relatório diz que há um run"), repr(_r_both[:300]))
check("(W6) payload sem `cwd` → vale o diretório do processo",
      claimed(raw_stop(claim_report(REAL_LINE), payload_cwd=None, proc_cwd=NO_RECORD,
                       session="s-raw-6")))
_nogit = Path(tempfile.mkdtemp(prefix="nogit-"))
check("(W6b) `cwd` do payload vazio → vale o diretório do processo",
      claimed(raw_stop(claim_report(REAL_LINE), payload_cwd="", proc_cwd=NO_RECORD,
                       session="s-raw-6b")))
check("(W7) cwd do payload fora de repo, diretório do processo num repo sem run vivo → nao bloqueia",
      raw_stop(claim_report(REAL_LINE), payload_cwd=_nogit, proc_cwd=NO_RECORD,
               session="s-raw-7") == "")
(NO_RECORD / "sub" / "dir").mkdir(parents=True, exist_ok=True)
check("(W8) cwd num subdiretório do repo → confere a raiz do repo",
      claimed(stop_in(NO_RECORD / "sub" / "dir", claim_report(REAL_LINE))))
_WT = Path(tempfile.mkdtemp(prefix="gitdir-wt-", dir=TMP))
(_WT / ".claude" / "queues" / "q" / "until").mkdir(parents=True)
_GD = TMP / "gitdir-sep.git"
subprocess.run(["git", "init", "-q", "--bare", str(_GD)], check=True, capture_output=True)
check("(W9) diretório de trabalho cujo git dir não se chama .git e sem `.git` nele → nao e tratado como repo",
      raw_stop(claim_report(REAL_LINE), payload_cwd=_WT, proc_cwd=_WT,
               env_extra={"GIT_DIR": str(_GD), "GIT_WORK_TREE": str(_WT)},
               session="s-raw-9") == "")
_LINK = TMP / "linked-hook"
_LINK.mkdir()
(_LINK / "report-style-lint.py").symlink_to(HOOK)
check("(W10) hook chamado por symlink e em modo isolado (-I): ainda acha `_state` ao lado do arquivo real",
      claimed(raw_stop(claim_report(REAL_LINE), payload_cwd=NO_RECORD,
                       hook=_LINK / "report-style-lint.py", pyargs=("-I",),
                       session="s-raw-10")))
_MK = TMP / "marker-hooks"
_MK.mkdir()
(_MK / "report-style-lint.py").write_text(HOOK.read_text(encoding="utf-8"), encoding="utf-8")
(_MK / "_state.py").write_text(
    "import os\nopen(os.environ['CEPA_TEST_MARKER'], 'w').write('imported')\n"
    "raise RuntimeError('stop here')\n", encoding="utf-8")
_marker = TMP / "state-imported.marker"
raw_stop(GOOD, payload_cwd=NO_RECORD, hook=_MK / "report-style-lint.py",
         env_extra={"CEPA_TEST_MARKER": str(_marker)}, session="s-raw-11a")
check("(W11) relatório sem frase de run → `_state` nem é importado", not _marker.exists())
raw_stop(claim_report(REAL_LINE), payload_cwd=NO_RECORD, hook=_MK / "report-style-lint.py",
         env_extra={"CEPA_TEST_MARKER": str(_marker)}, session="s-raw-11b")
check("(W11b) com frase de run → `_state` é importado", _marker.exists())

# Boundary of the 140-character cut: 140 is shown whole, 141 is cut to 137 + `...`.
_BASE = "O seu run está rodando agora e "
_S140 = _BASE + "x" * (140 - len(_BASE) - 1) + "."
_S141 = _S140[:-1] + "x."
r140 = stop_in(DEAD, claim_report(_S140))
r141 = stop_in(DEAD, claim_report(_S141))
check("(E4b) frase de exatamente 140 caracteres aparece inteira",
      len(_S140) == 140 and claimed(r140) and _S140 in r140 and "..." not in r140.split(_S140)[1][:3],
      repr(r140[:400]))
check("(E4c) frase de 141 caracteres é cortada em 137 + `...`",
      len(_S141) == 141 and claimed(r141) and (_S141[:137] + "...") in r141
      and _S141 not in r141, repr(r141[:400]))

# D1: an error inside run_claim_deviation never blocks (hook copy whose
# `_state.py` raises at import), and the other deviations keep working.
BROKEN = TMP / "broken-hooks"
BROKEN.mkdir()
(BROKEN / "report-style-lint.py").write_text(HOOK.read_text(encoding="utf-8"),
                                             encoding="utf-8")
(BROKEN / "_state.py").write_text("raise RuntimeError('boom')\n", encoding="utf-8")


def stop_with_hook(hook, repo, report, session="s-run-broken"):
    payload = json.dumps({"hook_event_name": "Stop", "session_id": session,
                          "transcript_path": turn(report, changed=True),
                          "cwd": str(repo), "stop_hook_active": False})
    env = dict(os.environ, CEPA_REPORT_STYLE_DIR=str(STATE),
               CEPA_TELEMETRY_DIR=str(TELEM))
    r = subprocess.run([sys.executable, str(hook)], input=payload,
                       capture_output=True, text=True, env=env)
    return r.returncode, block_reason(r.stdout)


rc_d1, out_d1 = stop_with_hook(BROKEN / "report-style-lint.py", NO_RECORD,
                               claim_report(REAL_LINE))
check("(D1) erro dentro da checagem de run (_state quebrado) → exit 0 e sem bloqueio",
      rc_d1 == 0 and out_d1 == "", repr((rc_d1, out_d1[:300])))
rc_d1b, out_d1b = stop_with_hook(BROKEN / "report-style-lint.py", NO_RECORD,
                                 BAD + REAL_LINE, session="s-run-broken-2")
check("(D1b) com a checagem de run quebrada, os outros desvios ainda bloqueiam",
      rc_d1b == 0 and out_d1b != "" and not claimed(out_d1b), repr(out_d1b[:300]))
rc_d1c, out_d1c = stop_with_hook(HOOK, NO_RECORD, BAD + REAL_LINE, session="s-run-ok-2")
check("(D1c) controle: com o hook íntegro, o mesmo relatório bloqueia pelo run também",
      rc_d1c == 0 and claimed(out_d1c), repr(out_d1c[:300]))

# D9: the telemetry event carries the category.
check("(D9) o evento de telemetria traz `run-citada-sem-registro` em `tipos`",
      any("run-citada-sem-registro" in (e.get("tipos") or []) for e in report_events()))

# E4: a long claim sentence is shown cut at 137 characters plus `...`.
LONG = ("O seu run está rodando agora e a fila de trabalho segue sendo consumida "
        "item por item pelo mesmo processo de longa duração até chegar ao fim da "
        "lista inteira de itens.")
reason_e4 = stop_in(DEAD, claim_report(LONG))
check("(E4) frase de run com mais de 140 caracteres aparece cortada com `...`",
      len(LONG) > 140 and claimed(reason_e4) and (LONG[:137] + "...") in reason_e4
      and LONG not in reason_e4, repr(reason_e4[:500]))

# C6/C7: the run id is matched against the record's `run` field or its file name.
SPLIT = run_repo({"run": "2026-12-05-0900", "file": "2026-12-06-1000"})
check("(C6) id igual ao campo `run` do registro vivo (arquivo com outro nome) → passa",
      stop_in(SPLIT, claim_report("A run 2026-12-05-0900 está rodando e termina logo.")) == "")
check("(C7) id igual ao nome do arquivo do registro vivo (campo `run` diferente) → passa",
      stop_in(SPLIT, claim_report("A run 2026-12-06-1000 está rodando e termina logo.")) == "")
check("(C6/C7) id que não é nem o campo nem o arquivo → bloqueia",
      claimed(stop_in(SPLIT, claim_report("A run 2026-12-07-1100 está rodando e termina logo."))))

print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all report-style tests passed")
