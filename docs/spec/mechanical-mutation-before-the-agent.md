# Especificação: mutação mecânica antes do `proof-reviewer`

**Status:** draft
**Aberta em:** 2026-12-23            **Fechada em:** -
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, docs/spec/proof-proportional-to-risk.md, docs/spec/unproven-reasons-reach-the-builder.md, build-hex/agents/proof-reviewer.md, common/bin/cepa-isolate, docs/proof/*.yaml dos repos cepa (184 arquivos), wego-faturamento-backend (109) e wego-digitacao-backend (24) revisados de 2026-11-23 em diante, `pom.xml` do wego-faturamento-backend

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas. A M3 (mutação mecânica antes do agente) virou a quarta em 2026-12-23, quando a medida da M2 mostrou que os itens de mais de 100 linhas concentram 55% do tempo de prova no repo cepa e 86% nos repos WeGo.

## Problema
O `proof-reviewer` (o agente que quebra cada linha mudada e exige que um teste fique vermelho) faz cada quebra à mão: lê o trecho, escolhe a quebra, edita o arquivo numa cópia descartável do repo, roda o teste, lê o resultado, desfaz. É trabalho de máquina feito por um modelo, uma quebra por vez.

### O que a leitura mostrou (2026-12-23)
- Quebras por arquivo de prova, contando as linhas de resultado da seção `perturbation` dos arquivos revisados de 2026-11-23 em diante: cepa, 1825 em 184 arquivos (mediana 9, média 9,9); wego-faturamento-backend, 1433 em 109 (mediana 10, média 13,1); wego-digitacao-backend, 220 em 24 (mediana 7, média 9,2). A conta inclui uma ou duas linhas de linha de base e de limpeza por arquivo.
- Tempo por quebra, aproximado: no cepa, 1867 min de prova ÷ 87 itens = 21 min por item, ÷ 10 quebras = cerca de 2 min por quebra. Nos repos WeGo, 4175 ÷ 120 = 35 min por item, ÷ 12 quebras = cerca de 3 min.
- Toda prova usa a técnica manual: 316 de 317 arquivos têm `technique: perturbation`. O PIT (a ferramenta de mutação para Java que o `proof-reviewer` pode usar como atalho) aparece em 1 de 109 provas do wego-faturamento-backend, embora o `pom.xml` desse repo já o configure nos módulos `domain`, `application` e `infrastructure`.
- No repo cepa não há ferramenta de mutação instalada. O código de lá é Python, shell e prompt em markdown.
- Quebrar shell já causou acidente: em 2026-12-13 uma quebra virou `kill -s TERM -- -1` e matou todas as sessões abertas. Daí o `cepa isolate` (roda um comando sem deixá-lo sinalizar processos de fora), que o `proof-reviewer` é obrigado a usar.
- A regra de hoje para Java continua valendo como contexto: mutante morto por teste interno não prova mudança que alcança HTTP; essa precisa de um teste externo (`@QuarkusTest`) vermelho.

## Escopo
### Entra
- Um comando do `cepa` quebra as linhas mudadas do item, roda os testes e entrega a lista de quebras mortas e sobreviventes (P1).
- Primeira versão: Python, com a quebra feita pelo comando, e Java nos módulos em que o `pom.xml` já configura o PIT (P2).
- Quebra morta pelo comando conta como prova; o agente só trata as sobreviventes. Mudança em Java que alcança HTTP continua exigindo a quebra contra o teste externo (P3).
- Por quebra, rodam só os testes ligados ao arquivo: os de nome casado e os que o item mudou (P4).
### Não entra
- (a preencher com as respostas)

## Estado e migração
(a preencher)

## Critérios de sucesso
(a preencher)

## Perguntas em aberto
- [x] P1. A mutação vira um comando do `cepa` que roda antes do `proof-reviewer`, quebra as linhas mudadas do item, roda os testes e entrega ao agente a lista de quebras mortas e sobreviventes? Resposta do dono (2026-12-23): sim.
- [x] P2. A primeira versão cobre Python (mutação feita pelo próprio comando) e Java nos módulos em que o `pom.xml` já configura o PIT, deixando shell e prompt em markdown com o agente? Resposta do dono (2026-12-23): sim.
- [x] P3. Quebra morta pelo comando conta como prova e o agente não a refaz, mantida a exceção de hoje: mudança em Java que alcança HTTP continua exigindo do agente a quebra contra o teste externo? Resposta do dono (2026-12-23): sim.
- [x] P4. Para cada quebra o comando roda só os testes ligados ao arquivo (os de nome casado e os que o item mudou), e não a suíte inteira? Resposta do dono (2026-12-23): sim.
- [ ] P5. Quem roda o comando é o próprio `proof-reviewer`, como primeiro passo dele, para que a regra de que só ele abre cópia descartável do repo durante o run continue sem exceção?
- [ ] P6. O comando faz no máximo 40 quebras por item e lista as linhas mudadas que ficaram sem quebra, que continuam por conta do agente?
- [ ] P7. O resultado bruto do comando (cada quebra, o teste rodado, morta ou sobrevivente) fica versionado ao lado do arquivo de prova, em `docs/proof/<item>.mutants.yaml`?
- [ ] P8. A construção sai em dois cortes, Python primeiro e Java com PIT depois, com a medida do tempo de prova por item entre um e outro decidindo se o segundo corte segue?

## Decided without asking
- (nenhuma ainda)

## Riscos e o que ficou de fora desta especificação
- O ganho não está medido: depende de quanto dos 2 a 3 minutos por quebra é o agente pensando e quanto é o teste rodando. A mutação mecânica só tira a primeira parte.
