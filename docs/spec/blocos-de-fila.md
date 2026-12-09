# Especificação: Blocos de fila (rodar só uma parte de uma fila grande)

**Status:** ready-to-build
**Aberta em:** 2026-12-09            **Fechada em:** 2026-12-09
**Fontes lidas:** BACKLOG.md (§ Blocos de fila), .claude/queues/cepa/queue.yaml (commit 506e83c5, blocos A-F no `why`), common/plan-schema.yaml, common/bin/cepa-run, common/bin/cepa-queue

## Como chegamos aqui
"gostei do conceito de "Blocos" que você criou. Que tal institucionalizarmos isso na estrutura do harness para permitir a execução de partes de uma fila muito grande?" (dono, 2026-12-09, sessão cepa · main · construction)

## Problema
A fila `cepa` tem 26 itens abertos. O `cepa run` só escolhe a fila e um limite de tempo, e o corte mais próximo, `cepa queue batch --max N`, corta por quantidade e não por assunto. Os blocos A a F criados em 2026-12-09 vivem só como texto no `why` de cada item, então nenhum run sabe parar no fim de um bloco.

## Escopo
### Entra
- `cepa run <fila> --block <id>`: executa só os itens do bloco e para quando o bloco não tem item executável.
- `cepa queue status` agrupa os itens por bloco, com progresso.
- Migração da fila `cepa`: os blocos A-F saem do texto do `why` e viram campos.
- `/common:queue` propõe blocos ao escrever uma fila grande.
- Alocar um item novo num bloco existente, explicitamente (`--block`) ou pelo agente que adiciona o item, e trocar o bloco de um item que já existe.
- `/common:next` mostra o bloco do próximo item e o progresso desse bloco.
### Não entra
- Waves do Maestro: são execução paralela em worktrees, outro conceito.
- Uma fila por bloco: alternativa descartada no BACKLOG (multiplica arquivos, registros e pousos e perde a ordem única).
- Migrar outras filas além da `cepa`: nenhuma outra tem blocos hoje.
- `--block` junto com `--all`: blocos são de uma fila, e `--all` atravessa várias.
- Filtrar o `/common:next` por bloco: ele só mostra o bloco, não escolhe por ele.

## Estado e migração
- Schema da fila `single-track` (`common/plan-schema.yaml`) ganha dois campos opcionais: a lista `blocks:` no topo (cada bloco com `id`, `name` e `objective`) e o campo `block:` em cada item. Fila sem `blocks:` continua válida e se comporta como hoje, então nenhuma fila existente quebra.
- A ordem da lista `items:` continua sendo a ordem de execução. O bloco agrupa e não reordena.
- Fila `cepa`: os blocos A-F viram entradas de `blocks:` (nome tirado do parêntese que hoje está no `why`, por exemplo A = "o run perde tempo ou entrega errado"). Cada um dos 26 itens priorizados em blocos ganha `block:`, e o prefixo "Bloco X (...) · posição N de 26 entre os abertos:" sai do `why`, porque o campo passa a carregar essa informação. Os itens `done` e `dropped` e o próprio item `blocos-de-fila`, adicionado depois da divisão, ficam sem bloco.

## Critérios de sucesso

### CS-1: `cepa queue validate` aceita uma fila com `blocks:` e `block:`, e recusa item com bloco não declarado e bloco intercalado com outro
**Surface:** cli
**Red test:** numa fila com blocos A e B, `cepa queue validate` sai 0 quando os itens do A vêm todos antes dos do B, e sai diferente de 0 citando o item quando um item do A está entre dois do B ou quando um item aponta para o bloco Z não declarado; hoje o validador ignora os dois campos e sai 0 nos três casos.

### CS-2: `cepa run <fila> --block A` executa só os itens do bloco A, na ordem da fila, e para quando o A não tem item executável
**Surface:** cli
**Red test:** numa fila com A (2 itens prontos) e B (1 item pronto), `cepa run fila --block A --to-the-end` com o executor de teste dispara exatamente os 2 itens do A e termina sem tocar o do B; hoje `--block` é argumento desconhecido e o comando sai 2.

### CS-3: quando o run para com itens do bloco ainda abertos, o relatório final nomeia cada um e o que o trava
**Surface:** cli
**Red test:** numa fila em que o bloco A tem 1 item pronto e 1 item com `blocked_by` aberto, o relatório final de `cepa run fila --block A` contém o id do item travado e o motivo (a dependência); hoje o relatório não tem seção de bloco.

### CS-4: `--block A,B` roda os dois blocos na ordem da fila e para quando os dois acabam
**Surface:** cli
**Red test:** numa fila com A, B e C, cada um com 1 item pronto, `cepa run fila --block A,B --to-the-end` dispara os itens do A e do B, nessa ordem, e não o do C; hoje sai 2 por argumento desconhecido.

### CS-5: `--block` com id não declarado ou junto com `--all` é recusado antes de qualquer item rodar
**Surface:** cli
**Red test:** `cepa run fila --block Z` sai diferente de 0 listando os blocos declarados, e `cepa run --all --block A` sai diferente de 0 dizendo que blocos são de uma fila só, os dois sem reservar item nenhum; hoje os dois saem por argumento desconhecido, sem a lista de blocos.

### CS-6: `cepa queue status` agrupa os itens por bloco, com progresso, e mostra os sem bloco num grupo próprio
**Surface:** cli
**Red test:** numa fila com A (1 done de 2) e um item sem bloco, `cepa queue status fila` mostra uma linha "A · <nome> · 1/2" com os dois itens embaixo e um grupo "sem bloco" com o terceiro; hoje a saída é a lista plana.

