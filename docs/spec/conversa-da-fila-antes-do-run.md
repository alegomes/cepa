# Especificação: conversa sobre a fila antes do `cepa run`

**Status:** ready-to-build
**Aberta em:** 2027-01-02            **Fechada em:** 2027-01-02
**Fontes lidas:** BACKLOG.md (seções "A escrita da fila não antecipa as perguntas que o run vai fazer ao dono" e "O run pergunta ao dono o que é dependência entre itens e deixa decisões reais sem pergunta"), common/bin/cepa-run (leitura prévia: `READER_PROMPT`, `pre_read`, painel da largada), common/commands/queue.md (passo 2b), `cepa queue answer --help`, `cepa queue waiting --help`, docs/spec/_archive/perguntar-antes-do-run.md, docs/spec/fechamento-do-run-por-sessao.md, ~/.claude/cepa-feedback/feedback-2027-01.jsonl (`fb-20270102-2`, `fb-20270101-4`)

## Como chegamos aqui
"Eu quero um comando do Cepa que antecipe as discussões de uma fila, para reduzir a necessidade de respostas durante o `cepa run`, cuja interface e possibilidade de interação não é das melhores." (dono, 2027-01-02, feedback `fb-20270102-2`, registrado a partir do wego-faturamento-backend)

## Problema
As dúvidas que só o dono resolve aparecem hoje dentro do `cepa run`: no painel da largada, no painel do fim e no `cepa run decide`. Nessas telas a pergunta é um sim/não de uma linha, sem espaço para o dono perguntar de volta, pedir contexto ou discutir alternativas. O que já existe para antecipar pega pouco: a escrita da fila só barra item cujo título começa com palavra de decisão, e a leitura prévia (o agente só de leitura que examina cada item na largada) mostra o que achou na mesma tela do `cepa run`.

## O que a leitura mostrou (2027-01-02)

- **L1.** A leitura prévia da largada acha dois tipos de coisa por item: pré-condição (algo de fora do código que precisa existir) e preferência (escolha com padrão reversível). Ela não roda em `cepa run --all` e o resultado não é guardado de uma largada para a outra (decisão da spec arquivada `perguntar-antes-do-run`: pré-condição muda com o tempo).
- **L2.** O `cepa queue answer --from-chat` já grava na fila uma resposta que o dono deu no chat de uma sessão, conferindo as palavras dele no registro da sessão.
- **L3.** O fechamento do run já virou sessão de chat (`cepa run close` abre `claude "/common:run-close <fila>/<run>"`). É o precedente para um comando de terminal que abre uma sessão com um comando de barra.
- **L4.** Medição de 2026-11-10 (spec arquivada): 60 de 196 itens executados travaram no meio do run (60 ÷ 196 = 31%). Travamento no meio é a parte que nenhuma antecipação de hoje cobre.

## Escopo
### Entra
- Um comando de barra que conduz a conversa numa sessão de chat, e um subcomando de terminal que abre a sessão já nele (Q1).
- Leitura de cada item executável da fila à procura de tudo que o faria parar: pergunta já gravada na fila, pré-condição de fora do código, preferência, decisão de desenho e critério ambíguo (Q2).
- Conversa livre por dúvida, aberta com pergunta fechada e recomendação, encerrada com a resposta do dono gravada no item (Q3).
- Mudança da fila decorrente da conversa (dividir, criar, adiar atrás de outro, descartar), sempre depois do sim do dono e pelos comandos de fila que já existem (Q4).
- Alcance escolhido na chamada: uma fila, um bloco dela, ou todas as filas na ordem do `cepa run --all` (Q5).
- A largada do `cepa run` respeita a conversa: não repete pergunta respondida, não relê preferência nem decisão de item conversado, confere só o que muda com o tempo, e relê o item cujo texto mudou (Q6).
- Dúvida sem resposta: decisão, critério ambíguo e coisa de fora que falta seguram o item com a pergunta fechada gravada; preferência roda com a escolha do agente, anotada (Q7).
- Fecho com a lista por item, e uma linha na largada do `cepa run` com quantos itens nunca foram conversados e o comando para conversar (Q8).
- Nome: `cepa queue discuss <fila>` e `/common:queue-discuss <fila>` (Q9).
- A leitura cobre todo item aberto e, a cada chamada, só o que nunca foi conversado ou mudou (Q10).
- Dúvidas na ordem da fila, uma por vez, agrupadas quando iguais, com parada e retomada sem perda (Q11).
### Não entra
- Barrar o `cepa run` por item nunca conversado: a largada só avisa (Q8).
- Prever dispensa de prova que o revisor independente pediria: é previsão sobre código que ainda não existe (Q2).
- Reordenar a prioridade da fila por conta do agente: a ordem é do dono (Q4).
- Escrever código, teste ou migração do item durante a conversa: quem constrói é o run.

