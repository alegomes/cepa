# Especificação: tempos do run

**Status:** ready-to-build
**Aberta em:** 2026-12-16            **Fechada em:** 2026-12-16
**Fontes lidas:** common/bin/cepa-run, common/bin/cepa-clock, common/bin/_run_digest.py, tests/run-all.sh, docs/cepa-until.md, docs/archive/estrategia-drain-plan-velocidade.md, BACKLOG.md, .claude/queues/cepa/queue.yaml, registros `.claude/queues/**/until/*.jsonl`

## Como chegamos aqui
"Quero que o run mostre o timestamp (em formato humano) de início de fim de cada item e também do run como um todo. O ideal é que ele colete o tempo de execução de cada etapa do run a fim de gerar análises posteriores e otimizações para acelerar o processo sem perder a qualidade" (dono, 2026-12-16)

## Problema
Quem olha a tela final do `cepa run` não vê quando cada item começou e terminou, nem para onde foi o tempo. O registro do run (`<run>.jsonl`) já guarda o horário de cada evento e a duração de cada tentativa e de cada build, mas nenhuma tela soma isso por item e nada compara um run com outro. Dentro de um item, o tempo de cada agente só existe na transcrição da conversa, fora do repo.

Medição de partida, pelos registros dos 34 runs concluídos desde 2026-11-15:
- Tempo total: 1.199.177 s (333 h), soma de `run_end` menos `run_start`.
- Builds do supervisor: 708.654 s ÷ 1.199.177 s = 59%. Sessões dos itens: 439.381 s ÷ 1.199.177 s = 37%.
- Build acima de 10 min, média por dia de largada do run: 2.069 s (34 min) em 2026-11-15 e 4.440 s (74 min) em 2026-12-14.

## Escopo
### Entra
- Início, fim e duração de cada item e do run inteiro, em formato humano, na tela do `cepa run`.
- Registro do tempo de cada etapa do run, em formato que um programa lê.
- Tempo de cada agente dentro do item e dos arquivos de teste mais lentos do build, quando o build os informa.
- Estimativa de conclusão do item em curso e do run inteiro, no painel `Time`.
- Comando que compara runs, mostra sinais de qualidade ao lado do tempo e ordena o que mais pesa, lendo também os runs antigos.
### Não entra
- Acelerar qualquer etapa (build, prova, agentes): cada otimização vira item próprio, medido pelo comando desta spec.
- Aviso automático de run mais lento que o normal: a comparação só sai quando alguém pede.
- Comparar runs de repos diferentes: os builds não são comparáveis.

## Estado e migração
- Registros novos (`<run>.jsonl`) ganham os tempos por agente e por arquivo de teste. Os eventos e campos de hoje não mudam de nome nem de sentido.
- Os 69 registros antigos não são reescritos. O comando lê o que eles têm; o tempo por agente vem da transcrição quando o registro tem `session_id` e a transcrição ainda existe nesta máquina.

## Critérios de sucesso
### CS-1: A tela final do run traz o painel `Time`, com início, fim, duração, trabalho e build de cada item, e o run inteiro na última linha
**Surface:** cli
**Red test:** um run com `claude` de mentira e dois itens, um deles com build vermelho e segunda tentativa, termina com um painel `Time` de três linhas; o fim de cada item é o fim do último build dele, as duas tentativas somam na mesma linha, e a última linha traz início, fim e duração do run. Hoje o painel não existe.

### CS-2: Durante o run, o painel `Time` sai na largada de cada item, com os horários reais dos itens já fechados
**Surface:** cli
**Red test:** no mesmo run, a saída da largada do segundo item traz o painel `Time` com início, fim e duração do primeiro. Hoje só há o horário de largada.

### CS-3: O registro do run guarda o tempo de cada agente que trabalhou no item
**Surface:** cli
**Red test:** um item cuja transcrição tem dois agentes com horários sobrepostos deixa no `<run>.jsonl` o nome, o início, o fim e os segundos de cada um, e um total que conta o trecho sobreposto uma vez. Com a transcrição ausente ou ilegível, o run termina com o mesmo código de saída e o tempo fica marcado como ausente. Hoje o registro não tem nada por agente.

