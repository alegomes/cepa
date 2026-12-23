# Especificação: build completo por lote de itens no `cepa run`

**Status:** draft
**Aberta em:** 2026-12-23            **Fechada em:** -
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, common/bin/cepa-run (linhas 2199-2225, 10729-10912, 11395-11566), docs/cepa-until.md (seções do build completo e "Hook that only counts after reinstalling"), BACKLOG.md (seção "O supervisor da run refaz build completo de 40 minutos sobre vermelho determinístico"), tests/run-all.sh, .claude/quick-check, registros `.jsonl` dos runs de 2026-12-18 em diante nos repos cepa e wego-faturamento-backend

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas, e a M5 (build completo por lote) é a segunda.

## Problema
O build completo (a suíte inteira que o supervisor do `cepa run` roda na branch do run) toma 27% do tempo do run no repo cepa: 13h18 de 49h30 nos 10 últimos runs, 52 builds para 47 itens entregues. Cada item espera cerca de 15 minutos de suíte antes de o seguinte começar.

### O que a leitura mostrou (2026-12-23)
- O build por par de itens já existe desde 2026-11-26 (commit `8b442f75`): o supervisor adia o build de um item (`verify_adiado`) e roda um build só depois do item seguinte. Se vier vermelho, ele roda só os arquivos que falharam no commit em que o primeiro item terminou, e isso diz qual dos dois quebrou.
- O adiamento quase não dispara no repo cepa: de 2026-12-18 em diante, 6 adiamentos para 59 itens `done` (6 ÷ 59 = 10%). No wego-faturamento-backend: 13 para 28 (46%).
- Uma das condições do adiamento é o item não ter mexido em `<plugin>/hooks/` nem `<plugin>/bin/` (`changed_hooks`). No repo cepa a maioria dos itens mexe: nos 10 últimos runs houve 40 reinstalações de plugins para 47 itens entregues. O supervisor só reinstala os plugins depois de o build completo do item ficar verde, então esses itens nunca entram num par.
- As outras condições: o tipo de build é conhecido, já houve um build medido no run (o primeiro item nunca é adiado) e, em run com prazo, cabem dois builds mais a reserva.
- A checagem por item já existe do lado do agente: `cepa queue finish --status done` roda o comando de `.claude/quick-check` (no cepa, `tests/run-all.sh --quick`, os testes que olham o repo inteiro).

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
- [ ] P1. O par vira lote de até N itens, com N configurável e padrão 4?
- [ ] P2. No repo cepa, o item que mexe em `hooks/` ou `bin/` de plugin também entra no lote, com a reinstalação dos plugins feita logo depois de a checagem do item passar (sem esperar o build completo) e desfeita se o build do lote vier vermelho?
- [ ] P3. Entre um item e o seguinte, o supervisor roda ele mesmo a checagem do item: o comando de `.claude/quick-check` mais os arquivos de teste cujo nome casa com os arquivos mudados? O mapa real de dependência entre teste e código fica para a M6.
- [ ] P4. No vermelho do lote, o supervisor acha o culpado rodando os arquivos que falharam no commit final de cada item (como faz hoje no par), tira da branch do run o culpado e todos os itens depois dele, e devolve os de depois a `pending` sem culpa?

## Decided without asking
- (nenhuma ainda)

## Riscos e o que ficou de fora desta especificação
- O ganho estimado no diagnóstico (de 52 builds para cerca de 13) supõe que todo item entra em lote. Com a exclusão de hooks e bin mantida, o ganho no repo cepa fica perto de zero.
