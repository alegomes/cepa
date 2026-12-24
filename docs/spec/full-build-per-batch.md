# Especificação: build completo por lote de itens no `cepa run`

**Status:** ready-to-build
**Aberta em:** 2026-12-23            **Fechada em:** 2026-12-23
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
- Medida em 2026-12-23 nesta máquina: o comando de `.claude/quick-check` levou 1min10 (70 s) e passou. O build completo médio dos 10 últimos runs é 13h18 ÷ 52 builds = 798 min ÷ 52 = 15,3 min. A checagem rápida custa 70 ÷ 920 = 8% de um build completo.

## Revisão de 2026-12-23
O dono disse que vinha respondendo "sim" sem acompanhar o raciocínio e pediu que as decisões fossem conferidas contra a qualidade e a robustez já conquistadas. Duas mudaram:
- **Reinstalação dos plugins (P2).** A resposta gravada era reinstalar logo depois da checagem do item. Isso poria em `~/.claude/cepa-live`, que vale para todas as sessões da máquina, um hook que só passou por 70 segundos de checagem. Hoje nenhum hook é instalado antes de a suíte inteira ficar verde, e essa garantia fica: o item entra no lote, e a reinstalação espera o build verde do lote. O custo é os itens seguintes do mesmo lote rodarem sob os hooks antigos, como já acontece hoje com qualquer sessão aberta.
- **Itens anteriores ao culpado (CS-8).** O texto dizia que ficavam entregues sem outro build. Rodar só os testes que falharam no commit deles não equivale a uma suíte verde, e em Gradle e Maven o build para no primeiro módulo vermelho. Agora o que sobra do lote passa por um build completo antes de contar como entregue. Esse build a mais só existe em lote vermelho.

Com isso as duas decisões de "Decided without asking" sobre reinstalar a partir do que sobrou na branch e o risco da P2 em "Riscos" perdem o objeto.

## Escopo
### Entra
- O build completo passa de um por par para um por lote de até N itens `done`, N configurável, padrão 4 (P1).
- No repo cepa, item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/` entra no lote; os plugins só são reinstalados depois de o build completo do lote ficar verde (P2, revista em 2026-12-23).
- Checagem do item, rodada pelo supervisor entre um item e o seguinte: o comando de `.claude/quick-check` mais os arquivos de teste cujo nome casa com os arquivos mudados (P3).
- No vermelho do lote: achar o culpado pelo commit final de cada item, tirar da branch do run o culpado e os itens depois dele, devolver os de depois a `pending` sem culpa (P4).
### Não entra
- Mapa de dependência entre teste e código e cache de resultado de teste: é a M6.
- Itens em paralelo: é a M8.
- Mudar o que o agente roda dentro do item (`cepa queue finish`, proof gate).
- Mudar a sessão de fechamento (`cepa run close`), que já roda um build completo próprio.

### Também entra, da rodada 2
- Opção `--batch N` do `cepa run`, padrão 4; `--batch 1` volta a um build completo por item (P5).
- Checagem do item vermelha: volta vermelha na hora, contando no teto `MAX_RED_RETURNS` (2), sem esperar o build do lote (P6).
- Linha de builds completos por item entregue no `cepa run times` (P7).

## Estado e migração
Nada nos dados que já existem. Registros `.jsonl` de runs antigos não têm o campo `lote` nem o evento da checagem do item, e o `cepa run times` os lê como hoje (a linha nova conta os eventos `verify` que eles já têm). Filas (`queue.yaml`) não mudam de formato. Um run em andamento na hora da atualização segue com o código que carregou ao subir. Quem roda `cepa run` sem a opção nova passa a ter lote de 4 em vez de par.

## Critérios de sucesso

Os testes ficam em `tests/test_cepa_run_batch_verify.py` (CS-1 a CS-10) e `tests/test_cepa_run_time_panel.py` (CS-11), no molde de `tests/test_cepa_run_pair_verify.py`: fila de mentira, agente de mentira, build de mentira que conta quantas vezes rodou.

### CS-1: Em um run de 5 itens `done` com build verde, o build completo roda 2 vezes: uma no primeiro item, uma no lote dos 4 seguintes
**Surface:** cli
**Red test:** `cepa run` sobre fila de 5 itens com build de mentira sempre verde; o contador do build marca 2. Hoje marca 3 (primeiro item mais dois pares).

### CS-2: `--batch 1` roda um build completo por item, e `--batch 2` repete o par de hoje
**Surface:** cli
**Red test:** a mesma fila de 5 itens com `--batch 1` marca 5 builds e com `--batch 2` marca 3. Hoje `cepa run` recusa a opção `--batch` como desconhecida.

### CS-3: `--batch 0` e `--batch` com valor não numérico são recusados antes de o run começar
**Surface:** cli
**Red test:** `cepa run --batch 0` sai com código diferente de zero, mensagem que cita `--batch`, e nenhum registro de run é criado. Hoje a mensagem é a de opção desconhecida.

### CS-4: Entre um item `done` e o seguinte o supervisor roda a checagem do item: o comando de `.claude/quick-check` mais os testes cujo nome casa com os arquivos mudados
**Surface:** cli
**Red test:** em repo de mentira com `.claude/quick-check` e com `tests/test_foo.py`, um item que muda `foo.py` deixa no registro do run um evento `item_check` com o comando do quick-check e `tests/test_foo.py` na lista de arquivos, antes do `item_start` do item seguinte. Hoje o evento não existe.

### CS-5: Checagem do item vermelha devolve o item na hora, sem build completo
**Surface:** cli
**Red test:** com quick-check de mentira vermelho no segundo item, o registro mostra a volta vermelha desse item (commits em branch lateral, item `pending` com a nota), o contador do build completo não sobe por causa dele, e o terceiro item começa do commit do primeiro. Depois de 2 voltas vermelhas pelo mesmo motivo o item fica `blocked`. Hoje o segundo item é adiado e o terceiro começa em cima dele.

### CS-6: No repo cepa, item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/` entra no lote, e os plugins só são reinstalados depois de o build completo do lote ficar verde
**Surface:** cli
**Red test:** em repo de mentira marcado como cepa, o segundo item muda `common/hooks/x.py`; o registro mostra `verify_adiado` para ele, nenhum `hooks_reinstalados` antes do `verify` verde do lote, e um só `hooks_reinstalados` depois dele, com `install.sh` de mentira chamado uma vez. Hoje esse item não é adiado.