### CS-4: O registro do run guarda os arquivos de teste mais lentos de cada build, quando o build os informa
**Surface:** cli
**Red test:** um build que imprime o bloco `mais lentos:` de `tests/run-all.sh` deixa no `<run>.jsonl` os arquivos e os segundos de cada um; um build sem esse bloco deixa o campo ausente e o run segue. Hoje essa informação fica só no `.log`.

### CS-5: `cepa run times <fila>/<run>` detalha para onde foi o tempo de um run, inclusive antigo
**Surface:** cli
**Red test:** sobre uma cópia do registro `run-termina-em-done-no-herdr/2026-12-14-1050`, o comando imprime o run de 15h07 (54.426 s entre `run_start` e `run_end`), 31.309 s de build (58%) e 23.049 s de sessões dos itens (42%), as etapas em ordem do que mais pesa, e o registro continua idêntico byte a byte. Hoje o subcomando não existe.

### CS-6: `cepa run times` compara os últimos runs do repo e ordena as etapas pelo que mais pesa
**Surface:** cli
**Red test:** num repo temporário com três registros, um deles sem `run_end`, o comando imprime uma linha por run com duração total, trabalho, build e tempo médio por item entregue, marca o terceiro como `not finished` e o deixa fora das médias; `--json` devolve os mesmos números. Hoje o subcomando não existe.

### CS-7: Durante o run, o painel `Time` mostra a estimativa de conclusão do item em curso e do run inteiro
**Surface:** cli
**Red test:** num repo temporário com 10 itens entregues no histórico, de durações conhecidas, a largada do primeiro de três itens imprime a faixa de horário prevista para o fim do item e o horário previsto para o fim do run, iguais à conta feita sobre esse histórico; a largada do segundo item recalcula os dois a partir do horário real do primeiro. Com 9 itens no histórico, o painel diz `no estimate yet`. Com prazo menor que o previsto, diz que a fila não termina antes do prazo. Hoje não há estimativa nenhuma.

### CS-8: A comparação entre runs mostra os sinais de qualidade ao lado do tempo
**Surface:** cli
**Red test:** num repo git temporário com dois runs já pousados, um com build vermelho, segunda tentativa e item travado, e um commit `fix` posterior que altera uma linha escrita pelo primeiro run, `cepa run times` mostra para cada run as contagens de builds vermelhos, novas tentativas e travados, conta 1 conserto posterior no primeiro e 0 no segundo, e mostra há quantos dias cada run terminou. Um `fix` feito dentro do próprio run não conta. Hoje o subcomando não existe.

## Perguntas em aberto
- [x] Q1. Esta especificação termina em medir e mostrar, ou já inclui acelerar o run? — Medir, mostrar e comparar runs; cada otimização vira item próprio depois (dono, 2026-12-16)
- [x] Q2. Até que nível de detalhe medir: etapas do supervisor, agentes dentro do item, arquivos de teste dentro do build? — Os três; arquivos de teste só quando o build os informa (dono, 2026-12-16)
- [x] Q3. O fim de um item é quando o agente termina ou quando o build dele termina? — Fim do build, com a divisão entre trabalho e build; novas tentativas entram na mesma conta (dono, 2026-12-16)
- [x] Q4. A análise lê também os runs antigos? — Sim, com o que existir; o ausente aparece como ausente, nunca estimado, e nenhum registro antigo é reescrito (dono, 2026-12-16)
- [x] Q5. Onde os horários de cada item aparecem na tela final: linha própria sob o item, painel separado, ou na mesma linha? — Painel `Time` próprio, abaixo dos itens, em colunas, com o run inteiro na última linha (dono, 2026-12-16)
- [x] Q6. Que sinal de qualidade a comparação mostra ao lado do tempo? — Builds vermelhos, novas tentativas e itens travados, mais os consertos posteriores ligados ao run pelo git e mostrados como pista; ninguém precisa apontar o run num relato de bug (dono, 2026-12-16)
- [x] Q7. O painel `Time` mostra também previsão? — Sim, estimativa de conclusão do item em curso e do run inteiro (dono, 2026-12-16)