### CS-7: `cepa queue add --block C` põe o item no fim do bloco C, e `--before` fora do C é recusado
**Surface:** cli
**Red test:** numa fila com B e C (2 itens cada), `cepa queue add fila novo --title t --block C` grava o item logo depois do último do C, e `cepa queue add fila outro --title t --block C --before <item do B>` sai diferente de 0; hoje `--block` é argumento desconhecido.

### CS-8: trocar o bloco de um item existente move o item para o fim do bloco novo
**Surface:** cli
**Red test:** numa fila com B e C, `cepa queue move fila <item do B> --block C` deixa o item com `block: C` e logo depois do último item do C, e o validador continua saindo 0; hoje o subcomando não existe.

### CS-9: numa fila com blocos, `cepa queue add` sem `--block` lista os blocos com objetivo, e o agente que adiciona aloca o item e diz no relatório e no `why` em qual bloco pôs
**Surface:** application
**Red test:** numa fila com blocos, `cepa queue add fila novo --title t` sai 0 e imprime os blocos com `id` e `objective` e a dica de usar `--block`; e uma sessão que captura um item fora do modo numa fila com blocos termina com o item com `block:` preenchido e uma linha "pus <id> no bloco <X>" no relatório; hoje o add não imprime blocos e o item fica sem bloco.

### CS-10: `/common:queue` grava blocos ao escrever uma fila com 10 ou mais itens abertos, e mostra a divisão no relatório
**Surface:** application
**Red test:** `/common:queue` escrevendo uma fila de 12 itens abertos a partir de uma spec produz um `queue.yaml` com `blocks:` não vazio, todo item aberto com `block:`, `cepa queue validate` saindo 0, e um relatório que lista nome, objetivo e itens de cada bloco; com 9 itens, a fila sai sem `blocks:`; hoje a fila sai sem `blocks:` nos dois casos.

### CS-11: `cepa queue batch --json` traz o bloco do próximo item e o progresso desse bloco, e o `/common:next` mostra os dois
**Surface:** cli
**Red test:** numa fila em que o próximo item é do bloco C (1 done de 5), `cepa queue batch fila --max 1 --json` tem `block: C` e o progresso 1/5 no item; hoje o JSON não tem campo de bloco.

### CS-12: a fila `cepa` migrada declara os blocos A-F, os 26 itens priorizados têm `block:`, e o prefixo "Bloco X (...)" sai do `why`
**Surface:** cli
**Red test:** `cepa queue validate cepa` sai 0, `cepa queue status cepa` mostra os grupos A a F com 5, 3, 5, 4, 2 e 7 itens, e nenhum `why` começa com "Bloco "; hoje o status é plano e 26 `why` começam com "Bloco ".

## Perguntas em aberto
- [x] Quais partes entram (run --block, status por bloco, migrar a fila cepa, /common:queue sugere blocos)? — as quatro.
- [x] Com `--block A`, se o A só tem itens travados, o run passa ao B? — não: para e o relatório nomeia cada item do A que ficou e o que o trava.
- [x] Item sem bloco é válido numa fila com blocos? — sim, opcional; mas deve ser possível alocá-lo num bloco existente, explicitamente ou por sugestão do harness.
- [x] Os itens de um bloco precisam ficar juntos na ordem da fila? — sim: o validador recusa item de um bloco no meio de outro.
- [x] Quem sugere o bloco de um item novo, e a sugestão espera confirmação? — o agente que adiciona o item aloca direto no bloco cujo objetivo casa com o item e avisa no relatório e no `why`; o dono veta depois.
- [x] Em que posição entra um item alocado num bloco? — no fim do bloco; `--before` só vale apontando para item do mesmo bloco.
- [x] `cepa run` aceita mais de um bloco (`--block A,B`)? — sim, roda na ordem da fila e para quando todos acabam.
- [x] A partir de quantos itens abertos o `/common:queue` propõe blocos? — 10.

## Decided without asking
- Bloco tem três campos: `id` curto (a fila cepa usa letras), `name` e `objective`. O `objective` é o que o agente compara com o item novo para alocar. Vete aqui se discordar.
- A regra de "bloco junto" vale só entre itens que têm bloco: item sem bloco pode estar em qualquer posição sem quebrar a contiguidade de ninguém. Senão o primeiro `cepa queue add` sem bloco no fim da fila já seria inválido. Vete aqui se discordar.
- `--block` combina com a janela do run (`--for`, `--until`, `--to-the-end`): o run para no que vier primeiro, o fim do tempo ou o fim do bloco. Vete aqui se discordar.
- Trocar o bloco de um item é um subcomando novo, `cepa queue move <fila> <id> --block <X>`, porque o `add` só cria. Vete aqui se discordar.
- Na migração da fila `cepa`, os itens `done` e `dropped` ficam sem bloco: os blocos A-F foram feitos só para os 26 abertos. Vete aqui se discordar.
- O prefixo "Bloco X (...) · posição N de 26 entre os abertos:" sai do `why`, porque a posição muda a cada item fechado e o bloco passa a morar no campo. O resto do `why` fica igual. Vete aqui se discordar.
- O relatório de fim de run com `--block` diz qual bloco rodou e quantos itens dele fecharam, além do que já diz hoje. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- CS-9 e CS-10 dependem do agente seguir o texto do comando. O teste em `application` roda uma sessão inteira e é mais caro e mais instável que os de `cli`.
- A contagem do CS-12 (5, 3, 5, 4, 2, 7) vem do `why` gravado em 2026-12-09. Se algum item fechar antes da migração, a contagem do teste muda junto.
- Mudar o bloco de vários itens de uma vez e renomear ou fundir blocos ficaram fora. Hoje se faz editando o `queue.yaml` à mão.
