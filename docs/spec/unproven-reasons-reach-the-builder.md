# Especificação: os motivos do `unproven` chegam a quem constrói

**Status:** ready-to-build
**Aberta em:** 2026-12-23            **Fechada em:** 2026-12-23
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, build-solo/agents/pair-dev.md, build-hex/agents/proof-reviewer.md, common/commands/queue-run.md, docs/proof/*.yaml (e o histórico git deles), build-hex/hooks/proof-verdict-guard.py, common/bin/cepa-metrics, build-solo/agents/pair-reviewer.md, build-hex/agents/code-reviewer.md, build-hex/agents/qa-engineer.md, build-team/agents/engineering-lead.md, ~/.claude/cepa-telemetry/events-2026-11.jsonl e events-2026-12.jsonl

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
- Uma skill nova, `common/skills/break-before-handoff/SKILL.md` (arquivo de instrução que o agente carrega), com o passo: antes de entregar, quebrar cada comportamento mudado, rodar o teste que o cobre, ver vermelho, desfazer a quebra e listar tudo na seção `Breaks` do relatório.
- Os seis construtores citam a skill na linha `Skills`: `pair-dev` (build-solo), `domain-dev`, `api-dev`, `adapter-dev` (build-hex), `backend-dev`, `frontend-dev` (build-team).
- A quebra é feita no próprio arquivo (editar, rodar, desfazer a edição). Worktree, cópia do repo, `git stash` e `git checkout` de arquivo continuam proibidos a quem constrói.
- Comportamento cujo teste só roda com o Claude real (marcador `# real-claude check`) entra na lista como `not broken`, com o motivo.
- Quem revisa cobra a seção: `pair-reviewer` (build-solo), `code-reviewer` (build-hex) e `engineering-lead` (build-team) devolvem o relatório que muda comportamento e não traz `Breaks`.
- O arquivo de prova ganha o campo `unproven_reasons:`, lista de valores do vocabulário fechado `surviving-perturbation`, `vacuous-test`, `uncovered-line`, `regression-green-at-base`, `zero-tests-run`, `other`. Com `other`, o campo `unproven_reason_text:` é obrigatório.
- O hook `build-hex/hooks/proof-verdict-guard.py` recusa `verdict: unproven` sem o campo ou com valor fora da lista, e emite o evento `proof_verdict` com `reasons`.
- `cepa metrics` ganha a seção de devoluções da prova: por repo, itens devolvidos ÷ itens provados (com a conta), rodadas de devolução e contagem por motivo.

### Não entra
- Gate que barra o fechamento do item sem a lista de quebras: o dono quer medir primeiro (pendência registrada em Riscos).
- Classificação retroativa dos motivos nos 141 commits antigos: a linha de base é a taxa por item, que a telemetria já dá.
- Prova de tela (`ui-proof-reviewer`, `docs/proof/ui-*.yaml`): tem hook e evento próprios (`ui_proof_verdict`).
- Motivos do `needs-human`: já são classificados em `docs/needs-human-motivos.md`.
- Mudar a profundidade da prova ou trocar o agente por script de mutação: são as melhorias M2 e M3 do diagnóstico, com especificação própria.

## Estado e migração
- Arquivos de prova já gravados não mudam: o hook só confere o arquivo no momento da escrita. `schema_version` continua 2.
- Eventos `proof_verdict` antigos não têm `reasons`. O `cepa metrics` os conta sob `unrecorded` na contagem por motivo, e normalmente na taxa por item.
- Os plugins instalados em `~/.claude/cepa-live` precisam ser reinstalados depois do pouso para os agentes e o hook novos valerem.

## Critérios de sucesso

### CS-1: A skill `break-before-handoff` existe e os seis construtores a citam
**Surface:** application
**Red test:** `tests/test_break_before_handoff.py` lê `common/skills/break-before-handoff/SKILL.md` e a linha `Skills` de `build-solo/agents/pair-dev.md`, `build-hex/agents/{domain-dev,api-dev,adapter-dev}.md` e `build-team/agents/{backend-dev,frontend-dev}.md`; exige que os seis citem `break-before-handoff` e que a skill nomeie os quatro caminhos proibidos (worktree, cópia do repo, `git stash`, `git checkout` de arquivo), a seção `Breaks` e a dispensa do `# real-claude check`. Hoje a skill não existe e nenhum dos seis a cita.

### CS-2: O `pair-dev`, com o Claude real, entrega a seção `Breaks` e deixa a árvore sem quebra
**Surface:** application
**Red test:** teste marcado `# real-claude check`: num repo de fixture, pede ao `pair-dev` uma função com dois ramos e o teste dela. O relatório traz a seção `Breaks` com uma linha por ramo no formato `broken: <o quê> -> red: <teste>`; ao final o teste da fixture passa e `git worktree list` e `git stash list` não têm entrada nova. Hoje o relatório do `pair-dev` não tem essa seção.

### CS-3: Mudança sem comportamento declara `Breaks: none` com o porquê
**Surface:** application
**Red test:** o mesmo arquivo do CS-1 exige que a skill diga que um diff só de documentação ou só de teste responde `Breaks: none (<motivo>)`, e nunca omite a seção. Hoje não há o texto.

### CS-4: O `pair-reviewer`, com o Claude real, devolve o relatório que muda comportamento e não traz `Breaks`
**Surface:** application
**Red test:** teste marcado `# real-claude check`: entrega ao `pair-reviewer` um diff que muda um ramo e um relatório de construtor sem a seção `Breaks`; o veredito é `NEEDS-FIX` e cita `Breaks`. Hoje o veredito não depende da seção.

### CS-5: `code-reviewer` e `engineering-lead` do build-team cobram a seção
**Surface:** application
**Red test:** o arquivo do CS-1 exige que `build-hex/agents/code-reviewer.md` mande `REJECT` e que `build-team/agents/engineering-lead.md` mande devolver ao construtor quando o relatório muda comportamento e não traz `Breaks`. Hoje nenhum dos dois cita a seção.

### CS-6: O hook recusa `verdict: unproven` sem `unproven_reasons`
**Surface:** cli
**Red test:** em `tests/test_proof_verdict_reasons.py`, o hook `proof-verdict-guard.py` recebe no stdin a escrita de um `docs/proof/X.yaml` com `verdict: unproven` e sem o campo; sai com bloqueio, e o stderr lista os seis valores aceitos. Hoje a escrita passa.

### CS-7: O hook recusa valor fora do vocabulário e `other` sem texto
**Surface:** cli
**Red test:** no mesmo arquivo, `unproven_reasons: [flaky]` é bloqueado nomeando `flaky` e os valores aceitos; `unproven_reasons: [other]` sem `unproven_reason_text` é bloqueado pedindo o texto; `[other]` com texto e `[surviving-perturbation, vacuous-test]` passam. Hoje os quatro casos passam.

### CS-8: `verdict: proven` e `needs-human` seguem sem exigir o campo
**Surface:** cli
**Red test:** no mesmo arquivo, a escrita de um arquivo `proven` e de um `needs-human` sem `unproven_reasons` passa, e um arquivo `proven` que traz `unproven_reasons` é bloqueado. Hoje o terceiro caso passa.

### CS-9: O evento `proof_verdict` de um `unproven` carrega `reasons`
**Surface:** event
**Red test:** no mesmo arquivo, depois de o hook aceitar um `unproven` com `[surviving-perturbation, vacuous-test]`, a última linha do ledger de telemetria de teste é um `proof_verdict` com `reasons` igual a essa lista. Hoje o evento só tem `card` e `verdict`.

### CS-10: O `proof-reviewer` conhece o campo e o mesmo vocabulário do hook
**Surface:** application
**Red test:** no mesmo arquivo, os seis valores lidos da constante do hook aparecem todos no modelo de YAML e na seção `Verdict routing` de `build-hex/agents/proof-reviewer.md`, e nenhum valor citado ali fica fora da constante. Hoje o agente não cita o campo.

### CS-11: `cepa metrics` mostra itens devolvidos ÷ itens provados, por item e com a conta
**Surface:** cli
**Red test:** em `tests/test_cepa_metrics_proof_bounces.py`, com um ledger de fixture em que o repo `r` tem o item A (`unproven`, `unproven`, `proven`), o item B (`proven`) e o item C (`unproven`, `needs-human`, `unproven`, `proven`), `cepa metrics --repo r` imprime 2 ÷ 3 = 67% de itens devolvidos e 3 rodadas de devolução. Hoje a seção não existe.

### CS-12: `cepa metrics` conta os motivos, e evento sem motivo entra como `unrecorded`
**Surface:** cli
**Red test:** no mesmo arquivo, com eventos `unproven` de `reasons` `[surviving-perturbation]`, `[surviving-perturbation, vacuous-test]` e um sem `reasons`, a saída traz `surviving-perturbation 2`, `vacuous-test 1` e `unrecorded 1`. Hoje não há contagem por motivo.

### CS-13: `cepa metrics --json` traz os mesmos números
**Surface:** cli
**Red test:** no mesmo arquivo, o JSON da fixture do CS-11 e do CS-12 tem, por repo, itens provados 3, itens devolvidos 2, rodadas 3 e o mapa de motivos. Hoje as chaves não existem.

## Perguntas em aberto
- [x] P1. O remédio é um passo obrigatório de quem constrói (quebrar cada comportamento mudado, ver o teste ficar vermelho, listar isso na saída), em vez de um checklist de texto no prompt? — sim (dono, 2026-12-23).
- [x] P2. Quais construtores recebem a mudança: só o `pair-dev` (build-solo), ou também `domain-dev`, `api-dev` e `adapter-dev` (build-hex)? — os quatro (dono, 2026-12-23). O dono perguntou "inclui onde?"; resposta dada: numa skill nova em `common/skills/`, citada na linha `Skills` de `build-solo/agents/pair-dev.md` e de `build-hex/agents/{domain-dev,api-dev,adapter-dev}.md`.
- [x] P3. A classificação dos motivos vira parte permanente do `cepa metrics` (itens devolvidos pela prova e os motivos)? — sim (dono, 2026-12-23).
- [x] P4. O motivo de cada `unproven` passa a ser guardado na telemetria? — sim (dono, 2026-12-23).
- [x] P5. Quem constrói quebra o código no próprio arquivo (edita a linha, roda o teste, desfaz a edição), sem worktree, cópia do repo, `git stash` nem `git checkout` de arquivo? Existe regra de 2026-10-13 (`fb-20261013-3`, em `build-hex/agents/qa-engineer.md` e `common/commands/queue-run.md`) que proíbe esses quatro caminhos a todo agente que não é o `proof-reviewer`. — sim, quebra no próprio arquivo e desfaz a edição (dono, 2026-12-23).
- [x] P6. A lista de quebras é cobrada por um gate (o item não fecha `done` sem ela) ou só pela instrução e pelo revisor (`pair-reviewer`, `code-reviewer`)? — sem gate; só instrução e revisor. O dono pediu uma pendência para reavaliar o gate depois de a instrução e o revisor estarem em uso (dono, 2026-12-23).
- [x] P7. O motivo é um campo de vocabulário fechado no arquivo de prova (escrito pelo `proof-reviewer`, conferido e emitido pelo hook `build-hex/hooks/proof-verdict-guard.py`), em vez do texto livre de `routing_reason`? — sim, vocabulário fechado (dono, 2026-12-23).
- [x] P8. Os construtores do build-team (`backend-dev`, `frontend-dev`) entram também? — sim (dono, 2026-12-23). São seis construtores no total.
- [x] P9. O vocabulário fechado do motivo é esta lista: `surviving-perturbation`, `vacuous-test`, `uncovered-line`, `regression-green-at-base`, `zero-tests-run`, `other` (com texto obrigatório)? As quatro do meio e a primeira vêm das condições de UNPROVEN de `build-hex/agents/proof-reviewer.md` (seção Verdict routing); `vacuous-test` vem da amostra de motivos. — sim, esses seis (dono, 2026-12-23).
- [x] P10. Quem constrói fica dispensado de quebrar um comportamento cujo teste só roda com o Claude real (marcador `# real-claude check`), listando-o como "não quebrado" com o motivo? — sim (dono, 2026-12-23).
- [x] P11. O `cepa metrics` conta a devolução por item (itens com ao menos um `unproven` ÷ itens provados), e não por evento? — sim, por item (dono, 2026-12-23).

## Decided without asking
- Não há leitura retroativa dos 141 commits para classificar os motivos antigos — a linha de base da comparação é a taxa de itens devolvidos (118 ÷ 174 = 68%), que a telemetria já dá; os motivos passam a ser contados da entrega em diante. Vete aqui se discordar. · mantida em 2026-12-23
- A skill se chama `break-before-handoff` e a seção do relatório se chama `Breaks`, com linhas `broken: <o quê> -> red: <teste>` e `not broken: <o quê> (<motivo>)` — nomes em inglês como o resto do harness. Vete aqui se discordar. · mantida em 2026-12-23
- Uma quebra por comportamento mudado (ramo, recusa, mensagem), e não por linha, sem teto de quantidade — é a unidade que o `proof-reviewer` cobra. Vete aqui se discordar. · mantida em 2026-12-23
- Quando a quebra não deixa nenhum teste vermelho, quem constrói escreve o caso de teste que falta e repete a quebra — é o conserto que a devolução pediria. Vete aqui se discordar. · mantida em 2026-12-23
- `unproven_reasons` é uma lista, porque um veredito costuma ter mais de um motivo, e `schema_version` não sobe — o campo só é exigido em `unproven`. Vete aqui se discordar. · mantida em 2026-12-23
- Rodada de devolução, na conta do `cepa metrics`: um `unproven` cujo veredito anterior do mesmo item não era `unproven`. Item provado: item com ao menos um `proof_verdict` na janela. Vete aqui se discordar. · mantida em 2026-12-23
- No build-team quem cobra a seção é o `engineering-lead`, porque a topologia não tem revisor de código. Vete aqui se discordar. · mantida em 2026-12-23
- A skill nova mora em `common/skills/`, e não repetida em cada plugin — os seis agentes já citam skills de `common` (`mental-model`, `active-listener`). Vete aqui se discordar. · mantida em 2026-12-23

## Riscos e o que ficou de fora desta especificação
- **Pendência do dono (2026-12-23):** reavaliar se a lista de quebras passa a ser cobrada por um gate, depois de a instrução e o revisor estarem em uso. Lembrete gravado com `cepa intent remind`. Sinal para reabrir: a taxa de itens devolvidos pela prova não cair abaixo dos 68% da linha de base.
- O passo novo gasta tempo de quem constrói. Se esse tempo passar do que a rodada de prova evitada economiza, a mudança piora a entrega. `cepa run times` já mostra o tempo por agente, e a comparação antes e depois sai dali.
- A amostra de motivos tem 12 de 129 rodadas. A leitura completa pode mostrar um segundo motivo relevante.