## Decided without asking
- Horário no formato `10:52 → 14:20 (3h28)`, no fuso da máquina; a data `dd/mm` aparece só quando o dia muda em relação ao início do run. O texto da tela segue em inglês, como o resto do `cepa run`. Vete aqui se discordar.
- Os tempos entram como campos e eventos no `<run>.jsonl` que já existe; nenhum arquivo de estado novo. Vete aqui se discordar.
- O comando é um subcomando do run: `cepa run times <fila>/<run>` detalha um run, e `cepa run times` sem argumento compara os 10 últimos runs do repo. `--json` devolve o mesmo conteúdo para programa. Vete aqui se discordar.
- O tempo por agente é gravado no registro no fim de cada item, e não só lido depois da transcrição, que fica fora do repo e expira. Vete aqui se discordar.
- Agentes em paralelo: cada um mostra o próprio tempo, e o total do item conta o minuto sobreposto uma vez só, como o `cepa clock` já faz. Vete aqui se discordar.
- Build que vale para dois itens (o run às vezes adia o build e confere dois itens juntos): os dois terminam no fim desse build, marcado como compartilhado, e o total do run conta esse build uma vez. Vete aqui se discordar.
- Espera por cota, por rede ou por resposta do dono é uma etapa à parte, nunca somada a trabalho nem a build. Vete aqui se discordar.
- Run sem evento de fim (processo morto) mostra o horário do último evento e a marca `not finished`, e fica fora das médias. Vete aqui se discordar.
- Falha ao medir nunca derruba o run: o tempo fica ausente e o run segue. Vete aqui se discordar.
- Estimativa do item: faixa entre os percentis 20 e 80 da duração (trabalho mais builds) dos 30 últimos itens entregues do repo, somada ao início do item. Faixa, e não horário único, porque o erro por item é grande. Vete aqui se discordar. · vetada em 2026-12-19: faixa p20-p80 de 35 min a 3h03 não serve de estimativa; substituída por horário único (mediana) com erro medido, em docs/spec/estimativa-do-run-por-bloco.md
- Estimativa do run: média desses mesmos 30 itens vezes os itens que faltam, somada à hora atual, recalculada a cada largada. Vete aqui se discordar.
- Com menos de 10 itens no histórico do repo, o painel diz `no estimate yet` em vez de chutar. Vete aqui se discordar.
- No painel final não há previsão, só horários reais; a estimativa feita na largada fica gravada no registro, para medir o quanto ela erra. Vete aqui se discordar.
- Conserto posterior é um commit com mensagem iniciada por `fix`, fora do run, que altera ou apaga linha cuja última autoria é de um commit do run. A tela chama isso de pista (`hint`). Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- A estimativa erra. Testada sobre os registros antigos, usando só o histórico anterior a cada run: por item (224 itens), erro mediano de 36%, e 138 ÷ 224 = 62% caíram dentro da faixa; por run (25 runs que esgotaram a fila), erro mediano de 19%, e 16 ÷ 25 = 64% ficaram a até 25% do real. O pior caso previu 20,3 h para um run de 4,1 h. O teste por run usou o número de itens que de fato rodaram, então o uso real pode errar mais.
- O conserto posterior é pista, não culpa: o git aponta o último a mexer na linha, e um run que só renomeou código pode levar a conta. Consertos que só acrescentam linhas e commits sem `fix` ficam de fora. No teste com os 16 commits `fix` desde 2026-11-15, 6 apontaram para um run anterior, 5 só para o próprio run e 5 para nenhum; os casos não foram conferidos um a um.
- Run recente tem menos consertos posteriores só por ser recente; por isso a tela mostra a idade dele.
- O nível por arquivo de teste depende do que o build imprime. Esta spec só cobre o formato de `tests/run-all.sh`; em repos Maven o build aparece como um bloco só.
