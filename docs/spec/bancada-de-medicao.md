# Especificação: bancada de medição (três braços, 30 itens já entregues)

**Status:** ready-to-build
**Aberta em:** 2026-12-24            **Fechada em:** 2026-12-24
**Fontes lidas:** docs/strategy-is-cepa-worth-it.md (seções 7, 8 e 11), build-hex/agents/proof-reviewer.md, build-hex/.claude-plugin/plugin.json, common/.claude-plugin/plugin.json, build-hex/hooks/path-lock.py, common/commands/run-close.md, board-flow/commands/prove.md, common/bin/cepa-prove, common/bin/cepa-run (evento `item_end`), tests/eval/README.md, tests/eval/run-eval.py, .claude/queues/cepa/queue.yaml (itens `bancada-de-medicao` e `hook-guarda-arquivo-recusado`), .claude/topology, docs/proof/ (472 arquivos), ~/.claude/cepa-telemetry/events-2026-11.jsonl e events-2026-12.jsonl

## Como chegamos aqui
Em 2026-12-24 o dono pediu: "Especificar a bancada de medição da seção 8.4 de `docs/strategy-is-cepa-worth-it.md`: reconstruir 30 itens já entregues em worktree descartável, em três configurações (o `build-hex` como foi entregue, o `build-solo`, e o Claude Code sem plugin do Cepa), com o gate de prova julgando as três. O primeiro critério a fechar é se o `proof-reviewer` roda fora da topologia `build-hex`." A seção 8.4 saiu da revisão "o Cepa compensa?" do mesmo dia, depois do painel de advisors.

## Problema
Ninguém mediu se a hierarquia do `build-hex` (líderes, workers e quatro revisores em volta do gate de prova) entrega mais itens provados de primeira do que o `build-solo` (um agente implementa, um revisa) ou do que o Claude Code sem plugin do Cepa. A hierarquia custa 41% dos tokens (14% de coordenação + 27% de revisores inferenciais, seção 2.4 do documento de estratégia) e a decisão de mantê-la ou desligá-la está sendo tomada sem número. A suíte que existe em `tests/eval/` mede três consertos do próprio repo Cepa com um teste de aceitação fixo: não reconstrói item de cliente, não compara configurações e não usa o gate de prova como juiz.

## O que a leitura já respondeu: o `proof-reviewer` fora da topologia `build-hex`

Fato verificado em 2026-12-24, neste repo:

- `.claude/topology` deste repo diz `build-solo`, e `docs/proof/` tem 472 arquivos de prova escritos pelo `proof-reviewer` sobre código Python e shell. O agente já roda, portanto, com a topologia declarada diferente de `build-hex` e fora da pilha Quarkus.
- O que ele exige não é a topologia, é o **plugin** `build-hex` ligado na sessão em que ele roda: o agente (`build-hex/agents/proof-reviewer.md`) e o hook que recalcula o veredito (`proof-verdict-guard.py`, registrado em `build-hex/.claude-plugin/plugin.json`) vêm desse plugin. O hook que obriga o `cepa-isolate` (`proof-isolate-guard.py`) vem do plugin `common`. Neste repo os dois plugins de construção estão ligados ao mesmo tempo (`build-solo@cepa` e `build-hex@cepa` em `~/.claude/settings.json`).
- `/board-flow:prove` recusa quando a topologia padrão não é `build-hex`, mas ele não é o único caminho: `/common:run-close` delega direto ao agente `build-hex:proof-reviewer`.

O que NÃO foi verificado: o juiz rodando num backend do cliente sobre um diff que não foi construído pelo `build-hex` (braços B e C), numa sessão separada da construção. É o CS-1.

## Termos

- **Braço:** uma das configurações comparadas. A é o `build-hex` como entregou o item, B é o `build-solo`, C é o Claude Code sem plugin do Cepa.
- **Configuração:** um arquivo com nome livre que diz como uma sessão de construção é lançada (quais plugins, quais fontes de configuração, qual comando ou prompt, qual modelo). B e C são duas configurações. A bancada aceita qualquer outra depois.
- **Construção:** uma sessão do Claude Code, sem terminal, que parte do commit base de um item e tenta entregá-lo sob uma configuração.
- **Julgamento:** uma sessão separada, depois da construção, em que o `proof-reviewer` e o `completion-auditor` (o agente que confere cada critério de aceite contra um teste) avaliam o diff resultante.
- **Primeira passada:** o veredito do primeiro julgamento de uma construção, antes de qualquer devolução.
- **Devolução:** o juiz reprova, o motivo volta para a mesma sessão de construção, ela corrige e é julgada de novo.

