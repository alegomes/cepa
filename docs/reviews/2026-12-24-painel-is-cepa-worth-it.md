## Painel de advisors — `docs/strategy-is-cepa-worth-it.md` (área: arquitetura, 7 lentes)

Data: 2026-12-24. Total de achados: 84 (12 por lente: contrarian, fundamentalista, expansionista, outsider, executor, operador-sre, custo-de-manutencao). Cada lente leu o arquivo do disco, isolada das outras. O sintetizador conferiu no disco os fatos marcados com "conferido".

**Vereditos por lente**

- contrarian: "O diagnóstico é honesto, mas a 'medição que decide' não decide a pergunta do dono: o braço B não roda o juiz, a regra pende para o lado já recomendado e nenhum resultado pode derrubar O3."
- fundamentalista: "O diagnóstico respeita a doutrina das travas, mas a recomendação O3 revoga em silêncio o terceiro princípio do README, as decisões 1 e 8 de 2026-10-08, uma invariante do Epic e a regra de admissão do scorecard."
- expansionista: "O O3 está certo, mas o experimento foi desenhado como evento único quando, com um rótulo livre, as branches preservadas e o registro de defeitos permanente, vira o instrumento de medição que o Cepa não tem desde agosto."
- outsider: "Rico em evidência, mas escrito para quem já conhece o Cepa: sem definir o objeto, o núcleo e os termos da regra do experimento, um leitor de fora não reconstrói a recomendação."
- executor: "A direção O3 é executável, mas o experimento não começa segunda-feira: o braço B está sem juiz, quatro medidas não existem por item e por braço, o par colide com a fila, e não há dono, estimativa nem calendário."
- operador-sre: "O3 é operável, o experimento que o decide não é: o registro de eventos não distingue item nem braço, falha em silêncio, os braços colidem no mesmo arquivo de prova e nenhuma remoção tem caminho de volta."
- custo-de-manutencao: "O3 aponta na direção certa, mas como está escrito não reduz a carga: mantém nove componentes sem meta de tamanho, congela em vez de apagar e gasta o experimento rigoroso na hierarquia (2% dos commits) enquanto runner e fila (51%) ficam sem regra."

### Legenda

Termos do documento revisado: **O3** é o caminho "encolher o Cepa até a verificação e mover a orquestração para o nativo". **Braço A** é o pipeline `build-hex` de hoje. **Braço B** é a sessão única só com o plugin `common`. **Juiz** é o par `proof-reviewer` e `completion-auditor`. **P1-4** é o item do `BACKLOG.md` "não existe modo de saber se uma mudança no harness melhorou alguma coisa". **8.1, 8.2, 8.3** são as três perguntas da seção 8 (hierarquia contra sessão única; quais agentes de verificação pagam o custo; workflow nativo no lugar do laço do `cepa run`).

