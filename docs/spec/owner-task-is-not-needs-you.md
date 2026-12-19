# Especificação: an owner task does not put a working session under "Needs you"

**Status:** draft
**Aberta em:** 2026-12-19    **Fechada em:** -
**Fontes lidas:** common/hooks/herdr-needs-you.py, docs/spec/pergunta-do-cepa-aparece-no-herdr.md (CS-1, CS-9, CS-10 and its owner answers), common/skills/plain-report/SKILL.md ("Tarefa sua vem com o passo a passo"), ~/.config/herdr-app/herdr.d.ts (`Status`), ~/.config/herdr-app/mods/agents/main.js (sections), transcript d19a5c7f of the wego-faturamento-backend session (run through `pending_question`)

## Como chegamos aqui
"Por que essa sessão está sinalizada como 'Needs You'?" (owner, 2026-12-19, with a screenshot of the wego-faturamento-backend session under "Needs you" while a background shell of about 40 min was still running; the only pending item was "Tarefa sua: aplicar os dois papéis novos em dev", a click on Sync in Argo CD).

## Problema
The Herdr Agents panel puts a session under "Needs you" whenever its report ends with a numbered item under "Decisões e próximos passos", even when the item is a task for the owner that does not stop the session, and even while the session keeps working with a background shell. The owner reads "Needs you" as "this session is stopped waiting for me", sees that it is not, and learns to ignore the notice.

## Escopo
### Entra
- (to be filled by the interview)
### Não entra
- Changing the Agents panel or adding a fifth state: herdr-core knows only `working`, `blocked`, `done`, `idle` (`herdr.d.ts`, `Status`).
- The `cepa run` questions (CS-6/CS-7 of the previous spec): they are always real questions.

## Estado e migração
(to be filled by the interview)

## Critérios de sucesso
(to be filled by the interview)

## Perguntas em aberto

## Decided without asking

## Riscos e o que ficou de fora desta especificação
- The owner answered on 2026-12-11 (previous spec) that a question wins over a background shell (CS-9). This spec narrows that answer to what is a question; it does not reverse it without asking.