## Escopo
### Entra
- Um comando único, `tests/eval/bench`, com cinco subcomandos: `list` (escreve a lista de itens), `rebuild` (constrói um item sob uma configuração), `judge` (julga uma construção), `table` (imprime a tabela e a decisão), `clean` (apaga os ramos reconstruídos).
- A lista de itens, escrita e congelada antes da primeira construção, com as regras de elegibilidade da seção 8.4 e a coluna "veio de spec com teste vermelho declarado".
- A reconstrução dos braços B e C em worktree descartável do repo do cliente, a partir do commit base do item, com o mesmo texto de item, a mesma spec e o teste vermelho de abertura quando existe.
- O braço A lido do histórico: o diff como estava no commit em que o juiz o viu pela primeira vez, mais o custo da sessão original.
- O julgamento dos três braços pela mesma versão do juiz, em sessão separada, sem nada que nomeie o braço.
- A etapa de ruído: braço B construído duas vezes em 5 itens, com parada obrigatória antes dos 30.
- As medidas por item e por braço da seção 8.4, a regra de decisão escrita antes de rodar (teste do sinal a 5% unilateral e corte de 70% de custo) e o pacote de 12 diffs para a leitura cega do dono.
- Testes da bancada que não gastam modelo: a configuração aceita um comando de construção qualquer, então os testes usam um construtor falso (um script que aplica um patch) sobre um repo git de brinquedo.

### Não entra
- Rodar o experimento. Esta especificação entrega a bancada; a corrida dos 30 itens é uma decisão de execução depois dela.
- Mudar o `proof-reviewer`, o `completion-auditor` ou qualquer hook. O juiz é usado como está (P1).
- Fazer o `proof-verdict-guard` guardar o arquivo que recusa. É o item `hook-guarda-arquivo-recusado`, que já está na fila `cepa` e bloqueia a primeira corrida, não a construção da bancada (P3).
- Itens só de UI, o `ui-proof-reviewer` e a topologia `build-team`. A seção 8.4 os exclui.
- A contagem de defeitos em 30 dias e o campo "rastreia ao item" no fluxo de bugs. A seção 8.4 tirou a primeira do experimento e a segunda é mudança no fluxo de bugs, outro item.
- A seção 8.5 (qual agente de verificação achou cada lacuna) e a 8.6 (segundo fornecedor lendo os diffs).
- Fila, Jira e remoto: a bancada não reserva item, não move card, não faz push e não leva nada para `main`.
- Esperar a cota de uso voltar. Quando a cota acaba a bancada para; rodar de novo continua de onde parou.
- Substituir ou alterar `tests/eval/run-eval.py` e as três tarefas douradas. Ficam como estão, ao lado.

## Estado e migração
- Repo Cepa: arquivos novos em `tests/eval/` (o comando `bench`, as configurações `build-solo` e `no-cepa`, os testes). Nada existente muda.
- Repos do cliente (`wego-faturamento-backend`, `wego-digitacao-backend`, `wego-acessos-backend`, `wego-assinatura-backend`): só leitura do histórico, mais ramos locais `bench/<id opaco>` e worktrees descartáveis em `/tmp/cepa-bench/`. Nenhum arquivo versionado deles muda, nada vai ao remoto. `clean` apaga os ramos.
- Dados da bancada: `~/.claude/cepa-bench/<nome da corrida>/`, fora de qualquer repo (P4). Contém a lista congelada, um registro por construção e por julgamento, os arquivos de prova copiados e a chave que liga cada id opaco ao braço.
- Dados que já existem: nada a migrar. Os registros de `cepa run` e os arquivos de prova dos clientes são lidos, nunca escritos.

## Critérios de sucesso

### CS-1: o juiz roda em sessão separada sobre um diff que o `build-hex` não construiu
`bench judge` lança uma sessão com os plugins `build-hex` e `common` ligados só nela, numa worktree cujo `.claude/topology` diz `build-solo` e noutra em que o arquivo não existe. Nas duas, a sessão termina com um arquivo de prova cujo `verdict` é `proven`, `unproven` ou `needs-human`, e o registro do julgamento mostra que os hooks `proof-verdict-guard` e `proof-isolate-guard` estavam carregados.
**Surface:** cli
**Red test:** `tests/test_bench_judge_real_claude.py` (opcional, gasta modelo, no molde de `tests/test_run_close_session_real_claude.py`): num repo de brinquedo com um diff de uma função e seu teste, `tests/eval/bench judge` sai com código 0 nos dois casos de topologia e o registro traz veredito do conjunto fechado e os dois hooks na lista de hooks carregados. Falha hoje porque `tests/eval/bench` não existe.

