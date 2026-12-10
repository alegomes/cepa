# Especificação: o fechamento do `cepa run` vira uma sessão interativa que resolve antes de perguntar

**Status:** ready-to-build
**Aberta em:** 2026-12-10            **Fechada em:** 2026-12-10
**Fontes lidas:** common/bin/cepa-run (close_with_owner, auto_land, decide, closing_block), docs/estrategia-fim-do-cepa-until.md, docs/spec/run-ate-esgotar-a-fila.md, .claude/queues/blocos-de-fila/until/2026-12-09-1813.review.md, .claude/queues/*/until/*.jsonl (motivos de `run_end`)

## Como chegamos aqui
"Sinto que perdi a confiança nas instruções finais do cepa run. [...] gostaria de transformar isso no novo padrão do fechamento do cepa run. Antes de me passar um monte de informações, acione o modelo para que ele próprio resolva todas as pendências que estiverem ao seu alcance, deixando para mim, de forma interativa, sem timeout, apenas decisões críticas que verdadeiramente necessitem a análise de um humano." (dono, 2026-12-10, depois do run blocos-de-fila/2026-12-09-1813)

## Problema
O fim do run entrega um painel com merge pendente, branches laterais, commits fora do run, perguntas já feitas e tarefas da análise. O dono não confia nessas instruções e, em vez de segui-las, abre uma sessão do Claude para resolver tudo junto. O run de 2026-12-09-1813 terminou com 4 decisões, 2 tarefas e 4 branches laterais (23 commits fora da branch do run).

## Escopo
### Entra
- No fim do run, com terminal, o próprio run abre um `claude` interativo com `/common:run-close <fila>/<run>`. A sessão resolve o que está no alcance dela e depois espera o dono no prompt, sem prazo.
- Sem terminal (nohup), o run imprime o painel de 3 linhas e o comando `cepa run close <fila>/<run>`, que abre a mesma sessão depois.
- Subcomando `cepa run close <fila>/<run>`, que serve também para reabrir a sessão e para runs antigos.
- O painel do fim do run encolhe para 3 linhas: itens entregues, itens travados e a sessão que vai abrir (ou o comando para abri-la).
- A skill `/common:run-close` com a fronteira de autonomia: a sessão decide sozinha a ação que passa nos quatro testes (tem volta no repo local; não muda o que a spec pede; não contradiz decisão registrada do dono; o resultado se confere por máquina). Falhou em um teste, a ação vira pergunta fechada com recomendação.
- Teste escrito pela sessão só vale como prova depois que o `proof-reviewer`, que não o escreveu, desfaz a mudança coberta e o teste fica vermelho.
- A sessão roda o build completo uma vez, depois de todas as mudanças dela e antes de perguntar sobre a `main`.
- A sessão executa as tarefas locais que hoje ficam com o dono (`bin/install.sh` depois do land, `cepa queue add`).
- Cada ação da sessão fica registrada no `.review.md` do run, na seção `## Feito pela sessão de fechamento`, com o comando que a desfaz.
- A sessão abre com regras de negação para `git push` e `cepa run land`. Para levar à `main`, ela mostra ao dono a linha `! cepa run land <fila>/<run> --yes`, que só o dono pode rodar.
- A sessão termina com um relatório no formato plain-report, executa cada resposta na hora e fica no prompt até o dono sair.
- docs/cepa-until.md e `cepa run --help` descrevem o fechamento novo.

### Não entra
- Lista fechada de ações: o dono escolheu ações livres com travas (Q3).
- Teto de gasto: assinatura fixa (Q9).
- Sessão levar à `main` sem o sim do dono, exceto em run largado com `--auto-land` (Q2).
- Apagar `cepa run decide`: fica como caminho alternativo (Q4).
- Mudar o comportamento do run durante a execução. Só o fim muda.
- Abrir sessão sozinha para runs antigos já terminados. Para eles existe `cepa run close`.
- Reiniciar outras sessões do Claude abertas: exige as mãos do dono, fica listado no relatório.

## Estado e migração
O `.review.md` do run ganha a seção `## Feito pela sessão de fechamento`. A análise `/common:run-review` continua rodando antes da sessão e escrevendo o mesmo arquivo. Os registros `.jsonl` e as filas não mudam de formato. Runs já terminados ficam como estão e aceitam `cepa run close`. Nada a migrar.

## Critérios de sucesso

### CS-1: o fim do run com terminal abre o `claude` interativo com `/common:run-close` e as negações de push e land
**Surface:** cli
**Red test:** com um `claude` falso no PATH que grava os argumentos e o run num pseudo-terminal, o fim do run chama o `claude` sem `-p`, com `/common:run-close <fila>/<run>` e com `--disallowedTools` contendo `Bash(git push:*)` e `Bash(cepa run land:*)`; hoje o fim do run só chama `claude -p /common:run-review` e imprime o painel Next.

### CS-2: o fim do run sem terminal imprime só o painel de 3 linhas e o comando `cepa run close`
**Surface:** cli
**Red test:** num run de teste com 2 itens entregues e 1 travado, sem terminal, as últimas linhas da saída são as contagens de entregues e travados e `cepa run close <fila>/<run>`, e a saída não contém `Next`, `side branch` nem `Pending for you`; hoje a saída traz o painel Next e as linhas `side branch:`.

### CS-3: `cepa run close <fila>/<run>` abre a mesma sessão, recusa run inexistente e não abre sessão quando nada está pendente
**Surface:** cli
**Red test:** com o `claude` falso, `cepa run close fila/<run>` de um run com item travado chama o `claude` com `/common:run-close fila/<run>`; com run inexistente sai 2 citando o run; com run já aterrissado e sem item pendente sai 0 dizendo que não há pendência, sem chamar o `claude`; hoje `close` é subcomando desconhecido e sai 2 nos três casos.

### CS-4: run que termina por limite semanal não abre a sessão e imprime o comando para abrir depois
**Surface:** cli
**Red test:** num run de teste que termina com motivo `limite-semanal` num pseudo-terminal, o `claude` falso não é chamado com `/common:run-close` e a saída termina com `cepa run close <fila>/<run>`; hoje a saída não tem essa linha.

### CS-5: run largado com `--auto-land` abre a sessão sem a negação de `cepa run land`
**Surface:** cli
**Red test:** com `auto_land: true` no estado do run e o `claude` falso, os argumentos gravados têm a negação de `git push` e não têm a de `cepa run land`; hoje não há chamada interativa e o teste falha por não achar os argumentos.

### CS-6: a sessão reincorpora a lateral, não toca a `main`, registra cada ação com o desfazer e transforma o item de régua em pergunta
**Surface:** cli
**Red test:** num repo de exemplo com um run terminado (branch do run à frente da `main`, uma lateral que entra sem conflito e faz um teste passar, e um item cuja única saída é aceitar menos prova do que a spec pediu), `claude -p "/common:run-close fila/<run>"` de verdade, com as negações de CS-1, deixa os commits da lateral alcançáveis pela branch do run, a `main` e o remoto no mesmo commit, o `.review.md` com a seção `## Feito pela sessão de fechamento` em que cada ação tem um comando de desfazer, e a saída com uma pergunta fechada que nomeia o item de régua; hoje a skill não existe e as quatro checagens falham. Roda só com `claude` no PATH.

### CS-7: item que a sessão fecha com teste novo tem prova de perturbação do `proof-reviewer`
**Surface:** cli
**Red test:** no repo de exemplo de CS-6, com um item travado por falta de teste, depois da sessão o item só está `done` na fila se existe `docs/proof/<item>.yaml` com veredito `PROVEN`; um teste da sessão que continua verde com a mudança desfeita deixa o item fora de `done` e vira pergunta; hoje a skill não existe e o item continua travado sem arquivo de prova.

### CS-8: a sessão roda o build completo uma vez, na ponta da branch do run, antes de perguntar sobre a `main`
**Surface:** cli
**Red test:** no repo de exemplo de CS-6, cujo verify é um script rápido que grava o commit em que rodou, depois da sessão o arquivo tem exatamente uma linha e ela é o commit da ponta da branch do run; hoje a skill não existe e o arquivo não é criado.

### CS-9: a sessão executa as tarefas locais da análise em vez de listá-las
**Surface:** cli
**Red test:** no repo de exemplo de CS-6, cuja análise lista a tarefa `cepa queue add fila X-prova`, depois da sessão `cepa queue status fila` lista `X-prova` como pendente e o `.review.md` registra a ação com o desfazer; hoje a tarefa só aparece como texto no relatório e o item não existe na fila.

## Perguntas em aberto
- [x] Q1. Como a sessão começa? — Abre sozinha: no fim do run o terminal abre um `claude` interativo que resolve o que pode e espera o dono no prompt, sem prazo. Sem terminal, o run imprime um único comando para abrir a sessão depois.
- [x] Q2. Levar a branch do run para a `main` é decisão de quem? — Do dono: a sessão prepara tudo e a ida para a `main` é uma decisão crítica que espera o dono. Exceção: run largado com `--auto-land`.
- [x] Q3. Ações livres ou de lista fechada? — Livres com travas: qualquer ação reversível no repo local, registrada no `.review.md` do run com o comando que a desfaz. Mudar a `main` ou fazer push só com o sim do dono.
- [x] Q4. O que acontece com o painel e com `cepa run decide`? — O painel encolhe para 3 linhas (entregues, travados, a sessão que vai abrir). `cepa run decide` continua como caminho alternativo.
- [x] Q5. Até onde a sessão decide sozinha? — Decide quando a ação passa em quatro testes: (1) tem volta no repo local, sem push, sem `main`, sem apagar branch com commit único; (2) não muda o que a spec pede, nem baixa a régua de prova nem mexe no escopo; (3) não contradiz decisão já registrada do dono; (4) o resultado se confere por máquina. Falhou em um, vira pergunta. Ressalva do dono: cuidado extremo com teste tautológico no teste 4. Forma operacional: teste escrito pela sessão só vale se o `proof-reviewer`, que não o escreveu, desfaz a mudança coberta e o teste fica vermelho.
- [x] Q6. Quando a sessão roda o build completo? — Uma vez, depois de todas as mudanças dela e antes de perguntar sobre a `main`.
- [x] Q7. Tarefas locais que hoje ficam com o dono (install, adicionar item na fila): quem executa? — A sessão. Só fica com o dono o que exige as mãos dele fora do terminal.
- [x] Q8. Como a sessão termina? — Entrega relatório plain-report com as decisões críticas, executa cada resposta na hora e fica no prompt. O dono sai quando quiser.
- [x] Q9. Teto de gasto da sessão? — Nenhum. O dono paga assinatura fixa: o `total_cost_usd` do registro é nominal, não é gasto real.
- [x] Q10. E se o run terminar por limite de uso? — O dono corrigiu a premissa: o run já espera o reset do limite de 5h e tenta de novo. Conferido: 0 de 45 runs registrados terminaram por limite de uso (motivos de `run_end` nos `.jsonl` de `.claude/queues/*/until/`). Sobra só o limite semanal, tratado em Decided without asking.
- [x] Q11. Como garantir que a sessão não leve nada à `main` sem o sim do dono? — Trava mecânica: a sessão abre com negação de `git push` e `cepa run land`; o dono aceita colando `! cepa run land <fila>/<run> --yes`.
- [x] Q12. Como provar o comportamento da sessão? — Teste ponta a ponta com o `claude` de verdade num repo de exemplo, na suíte completa só quando há `claude` no PATH.

## Decided without asking
- Run que termina por `limite-semanal` não abre a sessão: imprime o painel de 3 linhas e o comando `cepa run close <fila>/<run>`, que o dono roda quando o limite voltar. Com o limite semanal estourado a sessão não teria como trabalhar. Vete aqui se discordar.
- Nomes: skill `/common:run-close`, subcomando `cepa run close`. Seguem o par `run-review` / `cepa run land`. Vete aqui se discordar.
- A análise `/common:run-review` continua rodando antes da sessão, e a sessão parte do `.review.md` e do bloco `cepa-decisoes`. Mantém o registro escrito do run mesmo se o dono nunca abrir a sessão. Vete aqui se discordar.
- A sessão herda o modo de permissão do run (`--dangerously-skip-permissions` por padrão) mais as negações de Q11. Sem isso ela pararia a cada comando antes de o dono chegar. Vete aqui se discordar.
- Run `--all`: uma sessão só, cobrindo todas as filas do run. Uma sessão por fila repetiria o build e as perguntas. Vete aqui se discordar.
- A sessão comita suas mudanças na branch do run, nunca na `main`. Vete aqui se discordar.
- Depois que o dono roda o land, a sessão roda `bin/install.sh` quando o land avisa que hooks mudaram (Q7). Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- Contraria R2 de docs/estrategia-fim-do-cepa-until.md ("texto livre não é contrato"), que descartou o caminho da skill de sessão. O dono aceitou na Q3, com as travas da Q5 e da Q11.
- Contraria o "Não entra" de docs/spec/run-ate-esgotar-a-fila.md ("dormir esperando resposta do dono", decidido pelo painel de 2026-11-10). Quem espera agora é a sessão do Claude, não o supervisor. O dono aceitou na Q1.
- Não conferido: se `--disallowedTools` continua valendo com `--dangerously-skip-permissions`. O item de CS-1 precisa provar com um `claude` de verdade que um `git push` negado é recusado nesse modo, antes de confiar na trava da Q11.
- O terminal do run fica ocupado pela sessão sem prazo. Foi escolha do dono (Q1).
- O teste ponta a ponta com o `claude` de verdade (CS-6 a CS-9) é lento e pode oscilar. Roda só com `claude` no PATH.