| código | lente | achado em uma frase |
|---|---|---|
| CR1 | contrarian | O braço B "só com `common`" não tem o juiz, porque o `proof-reviewer` mora em `build-hex`. |
| CR2 | contrarian | Nenhum resultado possível do experimento derruba O3: as três linhas da regra só decidem a hierarquia. |
| CR3 | contrarian | O experimento detalhado testa a hierarquia (2% dos commits) e deixa o runner (28%) com duas linhas e nenhuma regra. |
| CR4 | contrarian | A regra trata "não detectei diferença" como "são equivalentes", e o empate cai sempre para o lado já recomendado. |
| CR5 | contrarian | Falta medir quanto o mesmo braço discorda de si mesmo em duas execuções do mesmo item. |
| CR6 | contrarian | A contagem de defeitos em 30 dias não compara braços, porque B só aterrissa quando A falhou. |
| CR7 | contrarian | O gate é juiz e também aquilo que o braço A foi ajustado por meses a satisfazer. |
| CR8 | contrarian | O "encolhimento" mantém nove componentes, entre eles a fila (23% dos commits), sem meta numérica. |
| CR9 | contrarian | Falta o caminho intermediário "Claude Code nativo mais só o gate de prova". |
| CR10 | contrarian | As 51 recusas do hook são lidas como inflação do revisor sem auditoria de falso positivo. |
| CR11 | contrarian | A medição exige construir harness novo no componente que O3 manda congelar. |
| CR12 | contrarian | O custo real do experimento é a atenção do dono, e ela não entra na conta. |
| FU1 | fundamentalista | A regra de admissão do scorecard de 2026-10-08 não foi aplicada às três peças novas nem às medidas do experimento. |
| FU3 | fundamentalista | O3 inverte a ordem aprovada em 2026-10-08 (scorecard, Epic, condutor, depois poda) sem dizer que revoga. |
| FU4 | fundamentalista | O Epic declara invariante que os runs desatendidos seguem funcionando, e 8.3 troca o laço sem dizer o que acontece com essa prova. |
| FU5 | fundamentalista | O braço B abre construção sem o teste vermelho escrito por quem não implementa. |
| FU6 | fundamentalista | O braço B perde a trava de escrita por agente e isso só aparece como objeção, não na regra. |
| FU7 | fundamentalista | "Apagar o maestro" contradiz a decisão 1 de 2026-10-08, que manda extrair dele o fork e o merge train. |
| FU9 | fundamentalista | O P1-4 já tem desenho em `tests/eval/` (tarefas resolvidas refeitas em worktree limpa, sem tocar em trabalho vivo), e o documento desenha outro. |
| FU10 | fundamentalista | A topologia `build-solo` some da comparação e da tabela de destinos. |
| EX1 | expansionista | As três peças do experimento são o instrumento que o P1-4 pede, se o rótulo for livre e o script comparar quaisquer dois rótulos. |
| EX2 | expansionista | F11 está errado: o gate de prova já roda fora de Java, e o próprio repo Cepa tem 472 arquivos de prova. |
| EX3 | expansionista | Guardar as branches do braço que perde entrega de graça o material de 8.2, 8.4 e o corpus de replay. |
| EX4 | expansionista | O registro de defeitos escapados deveria entrar no fluxo normal de bug, não só nos 30 itens. |
| EX5 | expansionista | Conferir o `claude plugin eval` vem antes de construir as três peças, não depois. |
| EX7 | expansionista | Publicar a regra antes de rodar faz do resultado um experimento pré-registrado. |
| EX8 | expansionista | A chamada de Miami fecha em 2027-02-01 e o experimento completo não chega a tempo. |
| EX9 | expansionista | A fila com motivos e as perguntas fechadas precisam virar contrato de arquivo antes de 8.3 trocar o laço. |
| OU1 | outsider | O documento nunca diz em uma frase o que é o Cepa, quem é o dono e o que é o produto do cliente. |
| OU3 | outsider | "Núcleo", "os gates" e "três ou quatro gates" designam conjuntos diferentes em cada seção. |
| OU4 | outsider | A frase 2 da resposta curta diz "maior parte" e a tabela dá 28% ao runner e 2% às topologias. |
| OU5 | outsider | A regra de decisão tem termos ambíguos e limiares (6 itens, 70%) sem a conta que os produz. |
| OU11 | outsider | As perguntas 8.2 e 8.3 não têm medida nem regra de decisão. |
| OU12 | outsider | O custo e o prazo de aceitar a recomendação não estão escritos. |
| EC1 | executor | Mesmo achado de CR1, mais: com `build-hex` instalado o braço B herda as travas de pasta por agente. |
| EC2 | executor | "Tudo já existe no log" é falso: `token_usage`, `build_result` e `gate_block` não têm item, e nenhum evento tem braço. |
| EC3 | executor | Construir o item duas vezes colide com a reserva da fila, o arquivo de prova e o nome da branch. |
| EC4 | executor | "A entrega nunca espera" não se sustenta: o item seguinte só parte depois dos dois braços do anterior. |
| EC5 | executor | As três peças não têm dono, estimativa nem ordem, e tocam o `cepa run` congelado. |
| EC6 | executor | A regra não diz como contar `needs-human` (23% dos desfechos) nem o caso "qualidade igual, custo entre 70% e 100%". |
| EC8 | executor | Não há calendário, e o congelamento de recursos fica sem prazo de saída. |
| EC9 | executor | 8.2 é a única que começa segunda, mas a pré-condição dela não foi conferida. |
| EC12 | executor | `build-solo` já existe e o `queue-run` já despacha por `.claude/topology`. |
| SR1 | operador-sre | O registro de eventos não separa item nem braço, e dois worktrees do mesmo repo viram o mesmo valor. |
| SR2 | operador-sre | Os dois braços escrevem o mesmo `docs/proof/<item>.yaml` e o mesmo evento de veredito. |
| SR3 | operador-sre | A telemetria falha em silêncio: hook parado aparece como zero bloqueios, isto é, como braço melhor. |
| SR4 | operador-sre | Falha de infraestrutura (cota, Docker, sessão morta) conta como derrota do braço. |
| SR5 | operador-sre | A decisão de aposentar a hierarquia sai antes do dado de 30 dias e sem caminho de volta. |
| SR8 | operador-sre | Nenhuma versão (plugin, Claude Code, modelo) é congelada nem registrada por item durante o mês. |
| SR9 | operador-sre | 8.3 troca o runner sem lista dos modos de falha que ele cobre hoje. |
| SR11 | operador-sre | 8.2 depende de "qual agente apontou a falha primeiro", dado que o evento não guarda. |
| SR12 | operador-sre | O estado depois de O3 não tem número semanal nem limiar que dispare ação. |
| CM1 | custo-de-manutencao | O experimento caro mede o componente barato de manter; runner e fila (611 + 505 de 2.197 commits) ficam sem regra. |
| CM2 | custo-de-manutencao | O braço B já existe como `build-solo` e o documento manda construir outro caminho. |
| CM3 | custo-de-manutencao | O "núcleo" está espalhado por três plugins e a extração não foi custeada. |
| CM4 | custo-de-manutencao | A lista "manter" tem nove componentes e nenhuma meta de tamanho nem data de conferência. |
| CM5 | custo-de-manutencao | Congelar não reduz carga: o `maestro` está congelado há onze semanas e continua no repo e no README. |
| CM6 | custo-de-manutencao | Só um dos três desfechos da regra reduz o harness; nos outros dois ele fica igual ou maior. |
| CM7 | custo-de-manutencao | As peças do experimento nascem sem data de remoção e viram infraestrutura. |
| CM11 | custo-de-manutencao | O documento diz que toda premissa vence a cada modelo e desenha uma medição avulsa, sem escolher entre bancada permanente e decisão que envelhece. |
| CM12 | custo-de-manutencao | Publicar artigo e palestra soma atenção ao harness, o problema que o documento aponta. |