### CS-2: a lista de itens é escrita e congelada antes da primeira construção
`bench list --repo <caminho>... --n 30` percorre os registros de `cepa run` dos repos dados, do mais recente para trás, e escreve a lista com: id do item, repo, commit base, commit da primeira passada, sessão original, texto do item, caminho da spec, teste vermelho de abertura (ou vazio) e a coluna "veio de spec com teste vermelho declarado". Só entra item que tem critérios de aceite, não é só de UI, tem a sessão no registro com a transcrição ainda em disco e tem a primeira versão do arquivo de prova recuperável no git. Cada item recusado sai listado com o motivo. `rebuild` e `judge` recusam rodar sem a lista, ou com a lista alterada depois de congelada.
**Surface:** cli
**Red test:** `tests/test_bench_list.py`: sobre um repo de brinquedo com quatro itens em registro falso de `cepa run` (um elegível, um sem critérios, um sem sessão, um só de UI), `bench list` escreve um item e três recusas com motivo; depois de editar uma linha da lista, `bench rebuild` sai com código diferente de zero e a mensagem nomeia a lista alterada. Falha hoje porque o comando não existe.

### CS-3: `rebuild` constrói um item sob uma configuração nomeada, e só com o que a configuração declara
`bench rebuild <item> --config <nome>` cria uma worktree descartável no commit base do item, entrega o texto do item, a spec e o teste vermelho de abertura, lança a sessão como a configuração diz e grava um registro com: sessão, plugins carregados, hooks carregados, versão do Claude Code, modelo, tokens ponderados por custo, tempo de relógio e commits produzidos. Se os plugins carregados forem diferentes dos declarados na configuração, a construção é inválida. Para a configuração `no-cepa` a lista de plugins carregados é vazia e nenhuma instrução de `~/.claude/CLAUDE.md` entra (P2). A árvore principal do repo do cliente, a fila e o remoto ficam intocados.
**Surface:** cli
**Red test:** `tests/test_bench_rebuild.py`: com uma configuração de teste cujo comando é um script que aplica um patch e imprime um evento de início declarando um plugin a mais do que a configuração permite, `bench rebuild` marca a construção como inválida; com o evento correto, grava o registro completo, o ramo `bench/<id opaco>` existe com o patch, e `git status` da árvore principal do repo de brinquedo continua limpo. Falha hoje porque o comando não existe.

### CS-4: o braço A vem do histórico, no commit em que o juiz o viu pela primeira vez
Para cada item da lista, `bench rebuild <item> --config historical` não lança sessão: monta o ramo com o diff entre o commit base e o `head_commit` da primeira versão do arquivo de prova do item no git, e preenche o registro com os tokens, o tempo, a versão do plugin, a versão do Claude Code e o modelo lidos da sessão original.
**Surface:** cli
**Red test:** `tests/test_bench_historical.py`: num repo de brinquedo em que o arquivo de prova de um item tem duas versões no git (a primeira `unproven` com `head_commit` X, a segunda `proven` com `head_commit` Y), o ramo montado contém o diff até X e não até Y, e o registro traz os tokens da transcrição falsa. Falha hoje porque o comando não existe.

### CS-5: o julgamento não sabe qual braço está julgando
O que o juiz recebe é um ramo `bench/<id opaco>` com um único commit sobre o commit base, mensagem fixa, sem `.claude/`, sem `docs/proof/` e sem `.claude/acceptance/` vindos da construção. Nem o nome do ramo, nem a mensagem, nem o prompt, nem o caminho da worktree contêm o nome da configuração ou do braço. A ligação entre id opaco e braço fica só no arquivo-chave em `~/.claude/cepa-bench/`. O registro do julgamento traz a versão do plugin do juiz, e `table` recusa montar a tabela se os julgamentos de uma mesma corrida usaram versões diferentes.
**Surface:** cli
**Red test:** `tests/test_bench_judge_blind.py`: com um juiz falso que grava em arquivo tudo o que recebeu (prompt, diretório, nome do ramo, `git log`), nenhuma das strings `build-hex`, `build-solo`, `no-cepa`, `historical` aparece no que foi gravado para três construções de braços diferentes; e `bench table` sai com erro quando dois registros de julgamento trazem versões diferentes do plugin. Falha hoje porque o comando não existe.

### CS-6: a devolução volta para a mesma sessão, até três vezes, e as duas contagens ficam gravadas
Quando a primeira passada não é `proven`, `bench judge --bounce` retoma a sessão de construção com o texto do motivo que o juiz escreveu e julga de novo, no máximo três vezes. O registro guarda o veredito da primeira passada, o número de devoluções e o veredito final, sem que um sobrescreva o outro. No braço A as devoluções e o veredito final vêm do histórico do arquivo de prova, sem sessão nova.
**Surface:** cli
**Red test:** `tests/test_bench_bounce.py`: com um juiz falso que responde `unproven`, `unproven`, `proven`, o registro final mostra primeira passada `unproven`, duas devoluções e final `proven`, e o construtor falso foi chamado duas vezes com o texto do motivo; com um juiz que sempre responde `unproven`, a bancada para na terceira devolução. Falha hoje porque o comando não existe.

