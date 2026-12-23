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
- Medida em 2026-12-23 nesta máquina: o comando de `.claude/quick-check` levou 1min10 (70 s) e passou. O build completo médio dos 10 últimos runs é 13h18 ÷ 52 builds = 798 min ÷ 52 = 15,3 min. A checagem rápida custa 70 ÷ 920 = 8% de um build completo.

## Escopo
### Entra
- O build completo passa de um por par para um por lote de até N itens `done`, N configurável, padrão 4 (P1).
- No repo cepa, item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/` entra no lote; os plugins são reinstalados logo depois de a checagem do item passar, e a reinstalação é desfeita se o build do lote vier vermelho por causa dele ou de item anterior (P2).
- Checagem do item, rodada pelo supervisor entre um item e o seguinte: o comando de `.claude/quick-check` mais os arquivos de teste cujo nome casa com os arquivos mudados (P3).
- No vermelho do lote: achar o culpado pelo commit final de cada item, tirar da branch do run o culpado e os itens depois dele, devolver os de depois a `pending` sem culpa (P4).
### Não entra
- Mapa de dependência entre teste e código e cache de resultado de teste: é a M6.
- Itens em paralelo: é a M8.
- Mudar o que o agente roda dentro do item (`cepa queue finish`, proof gate).

## Estado e migração
(a preencher)

## Critérios de sucesso
(a preencher)

## Perguntas em aberto
- [x] P1. O par vira lote de até N itens, com N configurável e padrão 4? Resposta do dono (2026-12-23): sim.
- [x] P2. No repo cepa, o item que mexe em `hooks/` ou `bin/` de plugin também entra no lote, com a reinstalação dos plugins feita logo depois de a checagem do item passar (sem esperar o build completo) e desfeita se o build do lote vier vermelho? Resposta do dono (2026-12-23): sim.
- [x] P3. Entre um item e o seguinte, o supervisor roda ele mesmo a checagem do item: o comando de `.claude/quick-check` mais os arquivos de teste cujo nome casa com os arquivos mudados? O mapa real de dependência entre teste e código fica para a M6. Resposta do dono (2026-12-23): sim.
- [x] P4. No vermelho do lote, o supervisor acha o culpado rodando os arquivos que falharam no commit final de cada item (como faz hoje no par), tira da branch do run o culpado e todos os itens depois dele, e devolve os de depois a `pending` sem culpa? Resposta do dono (2026-12-23): sim.
- [ ] P5. O tamanho do lote entra como opção `--batch N` do `cepa run`, padrão 4, e `--batch 1` volta a um build completo por item?
- [ ] P6. Quando a checagem do item vem vermelha, o item sofre a volta vermelha na hora (commits para a branch lateral, item de volta a `pending` com a nota, contando no teto de 2 voltas vermelhas, `MAX_RED_RETURNS`), sem esperar o build do lote?
- [ ] P7. O `cepa run times` ganha uma linha com quantos builds completos o run rodou por item entregue?

## Decided without asking
- A busca do culpado é linear, na ordem dos itens do lote, e para no primeiro commit em que os arquivos que falharam ficam vermelhos: com lote de 4 são no máximo 3 rodadas, cada uma só dos arquivos que falharam. Vete aqui se discordar.
- Depois de tirar o culpado da branch do run, os plugins são reinstalados a partir do que sobrou na branch (`sh bin/install.sh --clean`), e não com `bin/install.sh --rollback`: a cópia de segurança `.prev` guarda um nível só e um lote pode ter mais de uma reinstalação. Vete aqui se discordar.
- O primeiro item `done` de cada run continua com build completo próprio: é ele que mede a duração da suíte, usada na conta do prazo. Vete aqui se discordar.
- Item que não fecha `done` (bloqueado, sem progresso) não fecha o lote nem conta no tamanho dele; o lote fecha ao chegar a N itens `done`, no fim da fila ou no fim do run, como o par faz hoje. Vete aqui se discordar.
- Em run com prazo, a condição de tempo para adiar continua a de hoje (cabem dois builds mais a reserva). Vete aqui se discordar.
- Comando de `--verify` que o supervisor não reconhece (nem `tests/run-all.sh`, nem Gradle, nem Maven) continua com um build por item, como hoje. Vete aqui se discordar.
- "Nome casa" quer dizer: na suíte do cepa, arquivo de `tests/` cujo nome contém o nome do arquivo mudado (sem extensão, com `-` trocado por `_`); em Gradle e Maven, classe de teste `<Nome>Test` ou `<Nome>IT` da classe mudada. Sem `.claude/quick-check` no repo, roda só os testes casados; sem nenhum dos dois, não há checagem do item, como hoje. Vete aqui se discordar.
- O evento `verify_adiado` do registro do run continua com esse nome e ganha o campo `lote` (posição do item no lote). Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- Com a P2, hooks de um item que ainda não passou pelo build completo ficam instalados em `~/.claude/cepa-live` até o lote fechar. A instalação é uma só na máquina: valem para o item seguinte do run e para qualquer outra sessão aberta nesse intervalo.
- O ganho estimado no diagnóstico (de 52 builds para cerca de 13) supõe que todo item entra em lote. Com a exclusão de hooks e bin mantida, o ganho no repo cepa fica perto de zero.
