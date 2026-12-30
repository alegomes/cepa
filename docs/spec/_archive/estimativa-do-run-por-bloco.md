# Especificação: estimativa do painel Time que conta o bloco e diz quanto erra

**Status:** ready-to-build
**Aberta em:** 2026-12-19            **Fechada em:** 2026-12-19
**Fontes lidas:** docs/spec/tempos-do-run.md, docs/spec/blocos-de-fila.md, common/bin/_run_times.py, common/bin/cepa-run, tests/test_cepa_run_estimate.py

## Como chegamos aqui
"Estimativa em intervalo de 2hs e 30 min (between 14:28 and 16:56) não é estimativa, é chute. Além disso, fala que o run vai terminar daqui 3 dias e que há 30 itens a serem construídos. No entanto, o comando só pede a execução do bloco B, que tem 4 itens apenas" (dono, 2026-12-19, olhando `cepa run --to-the-end --block B cepa`).

## Problema
Com `--block B`, o painel `Time` diz "run ends about 22/12 03:43 (30 items left)", porque conta os 30 pendentes da fila inteira e não os 4 do bloco. A estimativa do item é uma faixa de 2h28 (percentil 20 a 80 de um histórico que vai de 24 min a 6h46), larga demais para decidir qualquer coisa.

## Escopo
### Entra
- Com `--block`, os itens que faltam são os itens em aberto do(s) bloco(s), na estimativa do run e na linha de largada.
- A estimativa do item vira um horário único (mediana do histórico) com o erro medido ao lado.
### Não entra
- Erro ao lado da linha do fim do run: o problema do run era a contagem, e o erro de uma soma de itens pede outra conta (dono, 2026-12-19).
- Medir o erro pelas estimativas gravadas no ledger: hoje são 7, todas da regra antiga (dono, 2026-12-19).
- Estimar por tamanho ou tipo de item: o histórico continua um só para o repo.
- Run sem `--block`: a contagem continua a da fila inteira, como hoje.

## Estado e migração
- `_run_times.estimate()` deixa de devolver `item_from`/`item_to` e passa a devolver `item_at` (início do item + mediana do histórico) e `typical_error` (mediana de |duração − mediana| dos mesmos itens, em segundos).
- O evento `estimativa` novo grava `item_previsto` e `erro_tipico_seg` no lugar de `item_de`/`item_ate`. Os eventos antigos ficam como estão nos ledgers: só os testes leem `item_de`/`item_ate`, nenhum leitor de produção.
- `tests/test_cepa_run_estimate.py` muda junto: as asserções de `ends between` e dos percentis 20 e 80 passam a ser da mediana e do erro típico.

## Critérios de sucesso

### CS-1: Com `--block`, a linha do fim do run conta só os itens em aberto do bloco
**Surface:** cli
**Red test:** `cepa run --block B` numa fila com 30 pendentes, dos quais 4 no bloco B, mostra na largada do primeiro item `estimate  run ends about HH:MM (4 items left)`, com HH:MM = largada + média × 4; hoje mostra `(30 items left)`.

### CS-2: Com `--block A,B`, os itens que faltam são a soma dos blocos nomeados
**Surface:** cli
**Red test:** `cepa run --block A,B` numa fila com 3 em aberto no bloco A, 2 no B e 10 fora deles mostra `(5 items left)`; hoje mostra `(15 items left)`.

### CS-3: Com `--block`, a linha de largada mostra o bloco e não a fila inteira
**Surface:** cli
**Red test:** `cepa run --block B` com 4 pendentes de 4 no bloco B imprime no cabeçalho `block B: 4 pending of 4`; hoje imprime `queue: 30 pending, 154 done`.

### CS-4: A estimativa do item é um horário único com o erro típico ao lado
**Surface:** cli
**Red test:** num repo com histórico de duração conhecida (mediana 92 min, erro típico 59 min), a largada às 13:53 mostra `estimate  a1 ends about 15:25 (typical error 59min, last 30 items)` e nenhuma linha `ends between`; hoje mostra `ends between`.

### CS-5: A conta da mediana e do erro típico está em `_run_times.estimate`
**Surface:** domain
**Red test:** `estimate(history, now, 3)` com um histórico de 10 valores conhecidos devolve `item_at == now + mediana` e `typical_error == mediana(|v − mediana|)`; hoje a função não devolve essas chaves.

### CS-6: O evento `estimativa` grava o horário previsto e o erro típico
**Surface:** event
**Red test:** depois da largada, o ledger tem um evento `estimativa` com `item_previsto` e `erro_tipico_seg` iguais aos do painel e `itens_restantes` igual aos itens do bloco; hoje o evento traz `item_de`/`item_ate` e `itens_restantes` da fila inteira.

## Perguntas em aberto
- [x] Contar só os itens do bloco quando houver `--block`? — sim (dono, 2026-12-19).
- [x] Trocar a faixa p20–p80 por horário único (mediana) com o erro real das estimativas passadas ao lado? — sim (dono, 2026-12-19).
- [x] De onde sai o erro ao lado do horário do item? — dos 30 itens do histórico: quanto cada um ficou longe da mediana (dono, 2026-12-19).
- [x] A linha do fim do run também mostra erro? — não, só o item (dono, 2026-12-19).

## Decided without asking
- A estimativa do run continua sendo a média dos 30 itens vezes os itens que faltam, e não a mediana: para somar vários itens, a média é a conta certa (a soma esperada de n itens é n vezes a média). Vete aqui se discordar.
- Com `--block A,B`, os itens que faltam são a soma dos itens em aberto (pending e in_progress) dos blocos nomeados, lida de `block_reports` do `cepa-queue batch`. Vete aqui se discordar.
- A linha de largada passa a dizer `block B: 3 pending of 4` em vez de `queue: 30 pending, 154 done` quando há `--block`. Vete aqui se discordar.
- O erro típico é a mediana de |duração − mediana| (metade dos itens ficou mais perto que isso), e não o desvio padrão: com itens de 24 min a 6h46, o desvio padrão é puxado pelos dois ou três mais longos. Vete aqui se discordar.
- Formato do item: `ends about HH:MM (typical error Xmin, last N items)`, com X arredondado ao minuto e no formato `1h05` acima de 60 min. Vete aqui se discordar.
- Itens que faltam com `--block` contam `pending` e `in_progress` do bloco, e não contam `blocked` nem `dropped`, igual à regra da fila inteira. Vete aqui se discordar.
- A regra de menos de 10 itens no histórico (`no estimate yet`) continua igual. Vete aqui se discordar.
- O veto da faixa p20–p80 foi gravado na decisão #10 de docs/spec/tempos-do-run.md. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- O erro típico de hoje (59 min sobre mediana de 1h32) mostra que o horário do item vai errar muito com frequência. A spec torna isso visível, não o resolve. Estimar por tipo de item é o passo seguinte, se o dono quiser.
- A linha do run continua sem erro: um run de 4 itens previsto para as 22:10 pode facilmente acabar horas antes ou depois.