### CS-7: construção inválida é refeita uma vez, e o item cai de todos os braços na segunda
Uma construção é inválida quando termina sem arquivo de prova, sem registro de tokens, com plugins diferentes dos declarados, ou com `needs-human` cujo motivo é do ambiente (cota de uso, Docker parado, sessão morta). A bancada a refaz uma vez. Na segunda invalidez o item sai da comparação em todos os braços e aparece na tabela como descartado, com o motivo. Um `needs-human` que é julgamento conta como não provado.
**Surface:** cli
**Red test:** `tests/test_bench_validity.py`: com um construtor falso que falha duas vezes para um item no braço B, `bench table` lista o item como descartado nos três braços e não o conta; com um que falha uma vez e passa na segunda, o item conta e o registro mostra uma refação. Falha hoje porque o comando não existe.

### CS-8: a etapa de ruído vem antes dos 30 e barra o resto se o braço discordar de si mesmo
`bench rebuild --all` só constrói os 30 depois que a etapa de ruído existe no registro: o braço B construído duas vezes nos 5 primeiros itens. `bench table --noise` imprime, por item, os dois vereditos de primeira passada. Se eles diferem em mais de 1 dos 5, `rebuild --all` recusa continuar e a mensagem diz que o tamanho do experimento precisa ser revisto. Não há opção de linha de comando que pule a recusa.
**Surface:** cli
**Red test:** `tests/test_bench_noise.py`: com registros falsos em que 2 dos 5 itens têm vereditos diferentes entre as duas construções de B, `bench rebuild --all` sai com código diferente de zero sem lançar construção; com 1 de 5, lança. Sem a etapa de ruído no registro, recusa. Falha hoje porque o comando não existe.

### CS-9: `table` imprime as medidas, a conta e a decisão que a regra manda
`bench table` imprime, por item e por braço: veredito de primeira passada, devoluções, veredito final, tokens ponderados, tempo, testes editados ou apagados depois de escritos, tamanho do diff, linhas de teste por linha de código, versões e modelo, e quantas recusas o `proof-verdict-guard` fez no julgamento. Depois imprime, para A contra B e para A contra C: quantos itens só um dos dois provou de primeira, o resultado do teste do sinal unilateral a 5% com a conta escrita, o custo do outro braço como percentual de A com a conta escrita, e a linha da tabela de decisão da seção 8.4 que se aplica. Por último, a linha sobre C contra B.
**Surface:** cli
**Red test:** `tests/test_bench_table.py`: três conjuntos de registros falsos. Com A ganhando 7 a 1, a saída diz que a hierarquia fica. Com 3 a 2 e o braço B custando 59% de A, diz que a hierarquia é aposentada para o `build-hex`. Com 3 a 2 e B custando 85%, diz que fica com o registro "sem diferença grande de qualidade, sem economia grande". Cada saída traz a conta do teste do sinal e do percentual. Falha hoje porque o comando não existe.

### CS-10: o pacote da leitura cega sai com 12 diffs sem identificação
`bench table --blind-read <pasta>` escreve 12 arquivos de diff, 4 por braço, sorteados com semente gravada, numerados de 1 a 12 em ordem embaralhada, e um formulário com a pergunta "eu faria o merge disto como está?" por diff. O arquivo que liga número a braço fica fora da pasta. `bench table --blind-answers <arquivo>` soma as respostas por braço e as imprime ao lado da tabela, fora da regra de decisão.
**Surface:** cli
**Red test:** `tests/test_bench_blind_read.py`: a pasta gerada tem 12 diffs e nenhum deles nem o formulário contêm nome de braço ou de configuração; a chave está fora da pasta e mostra 4 por braço; a mesma semente gera a mesma ordem. Falha hoje porque o comando não existe.

### CS-11: `clean` só apaga os ramos depois que o resultado está escrito
`bench clean` remove as worktrees e os ramos `bench/*` dos repos do cliente da corrida. Recusa enquanto `table` não tiver gravado o resultado da corrida, e nunca toca em ramo que não comece por `bench/`.
**Surface:** cli
**Red test:** `tests/test_bench_clean.py`: num repo de brinquedo com os ramos `bench/a1`, `bench/b2` e `feature/x`, `bench clean` antes do resultado sai com erro e os três ramos continuam; depois do resultado, só `feature/x` e o ramo principal sobram. Falha hoje porque o comando não existe.

### CS-12: dado do cliente não entra no repo Cepa
Tudo o que a bancada grava vai para `~/.claude/cepa-bench/` ou para `/tmp/cepa-bench/`. `bench table --aggregate` imprime a versão que pode ir para `docs/`: contagens por braço, a conta e a decisão, sem texto de item, sem id de item, sem nome de repo e sem commit.
**Surface:** cli
**Red test:** `tests/test_bench_data_stays_out.py`: depois de `list`, `rebuild`, `judge` e `table` sobre o repo de brinquedo, `git status` do repo Cepa não mostra arquivo novo fora de `tests/`; e a saída de `--aggregate` não contém o nome do repo de brinquedo, nenhum id de item da lista e nenhum dos commits. Falha hoje porque o comando não existe.