### Convergências

1. **O braço B não roda como escrito** (CR1, EC1, CM3, três lentes, duas com severidade crítica). Trecho: seção 8.1, "only the `common` plugin active". Conferido: `build-hex/agents/proof-reviewer.md` e `build-hex/hooks/proof-verdict-guard.py`; em `common/agents/` só há `completion-auditor` e `ui-proof-reviewer`.
2. **A instrumentação que o experimento supõe não existe** (SR1, EC2, SR2, EC3, duas lentes, uma crítica). Trecho: "All of it already exists in the event log". Conferido nas amostras de evento lidas nesta sessão: `build_result` tem `repo`, `status`, `kind`; `token_usage` tem sessão e não tem item; `proof_verdict` tem `card` e não tem braço.
3. **O rigor foi gasto no alvo menor** (CR3, CM1, OU4, OU11, EC10 do executor sobre 8.3 ser "uma frase", quatro lentes, uma crítica). A hierarquia recebeu 38 de 2.197 commits (2%); runner e fila, 611 e 505. A pergunta sobre o runner não tem tamanho, medida nem regra.
4. **A regra de decisão é ambígua e pende para a recomendação** (CR4, CR5, OU5, EC6, quatro lentes). `needs-human` não tem tratamento, os limiares não têm conta, e ausência de sinal vira equivalência.
5. **A contagem de defeitos em 30 dias não compara braços** (CR6, SR6 do operador-sre, EC7 do executor, OU7 do outsider, quatro lentes). B só chega à produção nos itens em que A falhou.
6. **`build-solo` já é um braço B pronto e foi ignorado** (CM2, EC12, FU10, três lentes). Conferido: o plugin existe e `.claude/topology` deste repo aponta para ele.
7. **O3 não encolhe como promete** (CR8, CM4, CM5, CM6, OU3, três lentes). Nove componentes na lista de manter, nenhuma meta numérica, congelar no lugar de apagar.
8. **O experimento constrói harness no componente congelado, sem dono nem prazo** (CR11, EC5, EC8, OU12, CM7, quatro lentes).
9. **"A entrega nunca espera" e "até 19% de tokens" subestimam o custo** (EC4, CR12, OU12, três lentes). O custo que pesa é tempo de relógio do cliente e atenção do dono.
10. **A pergunta 8.2 depende de um dado que o log não guarda** (SR11, EC9, duas lentes).
11. **O braço B remove duas garantias sem declarar** (FU5, FU6, e SR10 do operador-sre sobre a medida "bloqueios de hook" ser zero em B por construção, duas lentes).
12. **O documento revoga decisões anteriores do dono sem nomeá-las** (FU1, FU3, FU4, FU7, uma lente, uma crítica). Não é convergência entre lentes; entra aqui pela severidade.
13. **F11 está errado** (EX2, uma lente). Conferido: `docs/proof/` deste repo, que é Python, tem 472 arquivos, 364 deles citando "Python".