### CS-7: Build do lote vermelho: o culpado é o primeiro item em cujo commit final os testes que falharam ficam vermelhos; ele e os de depois saem da branch do run
**Surface:** cli
**Red test:** lote de 4 itens em que o terceiro quebra `tests/test_y.py`; depois do build vermelho o registro mostra a rodada só de `tests/test_y.py` nos commits do primeiro e do segundo (verdes) e do terceiro (vermelha), a branch do run termina no commit do segundo, o terceiro leva a volta vermelha e o quarto volta a `pending` sem contar volta vermelha. Hoje não se forma lote de 4.

### CS-8: Depois de tirar o culpado, o que sobrou do lote passa por um build completo antes de contar como entregue
**Surface:** cli
**Red test:** no cenário do CS-7, depois de a branch do run voltar ao commit do segundo item o build completo roda mais uma vez nesse commit; verde, o primeiro e o segundo terminam como entregues; vermelho, a busca do culpado repete sobre os dois. O contador do build marca um build a mais que o do lote.

### CS-9: Lote vermelho não reinstala plugins de nenhum item tirado da branch
**Surface:** cli
**Red test:** no cenário do CS-7 com o terceiro item mudando `common/hooks/x.py`, o `install.sh` de mentira não é chamado por causa do terceiro; se o segundo item também mudou um hook, a reinstalação acontece uma vez, depois do build verde do CS-8, a partir do commit do segundo.

### CS-10: Lote ainda aberto no fim da fila ou do run é conferido antes de o run fechar
**Surface:** cli
**Red test:** fila de 3 itens (primeiro com build próprio, dois no lote aberto): o build completo roda sobre os dois antes do evento `run_end`, total de 2 builds. Com o run parado por troca de branch, cada item do lote aberto termina como travado com a nota de que o build adiado não rodou. Hoje só um item fica aberto no fim.

### CS-11: `cepa run times` mostra quantos builds completos o run rodou por item entregue
**Surface:** cli
**Red test:** sobre registro de mentira com 2 eventos `verify` e 5 itens entregues, a saída traz a linha com `2 ÷ 5 = 0,4`, e `--json` traz o campo com 0.4; com 0 itens entregues a linha diz que não há o que dividir. Hoje a linha e o campo não existem.