## Perguntas em aberto
- [x] P1. Onde o juiz roda: numa sessão separada da construção, com os plugins `build-hex` e `common` ligados só nela (recomendado), ou o `proof-reviewer` muda para o plugin `common` para existir sem o `build-hex`? — Dono, 2026-12-24: "Opção 1, mas não entendi nem a pergunta e nem as alternativas." Fica a sessão separada. A pergunta foi reexplicada em linguagem leiga (duas sessões: uma constrói, outra julga depois) e o dono confirmou no mesmo dia: "1. sim".
- [x] P2. O que é o braço C, "sem Cepa": só o que está commitado no repo do cliente no commit base, sem plugin, sem `~/.claude/CLAUDE.md` e sem hooks do usuário (recomendado), ou sem plugin mas com o `CLAUDE.md` global do dono? — Dono, 2026-12-24: só o repo do cliente.
- [x] P3. A bancada só faz a primeira corrida depois que o `proof-verdict-guard` passar a guardar o arquivo que recusa (recomendado, como item separado que bloqueia a corrida, não a construção da bancada), ou corre sem isso? — Dono, 2026-12-24: espera.
- [x] P4. Onde ficam a lista dos 30 itens e os resultados brutos, que têm texto de item e commits do cliente: fora do repo Cepa, em `~/.claude/cepa-bench/`, com só a tabela agregada indo para `docs/` do Cepa (recomendado), ou dentro de `tests/eval/` do Cepa? — Dono, 2026-12-24: fora do repo Cepa.