### DISCORDÂNCIAS NOMEADAS

- **D1. Onde o experimento roda: na fila viva do cliente ou fora dela.** **O documento diz fila viva**, com cada item construído duas vezes. **O executor e o operador-sre dizem que isso colide** com a reserva da fila, o arquivo de prova, a cota e a ordem de entrega (EC3, EC4, SR2). **O fundamentalista diz que o P1-4 já decidiu o contrário** (FU9): tarefas já resolvidas, refeitas em worktree limpa, sem tocar em trabalho vivo. **O contrarian lembra que o braço A foi ajustado contra o juiz** (CR7), o que vale nos dois desenhos.
  - **O que decide entre elas:** se o custo por item dos itens já entregues é recuperável. Conferi que os registros recentes de `cepa run` gravam `session_id` no fim de cada item (`common/bin/_run_digest.py`, linha 401), e `token_usage` tem sessão. Recomendação do sintetizador: refazer fora da fila. Tomar 30 itens já entregues pelo braço A em runs recentes, com o commit de partida, a especificação e o veredito que tiveram, e reconstruir só o outro braço em worktree descartável. Isso elimina EC3, EC4, SR2 e CR12 de uma vez e segue o desenho do P1-4.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: o experimento sai da fila viva do cliente e reconstrói 30 itens já entregues em worktree descartável.

- **D2. O que é o braço B.** **O documento diz sessão única só com `common`.** **O custo-de-manutencao e o executor dizem `build-solo`** (CM2, EC12): já existe, o `queue-run` já despacha para ele, nenhuma peça nova. **O fundamentalista exige que B mantenha o teste vermelho de entrada e a trava por agente, ou que a perda conste na regra** (FU5, FU6). **O contrarian quer o braço que responde à pergunta do dono: nativo mais só o gate de prova** (CR9, CR2).
  - **O que decide entre elas:** qual pergunta o dono quer respondida primeiro. "A hierarquia de líderes compensa?" pede `build-solo`. "O Cepa compensa?" pede o braço de CR9. Recomendação do sintetizador: se D1 for "fora da fila", rodar os dois, porque cada braço extra custa só 30 reconstruções sem efeito na entrega; `build-solo` primeiro, por não exigir construção. A perda da trava por agente entra na regra como medida: testes editados depois de escritos, por braço.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: `build-solo` é o braço enxuto e entra um terceiro braço, Claude Code nativo só com o gate de prova; testes editados depois de escritos viram medida por braço.

- **D3. O que medir primeiro: a hierarquia ou o runner.** **O documento detalha a hierarquia.** **O contrarian e o custo-de-manutencao dizem que é o alvo errado** (CR3, CM1): a carga medida está no runner e na fila. **O operador-sre diz que trocar o runner sem a lista dos modos de falha que ele cobre é perigoso** (SR9), e **o fundamentalista que há uma invariante do Epic no caminho** (FU4). **O expansionista diz para separar antes a fila e as perguntas fechadas como contrato de arquivo** (EX9).
  - **O que decide entre elas:** qual custo o dono quer baixar. O achado F7 do documento (um quarto a um terço da atenção no Cepa) aponta para o runner, não para tokens. Recomendação do sintetizador: inverter a ordem. Primeiro um censo das 12.450 linhas do `cepa run` (quantas servem aos gates e à aterrissagem, quantas ao laço), que não constrói nada e responde à primeira objeção da seção 9. A comparação com workflow nativo só depois, com regra escrita. A hierarquia fica em segundo, pelo caminho barato de D1 e D2.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: a ordem inverte. Primeiro o censo das linhas do `cepa run`, depois a comparação com workflow nativo com regra escrita; a hierarquia fica em segundo.

- **D4. Instrumento descartável ou permanente.** **O expansionista diz permanente e genérico** (EX1, EX3, EX4): rótulo livre, branches guardadas, registro de defeitos no fluxo normal de bug; é o que o P1-4 pede desde agosto. **O custo-de-manutencao diz que peça sem data de remoção vira infraestrutura** (CM7) e exige escolher entre bancada permanente e medição avulsa (CM11). **O contrarian diz que qualquer peça nova contradiz o congelamento** (CR11).
  - **O que decide entre elas:** se a medição será repetida a cada troca de modelo. O documento afirma que sim (seção 9, terceira objeção). Recomendação do sintetizador: permanente, mas no lugar que já existe (`tests/eval/`), e depois de conferir se o `claude plugin eval` já faz parte do trabalho (EX5). O registro de defeito escapado entra no fluxo de bug como um campo, não como processo novo.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: a medição é instrumento permanente em `tests/eval/`, depois de conferir o `claude plugin eval`; o defeito escapado entra no fluxo de bug como um campo.

