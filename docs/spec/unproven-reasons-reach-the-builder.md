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
- [ ] P1. O remédio é um passo obrigatório de quem constrói (quebrar cada comportamento mudado, ver o teste ficar vermelho, listar isso na saída), em vez de um checklist de texto no prompt?
- [ ] P2. Quais construtores recebem a mudança: só o `pair-dev` (build-solo), ou também `domain-dev`, `api-dev` e `adapter-dev` (build-hex)?
- [ ] P3. A classificação dos motivos vira comando permanente (`cepa metrics` passa a mostrar itens devolvidos pela prova e os motivos), ou é uma leitura feita uma vez?
- [ ] P4. O motivo de cada `unproven` passa a ser guardado (na telemetria ou num arquivo que não é sobrescrito), para a medição não depender do histórico git?

## Decided without asking
- (nenhuma ainda)

## Riscos e o que ficou de fora desta especificação
- A amostra de motivos tem 12 de 129 rodadas. A leitura completa pode mostrar um segundo motivo relevante.