## Estado e migração
- `queue.yaml`: o item ganha a chave opcional `discussed`, com a data da conversa, a impressão digital do texto do item naquele dia (título, porquê e critérios) e a lista das dúvidas achadas, cada uma com tipo e desfecho. Fila antiga sem `discussed` continua válida: os itens dela contam como nunca conversados. Nada a migrar.
- As respostas usam os campos que já existem: `owner_answers` para a resposta, e `human_pending`, `route_kind`, `owner_question` e `owner_summary` para a pergunta deixada para depois.
- Registro do run (`<run>.jsonl`): o evento `largada` ganha a contagem de itens nunca conversados. Registros antigos não mudam.
- Nenhum arquivo de estado novo.

## Critérios de sucesso

### CS-1: `cepa queue discuss <fila>` abre a sessão de chat já no comando de barra, e sem terminal só mostra o comando
**Surface:** cli
**Red test:** com um `claude` falso no PATH que grava os argumentos recebidos, `cepa queue discuss f` num terminal chama o falso com `/common:queue-discuss f`; sem terminal, sai com código diferente de zero, não chama o falso e imprime `/common:queue-discuss f`; hoje `cepa queue discuss` sai com "invalid usage" e `cepa queue --help` não lista `discuss`.

### CS-2: a leitura cobre todo item aberto e devolve as dúvidas dos cinco tipos, na ordem da fila
**Surface:** cli
**Red test:** numa fila com o item A `pending`, o item B `pending` com `blocked_by: [A]`, o item C `done` e o item D com `human_pending` aberto, e um leitor falso (variável de ambiente, como o `CEPA_RUN_READER` da largada) que devolve `decisao` para A e `criterio-ambiguo` para B, `cepa queue discuss f --read --json` devolve, nesta ordem, a dúvida de A, a de B e a `rota-gravada` de D, e nada de C; os tipos aceitos são `rota-gravada`, `pre-condicao`, `preferencia`, `decisao` e `criterio-ambiguo`; hoje o subcomando não existe.

### CS-3: a segunda leitura só lê o item nunca conversado ou cujo texto mudou
**Surface:** cli
**Red test:** depois de uma leitura que marcou A e B como conversados, com o título de B editado no `queue.yaml` e um item E novo, a segunda chamada de `cepa queue discuss f --read --json` aciona o leitor falso para B e E e não para A (o falso grava os ids que recebeu); hoje não há marca nem leitura.

### CS-4: uma resposta do dono é gravada de uma vez em todos os itens que têm a mesma dúvida
**Surface:** cli
**Red test:** com as palavras "sim, apaga o arquivo antigo" num prompt do registro da sessão, `cepa queue discuss f --record --items A,B --question "Apago o arquivo antigo?" --from-chat "sim, apaga o arquivo antigo"` grava a mesma entrada em `owner_answers` de A e de B, marca a dúvida como respondida em `discussed` dos dois e faz um commit só da fila; hoje a gravação em vários itens exige uma chamada de `cepa queue answer` por item e o item precisa estar adiado.

### CS-5: o agente não responde pelo dono
**Surface:** cli
**Red test:** a mesma chamada do CS-4 com um texto em `--from-chat` que não está em nenhum prompt do registro da sessão sai com código diferente de zero e não altera o `queue.yaml`; hoje o subcomando não existe.

### CS-6: dúvida deixada para depois segura o item ou o deixa rodar conforme o tipo
**Surface:** cli
**Red test:** `cepa queue discuss f --later --items A --kind decisao --question "Mantenho os dois formatos?" --if-yes "..." --if-no "..."` deixa A com `human_pending` aberto e a pergunta fechada, e `cepa queue batch f` passa a adiar A; a mesma chamada com `--kind preferencia --default "ordem alfabética"` no item B não abre rota, grava a escolha em `discussed` e `cepa queue batch f` mantém B executável; `--kind pre-condicao` e `--kind criterio-ambiguo` se comportam como `decisao`; hoje o subcomando não existe.