- **D5. Encolher é congelar ou apagar, e com que meta.** **O custo-de-manutencao diz apagar, com número e data** (CM4, CM5, CM6). **O operador-sre diz desativar com caminho de volta e limiar de reativação** (SR5, SR12). **O fundamentalista diz que apagar o `maestro` e podar antes do condutor revogam as decisões 1 e 8 de 2026-10-08** (FU3, FU7), e que a revogação tem de ser escrita.
  - **O que decide entre elas:** se o dono revoga essas duas decisões. Recomendação do sintetizador: revogar por escrito no documento, apagar o que está congelado há mais de oito semanas usando a tag de repositório como caminho de volta (tags decididas em 2026-11-12), e fixar dois números com data: fração de sessões no repo cepa e linhas do `cepa run`.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: as decisões 1 e 8 de 2026-10-08 ficam revogadas por escrito, o `maestro` é apagado com a tag do repositório como caminho de volta, e ficam duas metas com data (fração de sessões no repo cepa e linhas do `cepa run`).

- **D6. Publicar agora ou depois.** **O expansionista diz agora** (EX7, EX8): o artigo com a regra pré-registrada e a proposta de palestra antes de 2027-02-01. **O custo-de-manutencao diz que publicar soma atenção ao harness** (CM12). **O contrarian diz que o número central de um dos artigos não foi auditado** (CR10): quantas das 51 recusas são rigidez do hook.
  - **O que decide entre elas:** o resultado de uma auditoria à mão de uma amostra das 51 recusas, e se o dono aceita compromisso externo com prazo. Recomendação do sintetizador: auditar primeiro (leitura, sem construir nada). Se a amostra confirmar, um artigo só. A palestra é preferência do dono e não tem recomendação técnica.
  - **Decisão do dono:** 2026-12-24, sim à recomendação: auditar à mão as 51 recusas do hook antes de qualquer artigo; a palestra fica sem decisão.

### Propostas consolidadas priorizadas

1. **Corrigir os fatos errados do documento** (convergências 1, 2, 13): o juiz mora em `build-hex`; a telemetria não separa item nem braço; o gate de prova não é só Java. Não depende de discordância.
2. **Trocar o desenho de 8.1 para reconstrução fora da fila** (convergências 2, 5, 9; EC3, EC4, SR2). Condicional a D1.
3. **Usar `build-solo` como braço B e decidir se entra o braço "nativo mais só o gate"** (convergência 6; CR2, CR9). Condicional a D2.
4. **Reescrever a regra de decisão** (convergência 4): definir "discordar" para os três vereditos, tratar `needs-human`, dar a conta dos limiares, declarar a margem de equivalência, medir antes o ruído de repetição com o mesmo braço rodado duas vezes em 5 itens (CR5), e criar a classe "par inválido, refazer" para falha de infraestrutura (SR4).
5. **Dar à pergunta do runner tamanho, medida e regra, e começar pelo censo das 12.450 linhas** (convergência 3; SR9, EX9, FU4). Condicional a D3.
6. **Nomear cada decisão anterior que O3 revoga** (convergência 12): regra de admissão do scorecard, ordem de 2026-10-08, invariante do run desatendido no Epic, destino do `maestro`. Condicional a D5 quanto ao `maestro`.
7. **Dar a O3 meta numérica, data e caminho de volta** (convergência 7; SR5, SR12). Condicional a D5.
8. **Conferir o `claude plugin eval` e o desenho do P1-4 antes de construir qualquer peça** (EX5, FU9). Condicional a D4.
9. **Conferir se os 224 itens devolvidos guardam qual agente apontou a falha** antes de chamar 8.2 de barata (convergência 10).
10. **Registrar por item a versão do plugin, do Claude Code e do modelo, e checar por item que a telemetria emitiu** (SR8, SR3).
11. **Auditar à mão uma amostra das 51 recusas do hook** antes de citar o número fora do repo (CR10). Condicional a D6 quanto à publicação.
12. **Abrir o documento com uma frase que diga o que é o Cepa, e definir "núcleo" uma vez** (OU1, OU3); corrigir a frase 2 da resposta curta (OU4); dar numerador e denominador aos percentuais de tokens (FU11 do fundamentalista, OU8 do outsider).
13. **Escrever custo e prazo de aceitar a recomendação** (convergência 8; EC8, OU12).
