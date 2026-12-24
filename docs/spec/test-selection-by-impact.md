# Especificação: seleção de testes por impacto na checagem do item

**Status:** ready-to-build
**Aberta em:** 2026-12-23            **Fechada em:** 2026-12-23
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, docs/spec/full-build-per-batch.md, tests/run-all.sh, common/bin/cepa-run (`record_green`, `green_on_record`, `failed_tests`), registros `.jsonl` dos 10 runs mais recentes do repo cepa (campo `mais_lentos` do evento `verify`), docs/proof/*.yaml do repo cepa (171 arquivos com `base_commit` e `head_commit`, de 2026-11-23 em diante)

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas, e em 2026-12-23 disse "pode seguir para a seleção de testes por impacto" (M6), depois de pedir menos perguntas, mais decisão do agente e a qualidade no patamar mais alto.

## Problema
A especificação do build por lote (docs/spec/full-build-per-batch.md) põe entre um item e o seguinte uma checagem do item que escolhe os testes pelo nome do arquivo. Nome parecido erra para os dois lados: deixa de fora o teste que depende do arquivo mudado sem ter o nome dele, e não sabe dizer quanto tempo a escolha vai levar. Cada vermelho que escapa da checagem só aparece no build do lote, que então custa a busca do culpado, um build a mais e o retrabalho dos itens de depois.

### O que a leitura mostrou (2026-12-23)
- A proposta original tinha duas partes: escolher testes pelo impacto e reaproveitar o verde de teste cujas dependências não mudaram, pulando-o no build completo. A segunda parte saiu, por dois motivos medidos.
- Primeiro motivo, ganho. O supervisor do run é um arquivo só, `common/bin/cepa-run`, com 12.450 linhas, e 82 arquivos de teste (`tests/test_cepa_until*.py` e `tests/test_cepa_run*.py`) dependem dele, entre eles os 10 mais lentos da suíte (de 127 a 376 segundos cada, num build de 918 segundos). Dos 171 itens medidos, 82 mexem nos arquivos do supervisor (82 ÷ 171 = 48%). Com lote de 4 itens, a chance de o lote não tocar no supervisor é (89 ÷ 171)^4 = 0,52^4 = 7%. Em 93% dos lotes os testes lentos teriam de rodar de qualquer jeito.
- Segundo motivo, qualidade. Pular teste no build completo só é seguro se o mapa de dependências for completo. Dos 352 arquivos de teste, 286 abrem subprocessos (hooks em Python, scripts de shell), e o que um script de shell lê não dá para observar sem privilégio de administrador no macOS. Um mapa incompleto pularia um teste que deveria ter rodado. O build completo segue rodando tudo.
- O mapa serve sem risco num lugar: a checagem do item. Ali um mapa incompleto custa só detectar mais tarde, porque o build do lote continua inteiro.
- Hoje o supervisor guarda só os 10 arquivos mais lentos de cada build (`mais_lentos`), não a duração de todos.
- Vermelho no build completo, do registro de 2026-12-18 em diante no repo cepa: 4 eventos `verify_vermelho` em 66 builds (6%). Com lote de 4, a chance de um lote vir vermelho, se nada mudar, é 1 − 0,94^4 = 22%.

## Escopo
### Entra
- Um mapa, por arquivo de teste, dos arquivos do repo que ele usa e de quanto tempo ele leva, gravado durante o build completo que o supervisor já roda.
- A checagem do item do build por lote passa a escolher os testes por esse mapa, dentro de um orçamento de tempo, no lugar da regra do nome parecido.
- Um registro, a cada build completo, de quais testes o mapa dizia não terem sido afetados e se algum deles falhou. É a evidência para um dia decidir sobre pular testes; nesta especificação nada é pulado.
### Não entra
- Pular qualquer teste no build completo, com ou sem cache. Motivos em "O que a leitura mostrou".
- Mapa por função ou por linha: o grão é o arquivo.
- Mapa observado em Gradle e Maven: nesses repos a escolha é pelo módulo do arquivo mudado mais a regra do nome, sem rastreio.
- Dividir o `common/bin/cepa-run` em arquivos menores, que é o que faria o mapa render mais. Fica anotado em "Riscos".

## Estado e migração
Nada nos dados que já existem. O mapa é um arquivo novo, fora do git, ao lado do registro de builds verdes que o supervisor já mantém; repo sem mapa cai na regra do nome parecido da especificação do build por lote. Depende de docs/spec/full-build-per-batch.md estar construída: sem a checagem do item, o mapa não tem quem o use.

## Critérios de sucesso

Os testes ficam em `tests/test_test_impact_map.py` (CS-1 a CS-4), `tests/test_cepa_run_item_check_impact.py` (CS-5 a CS-9) e `tests/test_cepa_run_impact_shadow.py` (CS-10 e CS-11).

### CS-1: `tests/run-all.sh` com `CEPA_TEST_IMPACT=<pasta>` grava, por arquivo de teste, os arquivos do repo que ele usou e os segundos que levou
**Surface:** cli
**Red test:** numa cópia mínima do repo com `tests/test_a.py` que abre `lib/a.py` e roda `python3 hooks/h.py` como subprocesso, o comando deixa em `<pasta>/test_a.json` a lista com `lib/a.py`, `hooks/h.py` e o próprio `tests/test_a.py`, mais `seconds`. Hoje a variável é ignorada e nada é gravado.

### CS-2: O rastreio alcança os subprocessos Python e os scripts passados como argumento
**Surface:** cli
**Red test:** `tests/test_b.py` roda `bash hooks/s.sh`, e `hooks/h.py` (chamado por ele) lê `lib/c.py`; o registro de `test_b` traz `hooks/s.sh`, `hooks/h.py` e `lib/c.py`. Caminho fora do repo e arquivo temporário não entram.

### CS-3: Sem a variável, a suíte roda como hoje
**Surface:** cli
**Red test:** `tests/run-all.sh` sem `CEPA_TEST_IMPACT` não cria nenhum arquivo de mapa, não exporta nada novo para os testes e tem o mesmo código de saída e o mesmo resumo de antes.

### CS-4: Arquivo de teste que falha ou estoura o teto não entra no mapa
**Surface:** cli
**Red test:** com `tests/test_c.py` falhando, `<pasta>/test_c.json` não existe depois da rodada; o mapa só guarda o que foi observado numa rodada verde do arquivo.

### CS-5: O supervisor grava o mapa a cada build completo verde e o guarda ao lado do registro de builds verdes
**Surface:** cli
**Red test:** depois de um `cepa run` de um item com build de mentira verde que respeita `CEPA_TEST_IMPACT`, existe o arquivo de mapa do repo com o commit do build, a lista por arquivo de teste e as durações; build vermelho não substitui o mapa anterior.

### CS-6: A checagem do item escolhe os testes que o mapa liga aos arquivos mudados
**Surface:** cli
**Red test:** com mapa em que `tests/test_x.py` usa `lib/core.py` (nome sem relação), um item que muda `lib/core.py` deixa no evento `item_check` do registro do run `tests/test_x.py` na lista e `selecao: mapa`. Hoje, pela regra do nome, `test_x.py` fica de fora.

### CS-7: Teste novo ou mudado pelo item, e arquivo mudado que o mapa não conhece, nunca ficam de fora por causa do mapa
**Surface:** cli
**Red test:** item que cria `tests/test_novo.py` e `lib/novo.py`: `test_novo.py` entra na checagem, e para `lib/novo.py` vale a regra do nome parecido; o evento marca `selecao: mapa+nome`.

### CS-8: A checagem cabe num orçamento de tempo, e o que ficou de fora é registrado
**Surface:** cli
**Red test:** com mapa em que 30 testes dependem do arquivo mudado e somam 900 segundos, e orçamento de 180 segundos, a checagem roda primeiro os testes mudados pelo item, depois os de nome casado, depois os que dependem de menos arquivos, até caber; o evento `item_check` traz `fora_do_orcamento` com os que não rodaram. `--item-check-budget 0` desliga o teto.

### CS-9: Sem mapa, ou com mapa ilegível, a checagem cai na regra do nome parecido
**Surface:** cli
**Red test:** sem arquivo de mapa, o evento `item_check` traz `selecao: nome` e os mesmos testes que a especificação do build por lote escolhe; com o arquivo corrompido, idem, mais o evento `mapa_ilegivel`. O run não para em nenhum dos dois casos.

### CS-10: A cada build completo o supervisor registra o que o mapa teria dispensado e se errou
**Surface:** cli
**Red test:** com mapa em que `tests/test_y.py` não depende de nada que o lote mudou, e build de mentira em que `test_y.py` falha, o registro do run ganha o evento `impacto_conferido` com `nao_afetados` (contagem), `segundos_nao_afetados` e `erros: ["tests/test_y.py"]`. Com o build verde, `erros` vem vazio. O build roda todos os testes nos dois casos.

### CS-11: `cepa run times` mostra o que o mapa teria poupado e quantas vezes teria errado
**Surface:** cli
**Red test:** sobre registro de mentira com dois eventos `impacto_conferido` (300 e 100 segundos não afetados, um erro no total) e 1.800 segundos de build, a saída traz `400 ÷ 1800 = 22%` e `1 erro em 2 builds`; `--json` traz os mesmos números. Hoje a linha não existe.

## Perguntas em aberto
- [x] Nenhuma pergunta foi feita ao dono nesta especificação. Em 2026-12-23 ele pediu: "pergunte-me menos e decida mais de forma autônoma", com o foco no resultado e a qualidade no patamar mais alto. As decisões estão todas em "Decided without asking".

## Decided without asking
- Nenhum teste é pulado no build completo; o mapa só escolhe o que roda na checagem do item. Vete aqui se discordar.
- O grão do mapa é o arquivo, e ele é observado (o que o teste de fato abriu e executou numa rodada verde), não deduzido do código. Vete aqui se discordar.
- O rastreio usa o gancho de auditoria do Python (`sys.addaudithook`), carregado em todo processo Python filho, e trata como dependência todo argumento de subprocesso que é um arquivo do repo. O que um script de shell lê por dentro fica de fora, e isso é aceito porque o mapa não dispensa teste no build completo. Vete aqui se discordar.
- O orçamento padrão da checagem do item é 180 segundos, regulável por `--item-check-budget` no `cepa run`. Vete aqui se discordar.
- Ordem dentro do orçamento: testes mudados pelo item, depois os de nome casado, depois os que dependem de menos arquivos (os mais específicos). Vete aqui se discordar.
- O mapa fica fora do git, ao lado do registro de builds verdes, e um mapa velho continua valendo até o próximo build verde. Vete aqui se discordar.
- Em Gradle e Maven não há rastreio: a escolha é pelo módulo do arquivo mudado mais a regra do nome. Vete aqui se discordar.
- O registro `impacto_conferido` entra agora, mesmo sem ninguém pular teste, para que uma decisão futura sobre cache tenha número medido. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- Esta especificação não tira tempo do build. O que ela rende é menos lote vermelho, e esse efeito só se mede depois de o build por lote existir.
- Enquanto `common/bin/cepa-run` for um arquivo de 12.450 linhas do qual 82 testes dependem, quase todo item do repo cepa "afeta" os testes mais lentos. Dividir esse arquivo é o que mudaria a conta, e não está em nenhuma das quinze melhorias.
- Rastrear a suíte tem custo de tempo no build completo. O CS-3 garante que desligado não custa nada; o custo ligado precisa ser medido na construção, e se passar de 5% do build o rastreio roda só a cada N builds.