### CS-7: na largada do `cepa run`, o item conversado e inalterado só é conferido no que muda com o tempo
**Surface:** cli
**Red test:** numa fila com o item Y conversado e inalterado e o item Z nunca conversado, e um leitor falso que devolve `preferencia` para qualquer item e grava o que recebeu, a largada entrega Y ao leitor com a tarefa "só pré-condição" e Z com a tarefa de hoje, o painel mostra a preferência de Z e não a de Y, e nenhuma pergunta com resposta em `owner_answers` aparece; hoje Y e Z recebem a mesma leitura e as duas preferências aparecem.

### CS-8: o item cujo texto mudou depois da conversa volta a ser lido por inteiro na largada
**Surface:** cli
**Red test:** com o item Y conversado e depois com o porquê editado no `queue.yaml`, a largada entrega Y ao leitor falso com a tarefa de hoje, e a contagem de nunca conversados inclui Y; hoje não há marca para comparar.

### CS-9: a largada do `cepa run` diz quantos itens nunca foram conversados e como conversar, sem barrar
**Surface:** cli
**Red test:** numa fila com 3 itens `pending`, 1 deles conversado, `cepa run f --for 1h --dry-run` imprime uma linha com "2" e `cepa queue discuss f` e sai com código 0; com `--all`, a linha sai uma vez por fila que tem item nunca conversado; com os 3 conversados, a linha não sai; hoje a largada não imprime a linha.

### CS-10: o alcance segue a chamada: um bloco, ou todas as filas na ordem do `cepa run --all`
**Surface:** cli
**Red test:** numa fila com os blocos A (itens 1 e 2) e B (item 3), `cepa queue discuss f --block A --read --json` aciona o leitor falso só para 1 e 2; num repositório com as filas f e g, `cepa queue discuss --all --read --json` devolve as dúvidas agrupadas por fila, na mesma ordem de filas que `cepa queue ready` imprime; hoje o subcomando não existe.

### CS-11: a conversa fecha com a situação de cada item
**Surface:** cli
**Red test:** depois de uma resposta gravada em A (CS-4), uma decisão deixada para depois em B (CS-6) e um item E criado na conversa, `cepa queue discuss f --verdict` imprime A em "roda sem você", B em "espera você" com a pergunta fechada, e E em "mudou na conversa"; hoje o subcomando não existe.

### CS-12: o comando de barra conduz a conversa pelas regras que o dono escolheu
**Surface:** cli
**Red test:** um teste lê `common/commands/queue-discuss.md` e exige que o texto mande: (1) uma dúvida por turno, aberta com pergunta fechada e recomendação, na ordem devolvida por `--read`; (2) gravar cada resposta no mesmo turno, com `--record` e as palavras do dono; (3) propor divisão, criação, adiamento atrás de outro ou descarte de item e só executar depois do sim do dono, pelos comandos `cepa queue add`, `move` e `answer`; (4) nunca mudar a ordem de prioridade; (5) não escrever código, teste nem migração; (6) terminar com `--verdict`; hoje o arquivo não existe.

## Perguntas em aberto
- [x] Q1. Forma do comando: comando de barra numa sessão de chat, aberto também por um subcomando de terminal, ou só uma das duas portas? — As duas portas: comando de barra que roda em qualquer sessão de chat e subcomando de terminal que abre a sessão já nele, como o `cepa run close` (dono, 2027-01-02).
- [x] Q2. O que conta como "discussão" a antecipar? — Tudo que trava o item: as perguntas já gravadas na fila, o que a leitura prévia já procura (pré-condição e preferência) e também decisão de desenho e critério ambíguo em que o run pararia no meio. Previsão de dispensa de prova fica de fora (dono, 2027-01-02).
- [x] Q3. Estilo da conversa? — Livre e fecha em resposta: cada dúvida abre com pergunta fechada e recomendação, o dono pode perguntar de volta, pedir investigação no código e discutir alternativas; só a resposta final vai para a fila (dono, 2027-01-02).
- [x] Q4. A conversa pode mudar a fila? — Sim, com o sim do dono: dividir, criar, adiar atrás de outro ou descartar item, pelos comandos de fila que já existem; a ordem de prioridade não muda por conta do agente (dono, 2027-01-02).
- [x] Q5. Alcance: uma fila por vez, um bloco da fila, ou todas as filas do repositório? — Os três: por padrão uma fila pelo nome; com uma opção, só um bloco dela; com outra, todas as filas do repositório na ordem em que o `cepa run --all` as roda (dono, 2027-01-02).
- [x] Q6. Depois da conversa, o que a largada do `cepa run` deixa de perguntar? — A largada não repete pergunta já respondida na conversa e não relê preferência nem decisão de item conversado; continua conferindo só o que muda com o tempo (credencial, ambiente no ar). Item cujo texto mudou depois da conversa é lido de novo (dono, 2027-01-02).
- [x] Q7. Dúvida que o dono deixa para depois? — Depende do tipo: decisão de desenho, critério ambíguo e coisa de fora que falta deixam o item esperando o dono, com a pergunta fechada gravada, e o run o pula; preferência roda com a escolha do agente, anotada (dono, 2027-01-02).
- [x] Q8. Fecho e aviso? — A conversa fecha com uma lista por item (roda sem o dono, espera o dono com a pergunta, ou mudou na conversa). A largada do `cepa run` mostra uma linha com quantos itens nunca foram conversados e o comando para conversar, sem barrar o run (dono, 2027-01-02).
- [x] Q9. Nome do comando, no terminal e na barra? — `cepa queue discuss <fila>` no terminal e `/common:queue-discuss <fila>` na sessão (dono, 2027-01-02).
- [x] Q10. Quais itens a conversa lê? — Todos os abertos, inclusive o que espera outro item ficar pronto; cada chamada lê só o que nunca foi conversado ou mudou desde a última conversa (dono, 2027-01-02).
- [x] Q11. Em que ordem as dúvidas aparecem? — Na ordem em que os itens rodam, uma dúvida por vez; a mesma dúvida em vários itens vira uma pergunta só, com a resposta gravada em todos; o dono pode parar e retomar depois sem perder o que respondeu (dono, 2027-01-02).

