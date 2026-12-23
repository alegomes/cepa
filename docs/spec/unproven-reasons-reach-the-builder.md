# Especificação: os motivos do `unproven` chegam a quem constrói

**Status:** draft
**Aberta em:** 2026-12-23            **Fechada em:** -
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, build-solo/agents/pair-dev.md, build-hex/agents/proof-reviewer.md, common/commands/queue-run.md, docs/proof/*.yaml (e o histórico git deles), ~/.claude/cepa-telemetry/events-2026-11.jsonl e events-2026-12.jsonl

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas, começando pela M1.

## Problema
O `proof-reviewer` (agente que quebra cada linha mudada e exige que um teste fique vermelho) devolve a maioria dos itens ao menos uma vez, e cada devolução custa mais uma rodada de construir e provar. Quem constrói não recebe nada do que as devoluções anteriores ensinaram: o `pair-dev` tem 32 linhas de instrução e nenhuma fala de prova.

### O que a leitura mostrou (2026-12-23)
- Repo cepa, de 2026-11-23 a 2026-12-23: 426 eventos `proof_verdict` em 174 itens. 118 itens tiveram ao menos um `unproven` (118 ÷ 174 = 68%), e 107 deles terminaram `proven`.
- Os 201 eventos `unproven` são 129 rodadas de devolução: o mesmo arquivo de prova é regravado mais de uma vez na mesma rodada (conta: um `unproven` só abre rodada quando o veredito anterior do item não era `unproven`).
- O motivo não fica em disco: `docs/proof/<item>.yaml` é sobrescrito quando o item é provado de novo (hoje 1 `unproven` em 472 arquivos). O texto do motivo (`routing_reason`) só existe no histórico git, em 141 commits.
- Amostra de 12 motivos lidos no histórico: os 12 dizem a mesma coisa. Uma parte das linhas mudadas pode ser quebrada sem nenhum teste ficar vermelho, por falta de caso de teste ou por caso vazio (o teste passa por outro ramo).
- A telemetria não guarda o motivo, só `card` e `verdict`.

## Escopo
### Entra
- (a preencher com as respostas)
### Não entra
- (a preencher com as respostas)

## Estado e migração
(a preencher)

## Critérios de sucesso
(a preencher)

## Perguntas em aberto
- [x] P1. O remédio é um passo obrigatório de quem constrói (quebrar cada comportamento mudado, ver o teste ficar vermelho, listar isso na saída), em vez de um checklist de texto no prompt? — sim (dono, 2026-12-23).
- [x] P2. Quais construtores recebem a mudança: só o `pair-dev` (build-solo), ou também `domain-dev`, `api-dev` e `adapter-dev` (build-hex)? — os quatro (dono, 2026-12-23). O dono perguntou "inclui onde?"; resposta dada: numa skill nova em `common/skills/`, citada na linha `Skills` de `build-solo/agents/pair-dev.md` e de `build-hex/agents/{domain-dev,api-dev,adapter-dev}.md`.
- [x] P3. A classificação dos motivos vira parte permanente do `cepa metrics` (itens devolvidos pela prova e os motivos)? — sim (dono, 2026-12-23).
- [x] P4. O motivo de cada `unproven` passa a ser guardado na telemetria? — sim (dono, 2026-12-23).
- [x] P5. Quem constrói quebra o código no próprio arquivo (edita a linha, roda o teste, desfaz a edição), sem worktree, cópia do repo, `git stash` nem `git checkout` de arquivo? Existe regra de 2026-10-13 (`fb-20261013-3`, em `build-hex/agents/qa-engineer.md` e `common/commands/queue-run.md`) que proíbe esses quatro caminhos a todo agente que não é o `proof-reviewer`. — sim, quebra no próprio arquivo e desfaz a edição (dono, 2026-12-23).
- [x] P6. A lista de quebras é cobrada por um gate (o item não fecha `done` sem ela) ou só pela instrução e pelo revisor (`pair-reviewer`, `code-reviewer`)? — sem gate; só instrução e revisor. O dono pediu uma pendência para reavaliar o gate depois de a instrução e o revisor estarem em uso (dono, 2026-12-23).
- [x] P7. O motivo é um campo de vocabulário fechado no arquivo de prova (escrito pelo `proof-reviewer`, conferido e emitido pelo hook `build-hex/hooks/proof-verdict-guard.py`), em vez do texto livre de `routing_reason`? — sim, vocabulário fechado (dono, 2026-12-23).
- [ ] P8. Os construtores do build-team (`backend-dev`, `frontend-dev`) entram também? — sim (dono, 2026-12-23). São seis construtores no total.
- [ ] P9. O vocabulário fechado do motivo é esta lista: `surviving-perturbation`, `vacuous-test`, `uncovered-line`, `regression-green-at-base`, `zero-tests-run`, `other` (com texto obrigatório)? As quatro do meio e a primeira vêm das condições de UNPROVEN de `build-hex/agents/proof-reviewer.md` (seção Verdict routing); `vacuous-test` vem da amostra de motivos.
- [ ] P10. Quem constrói fica dispensado de quebrar um comportamento cujo teste só roda com o Claude real (marcador `# real-claude check`), listando-o como "não quebrado" com o motivo?
- [ ] P11. O `cepa metrics` conta a devolução por item (itens com ao menos um `unproven` ÷ itens provados), e não por evento?

## Decided without asking
- Não há leitura retroativa dos 141 commits para classificar os motivos antigos — a linha de base da comparação é a taxa de itens devolvidos (118 ÷ 174 = 68%), que a telemetria já dá; os motivos passam a ser contados da entrega em diante. Vete aqui se discordar.
- A skill nova mora em `common/skills/`, e não repetida em cada plugin — os quatro agentes já citam skills de `common` (`mental-model`, `active-listener`). Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- **Pendência do dono (2026-12-23):** reavaliar se a lista de quebras passa a ser cobrada por um gate, depois de a instrução e o revisor estarem em uso. Lembrete gravado com `cepa intent remind`. Sinal para reabrir: a taxa de itens devolvidos pela prova não cair abaixo dos 68% da linha de base.
- O passo novo gasta tempo de quem constrói. Se esse tempo passar do que a rodada de prova evitada economiza, a mudança piora a entrega. `cepa run times` já mostra o tempo por agente, e a comparação antes e depois sai dali.
- A amostra de motivos tem 12 de 129 rodadas. A leitura completa pode mostrar um segundo motivo relevante.
