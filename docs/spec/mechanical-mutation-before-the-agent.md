# Especificação: mutação mecânica antes do `proof-reviewer`

**Status:** ready-to-build
**Aberta em:** 2026-12-23            **Fechada em:** 2026-12-23
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, docs/spec/proof-proportional-to-risk.md, docs/spec/unproven-reasons-reach-the-builder.md, build-hex/agents/proof-reviewer.md, common/bin/cepa-isolate, docs/proof/*.yaml dos repos cepa (184 arquivos), wego-faturamento-backend (109) e wego-digitacao-backend (24) revisados de 2026-11-23 em diante, `pom.xml` do wego-faturamento-backend

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas. A M3 (mutação mecânica antes do agente) virou a quarta em 2026-12-23, quando a medida da M2 mostrou que os itens de mais de 100 linhas concentram 55% do tempo de prova no repo cepa e 86% nos repos WeGo.

## Problema
O `proof-reviewer` (o agente que quebra cada linha mudada e exige que um teste fique vermelho) faz cada quebra à mão: lê o trecho, escolhe a quebra, edita o arquivo numa cópia descartável do repo, roda o teste, lê o resultado, desfaz. É trabalho de máquina feito por um modelo, uma quebra por vez.

### O que a leitura mostrou (2026-12-23)
- Quebras por arquivo de prova, contando as linhas de resultado da seção `perturbation` dos arquivos revisados de 2026-11-23 em diante: cepa, 1825 em 184 arquivos (mediana 9, média 9,9); wego-faturamento-backend, 1433 em 109 (mediana 10, média 13,1); wego-digitacao-backend, 220 em 24 (mediana 7, média 9,2). A conta inclui uma ou duas linhas de linha de base e de limpeza por arquivo.
- Tempo por quebra, aproximado: no cepa, 1867 min de prova ÷ 87 itens = 21 min por item, ÷ 10 quebras = cerca de 2 min por quebra. Nos repos WeGo, 4175 ÷ 120 = 35 min por item, ÷ 12 quebras = cerca de 3 min.
- Toda prova usa a técnica manual: 316 de 317 arquivos têm `technique: perturbation`. O PIT (a ferramenta de mutação para Java que o `proof-reviewer` pode usar como atalho) aparece em 1 de 109 provas do wego-faturamento-backend, embora o `pom.xml` desse repo já o configure nos módulos `domain`, `application` e `infrastructure`.
- No repo cepa não há ferramenta de mutação instalada. O código de lá é Python, shell e prompt em markdown.
- Quebrar shell já causou acidente: em 2026-12-13 uma quebra virou `kill -s TERM -- -1` e matou todas as sessões abertas. Daí o `cepa isolate` (roda um comando sem deixá-lo sinalizar processos de fora), que o `proof-reviewer` é obrigado a usar.
- A regra de hoje para Java continua valendo como contexto: mutante morto por teste interno não prova mudança que alcança HTTP; essa precisa de um teste externo (`@QuarkusTest`) vermelho.

## Escopo
### Entra
- Um comando do `cepa` quebra as linhas mudadas do item, roda os testes e entrega a lista de quebras mortas e sobreviventes (P1).
- Primeira versão: Python, com a quebra feita pelo comando, e Java nos módulos em que o `pom.xml` já configura o PIT (P2).
- Quebra morta pelo comando conta como prova; o agente só trata as sobreviventes. Mudança em Java que alcança HTTP continua exigindo a quebra contra o teste externo (P3).
- Por quebra, rodam só os testes ligados ao arquivo: os de nome casado e os que o item mudou (P4).
- Quem roda o comando é o `proof-reviewer`, como primeiro passo (P5).
- Teto de 40 quebras por item; as linhas que ficaram sem quebra são listadas e continuam com o agente (P6).
- O resultado completo fica versionado em `docs/proof/<item>.mutants.yaml` (P7).
- Dois cortes: Python primeiro, Java com PIT depois (P8).
### Não entra
- Quebrar shell e prompt em markdown: seguem com o agente. Quebrar shell às cegas já matou todas as sessões abertas em 2026-12-13.
- Tirar qualquer checagem que o `proof-reviewer` faz hoje: a de dublê de teste que não faz nada, a do teste externo em Java, a do teste de regressão vermelho no commit de antes. Ficam todas.
- Instalar o PIT em repo que não o configura.
- Mudar o veredito ou o vocabulário de estados do arquivo de prova.

## Regras de qualidade
Escritas para que a máquina nunca aprove menos do que o agente aprova hoje:
- Uma linha mudada só conta como provada pela máquina quando pelo menos uma quebra nela ficou `killed`, isto é, um teste que passava antes passou a falhar.
- Quebra que estoura o tempo fica `timeout` e não conta como morta. O agente trata.
- Toda quebra `survived` ou `timeout` e toda linha sem quebra precisa aparecer no arquivo de prova, tratada pelo agente: ou com uma quebra manual que deixa um teste vermelho, ou com a explicação de por que a quebra não muda comportamento. O guard confere uma a uma.
- Se os testes não estão verdes antes da primeira quebra, o comando para e não grava resultado.
- O comando só roda sob o `cepa isolate` e numa cópia descartável do repo. Sem `cepa isolate` disponível, recusa e o agente segue no modo manual de hoje.
- Em Java, quebra morta por teste interno numa classe que alcança HTTP fica marcada `inner-only` e não dispensa a quebra do agente contra o teste externo.

## Estado e migração
Arquivos de prova já gravados não mudam. O arquivo novo `docs/proof/<item>.mutants.yaml` só existe para item provado depois da mudança; prova sem ele é julgada como hoje. `schema_version` do arquivo de prova continua 2. Os plugins instalados em `~/.claude/cepa-live` precisam ser reinstalados depois de a mudança entrar. Nos repos WeGo nada muda até o segundo corte.

## Critérios de sucesso

Corte 1 (Python): CS-1 a CS-13, em `tests/test_cepa_mutate.py` (CS-1 a CS-9), `tests/test_proof_mutants_guard.py` (CS-10 e CS-11), `tests/test_proof_mutants_prompts.py` (CS-12) e `tests/test_cepa_metrics_mutation.py` (CS-13). Corte 2 (Java): CS-14 e CS-15, em `tests/test_cepa_mutate_pit.py`. Os testes de comando usam um repo git de mentira com um módulo Python, o teste dele e um item com `base_commit`.

### CS-1: `cepa mutate <item>` quebra as linhas Python mudadas, roda os testes ligados ao arquivo e grava `docs/proof/<item>.mutants.yaml`
**Surface:** cli
**Red test:** em repo de mentira em que o item muda `lib/x.py` (um `if a > b:` e um `return total`) com `tests/test_x.py` cobrindo os dois, o comando sai com código 0 e o arquivo lista pelo menos uma quebra por linha mudada, cada uma com identificador (`M1`, `M2`...), arquivo, linha, operador, texto original, texto quebrado, testes rodados, estado `killed` e segundos. Hoje `cepa` recusa `mutate` como subcomando desconhecido.

### CS-2: Quebra que nenhum teste pega fica `survived`
**Surface:** cli
**Red test:** com o teste de mentira sem afirmação sobre o `return total`, a quebra dessa linha fica `survived` e o resumo do arquivo traz `survived: 1`.

### CS-3: Os operadores são uma lista fechada e só tocam linhas do diff
**Surface:** cli
**Red test:** o arquivo de resultado só traz operadores da lista `negate-condition`, `swap-comparison`, `swap-boolean-operator`, `return-none`, `drop-call`, `swap-constant`; nenhuma quebra cai em linha fora do diff `base_commit..head_commit` nem em arquivo de `tests/`.

### CS-4: O repo de verdade nunca é tocado e a cópia descartável some no fim
**Surface:** cli
**Red test:** depois do comando, `git status --porcelain` do repo só mostra o arquivo de resultado, o commit atual é o mesmo, e `git worktree list` não lista a cópia; o mesmo vale quando o comando é interrompido no meio com SIGINT.

### CS-5: Todo teste roda sob o `cepa isolate`, e sem ele o comando recusa
**Surface:** cli
**Red test:** com um `cepa isolate` de mentira que registra as chamadas, cada rodada de teste aparece no registro; com o `cepa isolate` saindo com código de recusa, `cepa mutate` sai com código diferente de zero, mensagem que cita `cepa isolate`, e não grava resultado.

### CS-6: Testes vermelhos antes da primeira quebra param o comando
**Surface:** cli
**Red test:** com `tests/test_x.py` falhando no commit final do item, o comando sai com código diferente de zero, motivo `baseline-red`, e não grava resultado.

### CS-7: Quebra que estoura o tempo fica `timeout`, não `killed`
**Surface:** cli
**Red test:** com um teste de mentira que entra em laço quando a condição é invertida, a quebra fica `timeout` com o limite usado (o maior entre 30 segundos e 3 vezes a rodada de base), e o resumo não a soma em `killed`.

### CS-8: Linha que o comando não quebra é listada com o motivo
**Surface:** cli
**Red test:** item que muda `lib/x.py`, `hooks/y.sh`, `agents/z.md` e um `lib/w.py` sem teste de nome casado: `not_mutated` lista as linhas de `y.sh` e `z.md` com `unsupported-language`, as de `w.py` com `no-test`, e linha Python sem operador aplicável com `no-operator`.

### CS-9: No máximo 40 quebras, espalhadas pelas linhas antes de repetir linha
**Surface:** cli
**Red test:** item com 60 linhas mudadas quebráveis gera 40 quebras em 40 linhas diferentes, na ordem do diff, e as outras 20 linhas ficam em `not_mutated` com `over-cap`; `--max 10` baixa o teto para 10.

### CS-10: O guard recusa prova `proven` que cita a mutação mecânica sem tratar cada sobrevivente
**Surface:** cli
**Red test:** `build-hex/hooks/proof-verdict-guard.py` recebe a gravação de um arquivo de prova com `verdict: proven` e `technique: mechanical+perturbation`, havendo um `docs/proof/<item>.mutants.yaml` com `M3` em `survived`, `M5` em `timeout` e uma linha em `not_mutated`; sem `M3`, `M5` e a linha citados nos resultados de perturbação do arquivo de prova, sai com código 2 e lista o que falta. Com os três citados, sai com código 0. Hoje o guard não lê esse arquivo.

### CS-11: O guard recusa resultado de mutação que não bate com o item
**Surface:** cli
**Red test:** arquivo de prova que cita a mutação mecânica é recusado com código 2 quando o `.mutants.yaml` não existe, quando o `head_commit` dele difere do `head_commit` da prova, e quando o campo `digest` não confere com o conteúdo (arquivo editado depois de o comando gravar).

### CS-12: O `proof-reviewer` roda `cepa mutate` como primeiro passo e mantém as checagens de hoje
**Surface:** application
**Red test:** `build-hex/agents/proof-reviewer.md` manda rodar `cepa mutate <item>` antes da primeira perturbação manual, diz que quebra `killed` não se refaz, que `survived`, `timeout` e `not_mutated` são tratados um a um com o identificador, e que a recusa do comando leva ao modo manual; as seções da checagem de dublê, do teste externo e do bug vermelho no commit de antes continuam no arquivo. Hoje o arquivo não cita `cepa mutate`.

### CS-13: A telemetria e o `cepa metrics` mostram o que a máquina matou
**Surface:** cli
**Red test:** `cepa mutate` deixa na telemetria um evento `proof_mutation` com item, total de quebras, `killed`, `survived`, `timeout`, linhas sem quebra e segundos; `cepa metrics` sobre um ledger de mentira com dois eventos (10 quebras e 8 mortas, 5 quebras e 5 mortas) mostra `13 ÷ 15 = 87%` de mortas por repo, e `--json` traz os mesmos números. Hoje o evento e a seção não existem.

### CS-14: Em repo Maven com PIT configurado, `cepa mutate` roda o PIT só nas classes mudadas e grava o resultado no mesmo formato
**Surface:** cli
**Red test:** em repo de mentira com um `mvnw` de mentira que grava os argumentos e devolve um `mutations.xml` de fixture, o comando chama o PIT com `targetClasses` igual às classes do diff, filtra as mutações para as linhas mudadas, e o `.mutants.yaml` traz os estados `killed` e `survived` vindos do XML. Em módulo sem PIT no `pom.xml`, as linhas ficam em `not_mutated` com `no-pit`.

### CS-15: Em classe Java que alcança HTTP, quebra morta por teste interno fica `inner-only`
**Surface:** cli
**Red test:** com a classe mudada dentro do módulo que o `build-hex.yaml` marca como `api-rest`, as quebras mortas ficam com `scope: inner-only`, e o guard do CS-10 exige no arquivo de prova uma perturbação externa para essa classe mesmo com todas as quebras mortas.

## Perguntas em aberto
- [x] P1. A mutação vira um comando do `cepa` que roda antes do `proof-reviewer`, quebra as linhas mudadas do item, roda os testes e entrega ao agente a lista de quebras mortas e sobreviventes? Resposta do dono (2026-12-23): sim.
- [x] P2. A primeira versão cobre Python (mutação feita pelo próprio comando) e Java nos módulos em que o `pom.xml` já configura o PIT, deixando shell e prompt em markdown com o agente? Resposta do dono (2026-12-23): sim.
- [x] P3. Quebra morta pelo comando conta como prova e o agente não a refaz, mantida a exceção de hoje: mudança em Java que alcança HTTP continua exigindo do agente a quebra contra o teste externo? Resposta do dono (2026-12-23): sim.
- [x] P4. Para cada quebra o comando roda só os testes ligados ao arquivo (os de nome casado e os que o item mudou), e não a suíte inteira? Resposta do dono (2026-12-23): sim.
- [x] P5. Quem roda o comando é o próprio `proof-reviewer`, como primeiro passo dele, para que a regra de que só ele abre cópia descartável do repo durante o run continue sem exceção? Sim, decidido pelo agente por delegação do dono em 2026-12-23 ("pergunte-me menos e decida mais de forma autônoma", mantendo a qualidade no patamar mais alto); também listado em "Decided without asking".
- [x] P6. O comando faz no máximo 40 quebras por item e lista as linhas mudadas que ficaram sem quebra, que continuam por conta do agente? Sim, decidido pelo agente por delegação do dono em 2026-12-23 ("pergunte-me menos e decida mais de forma autônoma", mantendo a qualidade no patamar mais alto); também listado em "Decided without asking".
- [x] P7. O resultado bruto do comando (cada quebra, o teste rodado, morta ou sobrevivente) fica versionado ao lado do arquivo de prova, em `docs/proof/<item>.mutants.yaml`? Sim, decidido pelo agente por delegação do dono em 2026-12-23 ("pergunte-me menos e decida mais de forma autônoma", mantendo a qualidade no patamar mais alto); também listado em "Decided without asking".
- [x] P8. A construção sai em dois cortes, Python primeiro e Java com PIT depois, com a medida do tempo de prova por item entre um e outro decidindo se o segundo corte segue? Sim, decidido pelo agente por delegação do dono em 2026-12-23 ("pergunte-me menos e decida mais de forma autônoma", mantendo a qualidade no patamar mais alto); também listado em "Decided without asking".

## Decided without asking
- Por delegação do dono em 2026-12-23, as respostas a P5, P6, P7 e P8 são "sim", decididas pelo agente. Vete aqui se discordar.
- O comando é `cepa mutate <item>`, com `--max N` e `--json`. Vete aqui se discordar.
- `timeout` não conta como quebra morta, ao contrário do costume das ferramentas de mutação: fica com o agente. Vete aqui se discordar.
- O guard exige que cada quebra sobrevivente, cada `timeout` e cada linha sem quebra seja citada pelo identificador no arquivo de prova. Vete aqui se discordar.
- O arquivo de resultado leva um `digest` do próprio conteúdo, e o guard recusa arquivo editado depois de gravado. Vete aqui se discordar.
- A cópia descartável é criada e removida pelo próprio comando; nenhum hook de proteção de worktree muda. Vete aqui se discordar.
- O segundo corte (Java com PIT) só entra em fila depois de pelo menos 20 itens provados no cepa com o primeiro corte, com o tempo do `proof-reviewer` por item comparado ao de antes por faixa de tamanho (mediana de 6, 10 e 20 minutos nas faixas de 1 a 20, 21 a 100 e mais de 100 linhas). Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- O ganho não está medido: depende de quanto dos 2 a 3 minutos por quebra é o agente pensando e quanto é o teste rodando. A mutação mecânica só tira a primeira parte.