## Perguntas em aberto
- [x] P1. O par vira lote de até N itens, com N configurável e padrão 4? Resposta do dono (2026-12-23): sim.
- [x] P2. No repo cepa, o item que mexe em `hooks/` ou `bin/` de plugin também entra no lote, com a reinstalação dos plugins feita logo depois de a checagem do item passar (sem esperar o build completo) e desfeita se o build do lote vier vermelho? Resposta do dono (2026-12-23): sim. Revista em 2026-12-23: a reinstalação espera o build verde do lote, ver "Revisão de 2026-12-23".
- [x] P3. Entre um item e o seguinte, o supervisor roda ele mesmo a checagem do item: o comando de `.claude/quick-check` mais os arquivos de teste cujo nome casa com os arquivos mudados? O mapa real de dependência entre teste e código fica para a M6. Resposta do dono (2026-12-23): sim.
- [x] P4. No vermelho do lote, o supervisor acha o culpado rodando os arquivos que falharam no commit final de cada item (como faz hoje no par), tira da branch do run o culpado e todos os itens depois dele, e devolve os de depois a `pending` sem culpa? Resposta do dono (2026-12-23): sim.
- [x] P5. O tamanho do lote entra como opção `--batch N` do `cepa run`, padrão 4, e `--batch 1` volta a um build completo por item? Resposta do dono (2026-12-23): sim.
- [x] P6. Quando a checagem do item vem vermelha, o item sofre a volta vermelha na hora (commits para a branch lateral, item de volta a `pending` com a nota, contando no teto de 2 voltas vermelhas, `MAX_RED_RETURNS`), sem esperar o build do lote? Resposta do dono (2026-12-23): sim.
- [x] P7. O `cepa run times` ganha uma linha com quantos builds completos o run rodou por item entregue? Resposta do dono (2026-12-23): sim.

## Decided without asking
- A busca do culpado é linear, na ordem dos itens do lote, e para no primeiro commit em que os arquivos que falharam ficam vermelhos: com lote de 4 são no máximo 3 rodadas, cada uma só dos arquivos que falharam. Vete aqui se discordar. · mantida em 2026-12-23
- Depois de tirar o culpado da branch do run, os plugins são reinstalados a partir do que sobrou na branch (`sh bin/install.sh --clean`), e não com `bin/install.sh --rollback`: a cópia de segurança `.prev` guarda um nível só e um lote pode ter mais de uma reinstalação. Vete aqui se discordar. · mantida em 2026-12-23
- O primeiro item `done` de cada run continua com build completo próprio: é ele que mede a duração da suíte, usada na conta do prazo. Vete aqui se discordar. · mantida em 2026-12-23
- Item que não fecha `done` (bloqueado, sem progresso) não fecha o lote nem conta no tamanho dele; o lote fecha ao chegar a N itens `done`, no fim da fila ou no fim do run, como o par faz hoje. Vete aqui se discordar. · mantida em 2026-12-23
- Em run com prazo, a condição de tempo para adiar continua a de hoje (cabem dois builds mais a reserva). Vete aqui se discordar. · mantida em 2026-12-23
- Comando de `--verify` que o supervisor não reconhece (nem `tests/run-all.sh`, nem Gradle, nem Maven) continua com um build por item, como hoje. Vete aqui se discordar. · mantida em 2026-12-23
- "Nome casa" quer dizer: na suíte do cepa, arquivo de `tests/` cujo nome contém o nome do arquivo mudado (sem extensão, com `-` trocado por `_`); em Gradle e Maven, classe de teste `<Nome>Test` ou `<Nome>IT` da classe mudada. Sem `.claude/quick-check` no repo, roda só os testes casados; sem nenhum dos dois, não há checagem do item, como hoje. Vete aqui se discordar. · mantida em 2026-12-23
- A checagem do item grava no registro do run um evento novo, `item_check` (comando, arquivos de teste casados, resultado, segundos). Vete aqui se discordar. · mantida em 2026-12-23
- O evento `verify_adiado` do registro do run continua com esse nome e ganha o campo `lote` (posição do item no lote). Vete aqui se discordar. · mantida em 2026-12-23

## Riscos e o que ficou de fora desta especificação
- Com a P2, hooks de um item que ainda não passou pelo build completo ficam instalados em `~/.claude/cepa-live` até o lote fechar. A instalação é uma só na máquina: valem para o item seguinte do run e para qualquer outra sessão aberta nesse intervalo.
- O ganho estimado no diagnóstico (de 52 builds para cerca de 13) supõe que todo item entra em lote. Com a exclusão de hooks e bin mantida, o ganho no repo cepa fica perto de zero.
