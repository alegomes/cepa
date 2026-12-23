# Especificação: prova proporcional ao risco do item

**Status:** draft
**Aberta em:** 2026-12-23            **Fechada em:** -
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, build-hex/agents/proof-reviewer.md, build-hex/hooks/proof-verdict-guard.py, common/commands/queue-run.md (linhas 336-421), docs/spec/unproven-reasons-reach-the-builder.md, docs/proof/*.yaml (171 arquivos revisados de 2026-11-23 em diante), `cepa run times <run> --json` dos 25 runs mais recentes do repo cepa

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas, e a M2 (prova proporcional ao risco) é a terceira.

## Problema
O `proof-reviewer` (o agente que quebra cada linha mudada e exige que um teste fique vermelho) custa quase o mesmo que construir o item: 296 min contra 282 min do `pair-dev` no run `cepa/2026-12-21-1820`. Ele aplica o mesmo rito a um item de 5 linhas e a um de 300.

### O que a leitura mostrou (2026-12-23)
- Medida sobre 87 itens dos 25 runs mais recentes do repo cepa que têm arquivo de prova com `base_commit` e `head_commit`. "Linhas" são linhas somadas e removidas em código ou em prompt (`.md` de `agents/`, `skills/`, `commands/`), fora `tests/` e `docs/`.

| Linhas mudadas | Itens | Minutos de prova | Parte do total | Mediana por item |
|---|---|---|---|---|
| 0 | 5 | 129 | 129 ÷ 1867 = 7% | 16 min |
| 1 a 20 | 19 | 204 | 204 ÷ 1867 = 11% | 6 min |
| 21 a 100 | 33 | 508 | 508 ÷ 1867 = 27% | 10 min |
| mais de 100 | 30 | 1026 | 1026 ÷ 1867 = 55% | 20 min |

- Teto do ganho desta melhoria: os itens de até 20 linhas são 24 de 87 (28%) e levam 333 de 1867 minutos de prova (18%). Mesmo zerando a prova deles, a prova total cai 18%. A maior parte do tempo (55%) está nos itens de mais de 100 linhas, que esta melhoria não toca; quem ataca esses é a M3 (mutação mecânica antes do agente).
- Os 5 itens com zero linha de código ou prompt levaram 16 min de prova na mediana, mais que os de 1 a 20 linhas. São o caso mais claro de rito sem objeto.
- O diff `base_commit..head_commit` pode incluir commits de outro item quando o `base_commit` é antigo; a tabela é uma aproximação.
- Hoje não há nenhum nível de prova: o agente recebe o diff inteiro e decide sozinho quantas perturbações faz. O arquivo de prova não diz o tamanho do diff.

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
- [ ] P1. Quem decide o nível de prova do item é um comando (conta as linhas do diff e classifica), e não o agente?
- [ ] P2. Item sem nenhuma linha de código nem de prompt mudada (só `docs/` ou só texto) fecha sem chamar o `proof-reviewer`: o comando grava o arquivo de prova com o nível `none` e o guard confere o diff antes de aceitar?
- [ ] P3. A prova leve vale para item de até 20 linhas de código ou prompt, e nunca para item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/`, que fica sempre com a prova completa?

## Decided without asking
- (nenhuma ainda)

## Riscos e o que ficou de fora desta especificação
- O ganho é pequeno pelo teto medido (18% do tempo de prova). A prova é cerca de 46% da sessão do item (296 ÷ 648 no run `cepa/2026-12-21-1820`), então o teto na sessão do item é 18% × 46% = 8%.