## Decided without asking
- O braço A é julgado no commit em que o juiz o viu pela primeira vez (`head_commit` da primeira versão do arquivo de prova), e não no diff final entregue — o diff final já passou pelas devoluções, e compará-lo com a primeira passada de B e C daria vantagem indevida a A. A seção 8.4 dizia "o item como foi entregue". Vete aqui se discordar.
- Item sem a primeira versão do arquivo de prova recuperável no git, ou sem a transcrição da sessão original em disco, não é elegível — sem eles não há primeira passada nem custo do braço A. Pode reduzir a lista abaixo de 30; `list` diz quantos sobraram. Vete aqui se discordar.
- Os itens vêm dos quatro backends do cliente que aparecem na telemetria de novembro e dezembro (`wego-faturamento-backend`, `wego-digitacao-backend`, `wego-acessos-backend`, `wego-assinatura-backend`), misturados, do mais recente para trás — a seção 8.4 diz "backends do cliente" sem escolher. Vete aqui se discordar.
- No máximo três devoluções por construção — é o bastante para separar "provou depois de corrigir" de "não prova", e limita o gasto. Vete aqui se discordar.
- Um comando só, `tests/eval/bench`, com subcomandos, em vez dos três scripts que a seção 8.4 lista — o dono pediu um ponto de entrada único em 2026-11-02 e os três compartilham a lista e os registros. Vete aqui se discordar.
- A configuração aceita um comando de construção qualquer, e os testes da bancada usam um construtor e um juiz falsos sobre um repo git de brinquedo — sem isso cada teste gastaria modelo e Docker. Só o CS-1 tem teste que gasta modelo, e ele é opcional. Vete aqui se discordar.
- A verificação de que o braço C está limpo é feita pela lista de plugins e hooks que a própria sessão declara ao iniciar, gravada no registro, e não pela linha de comando usada para lançá-la — a linha de comando diz o que foi pedido, a lista diz o que carregou. Vete aqui se discordar.
- O juiz recebe um único commit com mensagem fixa, sem `.claude/`, `docs/proof/` e `.claude/acceptance/` da construção — mensagens de commit e arquivos de processo denunciam o braço. Vete aqui se discordar.
- B e C usam o mesmo modelo, fixado na configuração e gravado por construção; o braço A fica com o modelo que usou na época, gravado ao lado — a seção 8.4 já manda registrar a versão por item porque A é histórico. Vete aqui se discordar.
- Uma construção por vez, sem paralelismo — os testes dos backends sobem banco em Docker e duas construções simultâneas disputam porta e memória, o que criaria falha de ambiente. Vete aqui se discordar.
- A bancada para quando a cota de uso acaba e continua na próxima invocação, pulando o que já tem registro válido; não espera a cota voltar sozinha — esperar é o que o `cepa run` faz com 281 linhas, e a seção 8.4 diz que features do runner param. Vete aqui se discordar.
- A etapa de ruído não tem opção para pular a recusa — a regra foi escrita antes de rodar justamente para não ser renegociada depois de ver o número. Mudar exige mudar esta especificação. Vete aqui se discordar.
- "Testes editados ou apagados depois de escritos" é contado na transcrição da sessão: toda escrita ou remoção de arquivo de teste depois da primeira escrita daquele arquivo, na mesma construção — é a única fonte que existe igual nos três braços. Vete aqui se discordar.
- `run-eval.py` e as tarefas douradas ficam intocados, e a bancada não reaproveita código deles por importação — o executor antigo mede outra coisa (teste de aceitação fixo, repo Cepa) e acoplar os dois faria a mudança de um quebrar o outro. Vete aqui se discordar.
- A especificação entrega a bancada e não a corrida dos 30 — a corrida gasta cota do dono durante trabalho de cliente e depende do item `hook-guarda-arquivo-recusado`. Vete aqui se discordar.
- O julgamento roda num clone descartável em `/tmp/cepa-bench/`, e não numa worktree ligada ao repo do cliente, porque um hook do Cepa grava o handoff na árvore principal a partir de qualquer worktree dela. Vete aqui se discordar.
- A construção também roda num repo próprio em `/tmp/cepa-bench/`, só com o histórico do commit base, e não numa worktree ligada ao repo do cliente, pelo mesmo motivo do hook e para o construtor não achar a solução entregue. Vete aqui se discordar.
- A lista de exclusão padrão do julgamento é `.claude`, `docs/proof`, `docs/acceptance`, `docs/autonomous`, `docs/housekeeping`, `docs/investigations`, `docs/pair-review`, `docs/security-reviews`, `docs/tasks`, `docs/validation` e `docs/waivers`, e uma corrida troca a lista no arquivo `excluded-paths.txt` da pasta dela (`.claude` e `docs/proof` valem sempre). São as pastas em que os fluxos `build-hex`, `build-solo` e `common` escrevem sobre si mesmos. Os caminhos excluídos ficam como no commit base. Vete aqui se discordar.
- O prompt do juiz chama os subagentes de `proof-reviewer` e `completion-auditor`, sem o prefixo do plugin, porque o nome `build-hex` no prompt é o nome de um braço. A conferência de que a delegação foi para `build-hex:proof-reviewer` continua igual. Vete aqui se discordar.
- O commit que o juiz recebe tem autor e committer fixos (`bench <bench@localhost>`) e a data do commit base, para a mesma construção dar sempre o mesmo commit e a data de quem construiu não denunciar o braço A. Vete aqui se discordar.
- Os tokens e o custo de uma devolução são os acumulados da sessão inteira, construção incluída (é o que o Claude Code informa numa sessão retomada). O CS-9 precisa usar o número da última devolução válida, sem somar as passadas. Vete aqui se discordar.
- O primeiro julgamento de `judge --bounce` reaproveita o primeiro julgamento válido que já existe para o mesmo commit, para não pagar duas vezes a primeira passada. Vete aqui se discordar.
- Uma devolução que não gerou commit é julgada de novo mesmo assim, e um `final_verdict` de cadeia já encerrada não é recalculado se o histórico mudar depois. Vete aqui se discordar.
- No braço A as devoluções não param em três: a bancada escreve o que o histórico do arquivo de prova diz, e o campo `repo_first_verdict` guarda o primeiro veredito da época ao lado do veredito de primeira passada do juiz de hoje. Vete aqui se discordar.
- Cada construção tem uma única refação, dividida entre a construção e o julgamento da primeira passada, e só se refaz o que falhou: construção inválida é construída de novo, julgamento inválido de uma construção válida é julgado de novo sem pagar outra construção. Duas invalidades descartam o item. Vete aqui se discordar.
- Quando a causa é do ambiente (cota de uso ou Docker parado), a refação fica para a próxima chamada do mesmo comando, porque refazer na hora bateria na mesma parede e descartaria o item à toa. Vete aqui se discordar.
- O juiz declara no campo `stopped_by` do arquivo de prova o que impediu a prova (`docker`, `usage-limit`, `dead-session` ou `none`), e a bancada não adivinha a causa pelo texto, que pode falar do produto. Com `none` o `needs-human` vale como não provado, inclusive com PIT ou JaCoCo ausentes no projeto, build quebrado ou commit base ausente, porque refazer não conserta ou a culpa pode ser do construtor. Um `needs-human` sem `stopped_by` legível torna o julgamento inválido. Vete aqui se discordar.
- Depois do descarte não há tentativa extra: `rebuild` e `judge` do item são recusados em todos os braços, para não gastar mais com um item que saiu da comparação. Vete aqui se discordar.
- A regra de invalidez vale só até o veredito da primeira passada. Devolução ou julgamento inválido depois dela para a cadeia, como antes, e não descarta o item. Vete aqui se discordar.
- Na etapa de ruído, `needs-human` e `unproven` contam como o mesmo veredito (não provado, como na tabela): só há diferença quando uma construção é `proven` e a outra não. Vete aqui se discordar.
- Um item da etapa de ruído descartado antes de ter os dois vereditos é trocado pelo próximo da lista. Um item que já tem os dois vereditos continua na etapa mesmo se for descartado depois, para um descarte no meio do `rebuild --all` não mudar os cinco e travar a corrida. Vete aqui se discordar.
- O `rebuild --all` constrói ele mesmo os três braços, item por item, com o `historical` primeiro (não abre sessão, então um item que o histórico não mede sai antes de qualquer gasto), e pula o que já tem construção válida, julgada ou não. Vete aqui se discordar.
- O `rebuild --all` para quando uma construção com sessão continua inválida depois da refação, ou fica esperando a refação, porque um ambiente quebrado descartaria todos os itens da lista. O mesmo comando continua dali. Vete aqui se discordar.
- O `rebuild --all` recusa, antes de lançar ou gravar, quando falta construir algum `historical` e nenhuma transcrição original da lista está no disco: é sinal de `CLAUDE_CONFIG_DIR` errado, e seguir descartaria a lista inteira. Vete aqui se discordar.
- A regra de decisão roda uma vez, sobre a corrida completa: com item da lista não terminado em algum dos três braços, ou sem nenhum item contado, o `table` imprime as medidas e "no decision" com o que falta, sem teste do sinal nem percentual parcial. Um braço fora dos três é medido e não entra na regra, e uma cadeia de devoluções aberta não segura a decisão. Vete aqui se discordar.
- O custo da regra é o da primeira passada nos três braços, sem o juiz. O custo com devoluções é impresso ao lado: em B e C é o da última devolução válida da cadeia, que já é acumulado. Vete aqui se discordar.
- No braço A o `rebuild` separa o custo na transcrição da sessão e dos subagentes: saem o `proof-reviewer`, o `completion-auditor` e o que eles abriram, e, quando o `proof-reviewer` teve mais de uma rodada (outro agente, ou o mesmo retomado pelo coordenador depois de entregar o relatório), o que foi gasto entre o fim da primeira rodada e o começo da última. Se a soma da transcrição se afasta mais de 2% do `cost-state`, ou um arquivo não abre, a construção é inválida. Vete aqui se discordar.
- "Testes reescritos ou apagados" é contado no `rebuild`, na transcrição, e não vê escrita feita pelo shell (`sed`, heredoc, `mv`). Sem transcrição o número fica desconhecido e a construção de B ou C continua válida. Vete aqui se discordar.
- Arquivo de teste é decidido pelo caminho (pasta `test`, `tests` ou `__tests__`, ou nomes como `*Test.java` e `test_*.py`). O tamanho do diff tira os mesmos caminhos que o juiz não vê, e a razão de linhas de teste por linha de código ignora documentação (`.md`, `.txt`, `.adoc`). Vete aqui se discordar.
- As recusas do `proof-verdict-guard` contadas são os eventos `proof_verdict` com `blocked` e também os `proof_block`, que é como ele registra a recusa de um `proven` que os níveis proíbem. Vete aqui se discordar.
- A leitura cega sorteia 4 itens e mostra cada um nos três braços, em vez de sortear 4 diffs por braço de itens diferentes, para um item difícil não pesar num braço só. Vete aqui se discordar.
- O diff da leitura cega é o da primeira passada (commit base até o commit da construção, sem os caminhos que o juiz não vê), e não o de depois das devoluções, porque é o mesmo objeto que a regra de decisão compara. Vete aqui se discordar.
- O item sai do sorteio quando algum dos três diffs, ou o texto do item, contém o nome de um braço, `build-hex` ou outra configuração da chave da corrida, mesmo que a palavra apareça por acaso; o diff nunca é alterado para esconder o nome, porque o dono tem que julgar o que foi entregue. Vete aqui se discordar.
- Há um sorteio só por corrida: com a chave escrita, `--blind-read` recusa até alguém apagar `blind-read.json`, porque um segundo sorteio deixaria o primeiro formulário sem chave. Vete aqui se discordar.
- O formulário é em inglês, que é a língua do harness, e traz o texto do item de cada diff, porque sem o pedido não dá para dizer se faria o merge. Vete aqui se discordar.
- O `table` grava o resultado em `result.json` (o texto impresso, sem as respostas da leitura cega, e um resumo sha256 dos registros da corrida) só quando a regra de decisão rodou, e não regrava enquanto os registros forem os mesmos, porque depois do `clean` o tamanho dos diffs pode não ser mais legível. Vete aqui se discordar.
- O `clean` recusa também quando algo foi construído ou julgado depois do resultado gravado, e pede para rodar o `table` de novo, porque o resultado já não é o dos ramos que seriam apagados. Vete aqui se discordar.
- O `clean` apaga só os ramos `bench/<id>` e `bench/<id>-<n>` dos ids desta corrida, porque outra corrida no mesmo repo pode ainda não ter resultado; os demais ramos `bench/*` ficam e são citados. Vete aqui se discordar.
- O `clean` não remove worktree ligada do repo do cliente, apesar de o CS-11 falar em worktrees, porque a bancada não cria nenhuma lá; remove as árvores que sobraram em `/tmp/cepa-bench`, e um ramo em uso numa worktree é relatado e fica. Vete aqui se discordar.
- Uma corrida que nunca chega a uma decisão nunca é limpa pelo `clean`, e os ramos dela são apagados à mão, porque não há opção para forçar. Vete aqui se discordar.
- O `table --aggregate` não grava `result.json`, não conta os julgamentos nem diz a versão do juiz, porque é uma saída para copiar em `docs/` e só o `table` completo libera o `clean`. Vete aqui se discordar.
- No `--aggregate`, item contado é o que tem os três braços (`historical`, `build-solo` e `no-cepa`) julgados e não foi descartado. Uma configuração fora dos três não aparece nem muda as contagens, porque o nome dela é texto livre e pode ser o do cliente; se ela descartou o item, ele conta como descartado, como na tabela. Vete aqui se discordar.
- Quando a regra não roda, o `--aggregate` diz quantos itens carecem de cada coisa em vez dos ids, e não diz o motivo de nenhum descarte, porque o motivo é texto livre do juiz. Vete aqui se discordar.
- A recusa de gravar dentro do repo Cepa vale para todos os comandos, inclusive `table` e `clean`, e olha a pasta da bancada e a pasta da corrida, com links seguidos, contra todas as árvores que o `git worktree list` mostra. Um link plantado mais fundo dentro da pasta da corrida não é conferido, porque só alguém mexendo na mão o cria. Vete aqui se discordar.
- Se o git não consegue listar as árvores do repo Cepa, o comando recusa em vez de conferir só a árvore atual. Uma cópia do script fora de um checkout confere só a própria pasta. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- **Como ligar plugins só numa sessão não foi verificado.** A especificação exige o efeito (a lista de plugins carregados bate com a configuração) e deixa o mecanismo para a construção. Se o Claude Code não permitir lançar uma sessão sem o `CLAUDE.md` global e sem os plugins do usuário, o CS-3 falha na configuração `no-cepa` e o braço C precisa de outro desenho.
- **A lista pode ficar com menos de 30.** As transcrições antigas podem ter sido apagadas e a primeira versão do arquivo de prova pode não estar no git. `list` mostra o número antes de qualquer gasto; abaixo de 30 o teste do sinal perde força e a decisão de seguir é do dono.
- **Arquivos de processo commitados pela hierarquia podem denunciar o braço A.** O `build-hex` escreve arquivos de tarefa e de resultado; se algum estiver no diff fora das pastas excluídas, o juiz vê. A lista de exclusão fica na configuração da corrida para ser ajustada depois da etapa de ruído. O braço B também deixa rastro (visto ao construir o CS-3, 2026-12-31): o fluxo do `build-solo` commita `docs/pair-review/<id>.yaml`, e o hook `autonomous-checkpoint` do `common` grava em `docs/autonomous/`. O CS-5 precisa excluir as duas pastas também.
- **O custo do braço A inclui o juiz original** (visto ao construir o CS-4, 2026-12-31). O custo de A é o da sessão original inteira, então inclui o juiz da época (`proof-reviewer`, `completion-auditor`) e qualquer devolução depois da primeira passada, enquanto B e C são registrados sem juiz. Isso infla A diante da regra dos 70%, e o CS-9 precisa separar essa parte antes de aplicar a regra (o `subagents/*.meta.json` da transcrição guarda o tipo de cada subagente no campo `agentType`). **Resolvido pelo CS-9:** o `rebuild --config historical` grava o custo da primeira passada (sem o juiz da época e sem as devoluções) e o da sessão inteira sem o juiz, lidos da transcrição e dos subagentes, e a regra dos 70% usa o primeiro. Um registro feito antes disso não tem o número e segura a decisão. Sobra um viés: o que a sessão gasta depois do começo da última rodada do `proof-reviewer` (validação final e fechamento) continua no custo de A, porque a validação faz parte da hierarquia. Isso aumenta A e favorece aposentar a hierarquia, então um percentual perto de 70% pede essa conferência antes de aplicar a decisão.
- **Se o juiz real escreve o campo `stopped_by` não foi verificado** (visto ao construir o CS-7, 2026-12-31). Os testes usam um juiz falso. Se o `proof-reviewer` omitir o campo, todo `needs-human` vira inválido e, na segunda vez, o item sai dos três braços. A etapa de ruído (CS-8) é o lugar de conferir isso, antes dos 30.
- **O juiz favorece A.** O braço A foi moldado por meses contra este juiz, e a seção 8.2 mostra que o juiz aceita uma troca de palavra. A bancada conta as recusas por julgamento, mas não resolve isso; a seção 8.4 já lista como limite.
- **O teste vermelho de abertura não existe para todo item.** Onde não existe, os braços recebem só o texto e a spec. A coluna da lista permite ler o resultado separado por esse grupo, sem regra de decisão própria.
- **Custo da corrida não estimado.** São até 65 construções (30 de B, 30 de C, 5 repetidas de B) e até 95 julgamentos de primeira passada (30 × 3 + 5), fora as devoluções. A etapa de ruído dá o custo médio real de uma construção e de um julgamento antes dos 30.