## Decided without asking
- A leitura usa o mesmo mecanismo da leitura prévia da largada (agentes só de leitura em paralelo, um por item, trocáveis por um leitor falso por variável de ambiente), com um texto de instrução próprio que inclui decisão de desenho e critério ambíguo — reaproveita o que já é testado. Vete aqui se discordar.
- O teto da leitura por item passa de 5 para 10 minutos na conversa — não há run esperando, e a leitura procura mais coisa. Vete aqui se discordar.
- A marca de "conversado" mora no próprio item, na chave `discussed`, e a mudança de texto é detectada por impressão digital do título, do porquê e dos critérios — sem arquivo de estado novo. Vete aqui se discordar.
- Dúvida cuja resposta depende do resultado de outro item da fila não vira pergunta: vira dependência gravada (`blocked_by`) — é a regra já adotada em 2026-12-21 (BACKLOG.md, "O run pergunta ao dono o que é dependência entre itens"). Vete aqui se discordar.
- Dúvida que o leitor resolve lendo o repositório não vira pergunta: entra no fecho numa linha "resolvido lendo" — pergunta cuja resposta está no repositório gasta a paciência do dono. Vete aqui se discordar.
- Sem terminal, `cepa queue discuss` recusa e mostra o comando de barra: a conversa precisa do dono presente. Vete aqui se discordar.
- A sessão aberta pelo comando não cria worktree e só escreve a fila, com um commit da fila por resposta, como o `cepa queue answer` já faz. Vete aqui se discordar.
- A resposta fica só na fila; a spec ou o Epic de origem do item não é reescrito pela conversa. Vete aqui se discordar.
- Para item nunca conversado, a leitura da largada do `cepa run` fica como é hoje; num `cepa run --all` ela segue desligada e só a linha de aviso aparece. Vete aqui se discordar.
- Não há relatório de medição nesta especificação: a largada grava a contagem de nunca conversados no registro do run, e o relatório vem depois de 10 runs, como na spec `perguntar-antes-do-run`. Vete aqui se discordar.
- A especificação mora no repositório do Cepa, em `docs/spec/`, e não no repositório de onde o pedido veio — o comando é do harness. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- A leitura prevê decisão e critério ambíguo sobre código que ainda não foi escrito: parte dos travamentos no meio do run vai continuar aparecendo só no run. O alvo é reduzir, não zerar.
- Travamento que nasce da prova (revisor independente pedindo dispensa) fica de fora por decisão do dono (Q2).
- Custo da leitura em fila grande: uma fila com 92 itens abertos aciona 92 leitores na primeira conversa (8 por vez). As conversas seguintes só leem o que mudou.
- A gravação pelas palavras do dono depende do registro da sessão (`.claude/session-log.md`); o defeito do feedback `fb-20270101-3` (registro removido junto com a worktree) não atinge esta sessão, que não usa worktree, mas a dependência existe.
- Ficou de fora: canal fora do terminal, conversa dentro do próprio `cepa run`, e mudança no `cepa run decide`.
