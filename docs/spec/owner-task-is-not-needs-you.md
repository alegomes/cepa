# Especificação: an owner task does not put a working session under "Needs you"

**Status:** discarded
**Aberta em:** 2026-12-19    **Fechada em:** 2026-12-19
**Fontes lidas:** common/hooks/herdr-needs-you.py, docs/spec/pergunta-do-cepa-aparece-no-herdr.md (CS-1, CS-9, CS-10 and its owner answers), common/skills/plain-report/SKILL.md ("Tarefa sua vem com o passo a passo"), ~/.config/herdr-app/herdr.d.ts (`Status`), ~/.config/herdr-app/mods/agents/main.js (sections), transcript d19a5c7f of the wego-faturamento-backend session (run through `pending_question`)

## Como chegamos aqui
"Por que essa sessão está sinalizada como 'Needs You'?" (owner, 2026-12-19, with a screenshot of the wego-faturamento-backend session under "Needs you" while a background shell of about 40 min was still running; the only pending item was "Tarefa sua: aplicar os dois papéis novos em dev", a click on Sync in Argo CD).

## Problema
The Herdr Agents panel puts a session under "Needs you" whenever its report ends with a numbered item under "Decisões e próximos passos", even when the item is a task for the owner that does not stop the session, and even while the session keeps working with a background shell. The owner reads "Needs you" as "this session is stopped waiting for me", sees that it is not, and learns to ignore the notice.

## Escopo
Discarded on 2026-12-19: nothing to build. `herdr-needs-you.py` stays as specified in docs/spec/pergunta-do-cepa-aparece-no-herdr.md (CS-1, CS-9, CS-10).
### Entra
- Nothing.
### Não entra
- Changing the Agents panel or adding a fifth state: herdr-core knows only `working`, `blocked`, `done`, `idle` (`herdr.d.ts`, `Status`).
- The `cepa run` questions (CS-6/CS-7 of the previous spec): they are always real questions.

## Estado e migração
Nada.

## Critérios de sucesso
None: discarded.

## Perguntas em aberto
- [x] Should the hook tell an "owner task" from a question? — The owner asked back "what is the problem with every numbered item counting as a question?" (2026-12-19). Checked: plain-report makes every item a closed question, owner tasks included ("Você roda X?" with Onde/Comando/Done when), so the split has no basis in the format. Dropped.
- [x] A stopped session (no shell) whose report holds only owner tasks: which section? — Needs you (owner, 2026-12-19).
- [x] After the shell ends and Claude Code opens a turn by itself with no question (CS-10), does a pending task keep "Needs you"? — Yes (owner, 2026-12-19).
- [x] While a background shell runs, does a pending item put the session under "Needs you" (today, CS-9) or leave it under "Working" until the shell ends? — Keep the hook as it is and close this specification with nothing to build (owner, 2026-12-19). The notice of 2026-12-19 was true: the Argo CD Sync was the owner's to do and could be done during the 40 min the shell still had.

## Decided without asking

## Riscos e o que ficou de fora desta especificação
- The owner answered on 2026-12-11 (previous spec) that a question wins over a background shell (CS-9). This spec narrows that answer to what is a question; it does not reverse it without asking.
