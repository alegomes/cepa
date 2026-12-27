# Especificação: prova proporcional ao risco do item

**Status:** ready-to-build
**Aberta em:** 2026-12-23            **Fechada em:** 2026-12-23
**Fontes lidas:** docs/discovery/delivery-time/diagnosis-and-improvements.md, build-hex/agents/proof-reviewer.md, build-hex/hooks/proof-verdict-guard.py, common/commands/queue-run.md (linhas 336-421), docs/spec/unproven-reasons-reach-the-builder.md, docs/proof/*.yaml (171 arquivos revisados de 2026-11-23 em diante), `cepa run times <run> --json` dos 25 runs mais recentes do repo cepa

## Como chegamos aqui
Em 2026-12-23 o dono perguntou: "No escopo do Cepa, o que você é capaz de me propor como estratégia para redução do tempo de entrega itens de trabalho?". Da lista que saiu (M1 a M15 em docs/discovery/delivery-time/diagnosis-and-improvements.md) ele decidiu especificar todas, e a M2 (prova proporcional ao risco) é a terceira.

## Problema
O `proof-reviewer` (o agente que quebra cada linha mudada e exige que um teste fique vermelho) custa quase o mesmo que construir o item: 296 min contra 282 min do `pair-dev` no run `cepa/2026-12-21-1820`. Ele aplica o mesmo rito a um item de 5 linhas e a um de 300.

### O que a leitura mostrou (2026-12-23)
- Medida sobre 87 itens dos 25 runs mais recentes do repo cepa que têm arquivo de prova com `base_commit` e `head_commit`. "Linhas" são linhas somadas e removidas em código ou em prompt (`.md` de `agents/`, `skills/`, `commands/`), fora `tests/` e `docs/`.

| Linhas mudadas | Itens | Minutos de prova | Parte do total | Mediana por item |
|---|---|---|---|---|
| 0 | 5 | 129 | 129 ÷ 1867 = 7% | 16 min |
| 1 a 20 | 19 | 204 | 204 ÷ 1867 = 11% | 6 min |
| 21 a 100 | 33 | 508 | 508 ÷ 1867 = 27% | 10 min |
| mais de 100 | 30 | 1026 | 1026 ÷ 1867 = 55% | 20 min |

- Teto do ganho desta melhoria: os itens de até 20 linhas são 24 de 87 (28%) e levam 333 de 1867 minutos de prova (18%). Mesmo zerando a prova deles, a prova total cai 18%. A maior parte do tempo (55%) está nos itens de mais de 100 linhas, que esta melhoria não toca; quem ataca esses é a M3 (mutação mecânica antes do agente).
- Os 5 itens com zero linha de código ou prompt levaram 16 min de prova na mediana, mais que os de 1 a 20 linhas. São o caso mais claro de rito sem objeto.
- A mesma medida nos repos WeGo (pedida pelo dono em 2026-12-23): 120 itens, sendo 96 do wego-faturamento-backend, 21 do wego-digitacao-backend e 3 do wego-assinatura-backend. "Linhas" são as de fora de `src/test/`, de `docs/` e de `.md`. Os outros repos WeGo com fila (acessos-backend, digitacao-demo, product) não têm item com tempo de prova e arquivo de prova casados.

| Linhas mudadas | Itens | Minutos de prova | Parte do total | Mediana por item |
|---|---|---|---|---|
| 0 | 12 | 154 | 154 ÷ 4175 = 4% | 7 min |
| 1 a 20 | 8 | 28 | 28 ÷ 4175 = 1% | 3 min |
| 21 a 100 | 25 | 399 | 399 ÷ 4175 = 10% | 12 min |
| mais de 100 | 75 | 3594 | 3594 ÷ 4175 = 86% | 30 min |

- Teto do ganho nos repos WeGo: itens de até 20 linhas são 20 de 120 (17%) e levam 182 de 4175 minutos de prova (4%). Lá o item típico é grande: 75 de 120 (63%) passam de 100 linhas e concentram 86% do tempo de prova.
- O diff `base_commit..head_commit` pode incluir commits de outro item quando o `base_commit` é antigo; a tabela é uma aproximação.
- Hoje não há nenhum nível de prova: o agente recebe o diff inteiro e decide sozinho quantas perturbações faz. O arquivo de prova não diz o tamanho do diff.

## Revisão de 2026-12-23
O dono disse que vinha respondendo "sim" sem acompanhar o raciocínio e pediu que as decisões fossem conferidas contra a qualidade e a robustez já conquistadas. A prova leve saiu desta especificação:
- Ela trocava uma quebra por linha por uma quebra por trecho, em itens de até 20 linhas. Um trecho com três condições ficaria com duas sem prova. É rebaixar a prova.
- O que ela renderia é pouco: os itens de 1 a 20 linhas levam 11% do tempo de prova no cepa (204 ÷ 1867) e 1% nos repos WeGo (28 ÷ 4175).
- A mutação mecânica (docs/spec/mechanical-mutation-before-the-agent.md) barateia a prova desses mesmos itens sem cortar nenhuma quebra.

Fica só a dispensa do item que não tem o que provar, e mais estreita do que estava: só arquivo `.md` fora de prompt dispensa. Arquivo de `.claude/` e arquivo que não é `.md` dentro de `docs/` (por exemplo `docs/ui-proof.yaml`) contam como código, porque configuram comportamento. As respostas P3, P4 e P5 e as decisões sobre prova leve, `always-full.txt`, item só de teste e L2/L4 em "Decided without asking" perdem o objeto.

## Escopo
### Entra
- Um comando decide se o item tem algo a provar; o agente não decide (P1).
- Item cujo diff só mexe em `.md` que não é prompt fecha sem `proof-reviewer`: o comando grava o arquivo de prova com `proof_level: none` e o guard confere o diff (P2).
- Todo outro item recebe a prova completa de hoje, inclusive o que só mexe em teste.
### Não entra
- Prova leve por tamanho de diff: saiu na revisão de 2026-12-23.
- Prova de interface (`ui-proof-reviewer`).
- Reclassificar os arquivos de prova já gravados.
- Pular `pair-reviewer` ou `completion-auditor` em item pequeno: é a M4.

## Estado e migração
Arquivos de prova já gravados não mudam e não ganham o campo novo; arquivo sem `proof_level` é lido como prova completa. `schema_version` continua 2. Eventos `proof_verdict` antigos da telemetria não têm o campo `level` e o `cepa metrics` os conta como `unrecorded`. Os plugins instalados em `~/.claude/cepa-live` precisam ser reinstalados depois de a mudança entrar.

## Critérios de sucesso

Os testes ficam em `tests/test_proof_level.py` (CS-1 a CS-6), `tests/test_proof_level_guard.py` (CS-7 e CS-8), `tests/test_proof_level_prompts.py` (CS-9) e `tests/test_cepa_metrics_proof_levels.py` (CS-10). Os de comando usam um repo git de mentira com `base_commit` gravado no item.

### CS-1: `cepa queue proof-level <item>` responde `none` para item cujo diff só mexe em `.md` que não é prompt
**Surface:** cli
**Red test:** em repo de mentira com um commit que só muda `docs/x.md` e `README.md`, o comando imprime `none`. Hoje `cepa queue` recusa `proof-level` como subcomando desconhecido.

### CS-2: Qualquer linha fora de `.md` dá `full`, inclusive em `tests/`, `.claude/` e `docs/`
**Surface:** cli
**Red test:** quatro diffs de uma linha, cada um somado a uma mudança em `docs/x.md`: em `common/lib/x.py`, em `tests/test_x.py`, em `.claude/quick-check` e em `docs/ui-proof.yaml`. Os quatro dão `full`, com o arquivo citado no motivo.

### CS-3: `.md` de prompt dá `full`: os de `agents/`, `skills/` e `commands/`, e `CLAUDE.md`
**Surface:** cli
**Red test:** diff de uma linha em `build-solo/agents/pair-dev.md` dá `full`; o mesmo vale para `common/skills/x/SKILL.md`, `common/commands/y.md` e `CLAUDE.md`.

### CS-4: Sem `base_commit` do item, com commit que o git não acha ou com diff vazio, dá `full` e diz por quê
**Surface:** cli
**Red test:** item sem `base_commit` gravado dá `full` com o motivo `no-base-commit`; item com `base_commit` igual ao commit final dá `full` com o motivo `empty-diff`. Código de saída zero nos dois.

### CS-5: `--json` devolve nível, motivo e os arquivos do diff
**Surface:** cli
**Red test:** `cepa queue proof-level <item> --json` no cenário do CS-1 devolve `{"level": "none", "reason": "markdown-only", "files": ["README.md", "docs/x.md"]}`.

### CS-6: `--write` grava o arquivo de prova só quando o nível é `none`
**Surface:** cli
**Red test:** no cenário do CS-1, `cepa queue proof-level <item> --write` cria `docs/proof/<item>.yaml` com `verdict: proven`, `proof_level: none`, `base_commit`, `head_commit` e a lista de arquivos; no cenário do CS-2 o mesmo comando sai com código diferente de zero e não cria o arquivo.

### CS-7: O guard recusa arquivo de prova `proven` com `proof_level: none` quando o diff tem algo a provar
**Surface:** cli
**Red test:** `build-hex/hooks/proof-verdict-guard.py` recebe pela entrada padrão a gravação de um arquivo com `verdict: proven` e `proof_level: none` num repo cujo diff `base_commit..head_commit` inclui `common/lib/x.py`; sai com código 2 e a mensagem cita o arquivo. Sem conseguir calcular o diff (commit ausente), também recusa. Hoje o campo é ignorado e a gravação passa.

### CS-8: Arquivo de prova sem `proof_level`, ou com `full`, segue julgado como hoje; valor desconhecido é recusado
**Surface:** cli
**Red test:** um arquivo com `proof_level: banana` é recusado com código 2 e a mensagem cita os dois valores aceitos, `none` e `full`. Os arquivos de fixture que o guard aceita e recusa hoje continuam com o mesmo resultado.

### CS-9: Os comandos que chamam a prova rodam `cepa queue proof-level` antes e só dispensam o `proof-reviewer` no nível `none`
**Surface:** application
**Red test:** `common/commands/queue-run.md`, `board-flow/commands/prove.md` e `board-flow/commands/prove-drain.md` trazem o passo com `cepa queue proof-level <item> --write` antes da chamada ao `proof-reviewer` e a frase que dispensa o agente só no nível `none`; `build-hex/agents/proof-reviewer.md` cita o comando e os dois valores. Hoje nenhum dos quatro cita o comando.

### CS-10: O evento `proof_verdict` leva o nível e o `cepa metrics` mostra quantas provas foram dispensadas
**Surface:** cli
**Red test:** a gravação de um arquivo de prova com `proof_level: none` deixa na telemetria um evento `proof_verdict` com `level: none`; `cepa metrics` sobre um ledger de mentira com 2 eventos `none`, 1 `full` e 1 sem o campo mostra `none 2`, `full 1`, `unrecorded 1`, e `--json` traz os mesmos números. Hoje o evento não tem o campo e a seção não existe.

## Perguntas em aberto
- [x] P1. Quem decide o nível de prova do item é um comando (conta as linhas do diff e classifica), e não o agente? Resposta do dono (2026-12-23): sim.
- [x] P2. Item sem nenhuma linha de código nem de prompt mudada (só `docs/` ou só texto) fecha sem chamar o `proof-reviewer`: o comando grava o arquivo de prova com o nível `none` e o guard confere o diff antes de aceitar? Resposta do dono (2026-12-23): sim.
- [x] P3. A prova leve vale para item de até 20 linhas de código ou prompt, e nunca para item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/`, que fica sempre com a prova completa? Resposta do dono (2026-12-23): sim, e pediu a mesma medida nos repos WeGo, que entrou em "O que a leitura mostrou".
- [x] P4. Os caminhos que ficam sempre com a prova completa vêm de um arquivo do repo (`.claude/proof-always-full`, um padrão de caminho por linha), com `hooks/` e `bin/` de plugin no do cepa, e repo sem o arquivo decide só pelo tamanho? Resposta do dono (2026-12-23): sim. O arquivo fica em `docs/proof/always-full.txt` e não em `.claude/`, ver "Decided without asking".
- [x] P5. A prova leve é: uma perturbação por trecho mudado (em vez de uma por linha), na superfície mais externa que o trecho alcança, sem o nível de cobertura (L2) e sem o de entrada adversária (L4)? Resposta do dono (2026-12-23): sim.
- [x] P6. Com o teto medido (18% no cepa, 4% nos repos WeGo), a próxima a especificar passa a ser a M3 (mutação mecânica antes do agente), que ataca os itens de mais de 100 linhas? Resposta do dono (2026-12-23): sim.

## Decided without asking
- Na revisão de 2026-12-23, por delegação do dono ("pergunte-me menos e decida mais", mantendo a qualidade no patamar mais alto): a prova leve sai, e a dispensa vale só para diff feito inteiro de `.md` que não é prompt. Vete aqui se discordar.
- O comando é `cepa queue proof-level <item>`, com `--json` e `--write`: `cepa prove` já é outro comando (prova a coluna Review do Jira) e o `cepa queue` já é quem lê o item e o `base_commit` dele. Vete aqui se discordar. · mantida em 2026-12-23
- O arquivo dos caminhos sempre com prova completa fica em `docs/proof/always-full.txt`, e não em `.claude/`: nos repos WeGo o `.gitignore` ignora `.claude/*`, e `docs/proof/` já é versionado. Vete aqui se discordar. · mantida em 2026-12-23
- Item que só mexe em teste recebe a prova leve, não a dispensa: um teste enfraquecido sem mudança de código é justamente o que a prova existe para pegar. Vete aqui se discordar. · mantida em 2026-12-23
- "Linha mudada" é linha somada mais linha removida do diff `base_commit..head_commit`, contando só código e prompt (`.md` de `agents/`, `skills/`, `commands/`). Vete aqui se discordar. · mantida em 2026-12-23
- Os campos novos do arquivo de prova chamam `proof_level` (`none`, `light`, `full`) e `changed_lines`; arquivo sem `proof_level` vale como `full`. Vete aqui se discordar. · mantida em 2026-12-23
- Na prova leve os níveis L2 e L4 ficam gravados como `n/a` com o motivo `proof_level: light`, sem criar status novo no vocabulário fechado de status. Vete aqui se discordar. · mantida em 2026-12-23
- Em item de bug, a prova leve mantém a checagem de que o teste de regressão fica vermelho no `base_commit`. Vete aqui se discordar. · mantida em 2026-12-23
- O guard recalcula o nível a partir do diff e recusa o arquivo `proven` que declara nível menor; nível maior que o do diff é aceito. Vete aqui se discordar. · mantida em 2026-12-23
- Construção do CS-1 (2026-12-26): `.md` só conta como texto comum em `docs/`, na raiz do repo ou com o nome `README.md`; fora disso conta como prompt, assim como `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md`, `GEMINI.md` e `*-topology.md` em qualquer lugar. A lista de pastas do CS-3 deixava passar `build-team/build-team-topology.md` e `common/advisors/lenses.md`, que são instrução de agente. Vete aqui se discordar.
- Construção do CS-1 (2026-12-26): mudança ainda sem commit, ou comando rodado numa árvore que não é a que reservou o item, dá `full`. Por isso o CS-9 precisa rodar o comando depois do commit e antes de os revisores gravarem os arquivos deles, na árvore do item. Vete aqui se discordar.
- Construção do CS-1 (2026-12-26): repositório com submódulo (um repositório git embutido em outro) dá sempre `full`, porque a configuração do git pode esconder trabalho sem commit lá dentro de várias formas. Arquivo que alguém mandou o git não olhar (`--assume-unchanged`, `--skip-worktree`) fica fora desta garantia, como já fica no `cepa queue finish`. Vete aqui se discordar.
- Construção do CS-2 (2026-12-26): o nível sai sozinho na saída padrão e o motivo sai na saída de erro, então um script que lê o nível nunca precisa recortar texto. Vete aqui se discordar.
- Construção do CS-4 (2026-12-26): além de `no-base-commit` e `empty-diff`, o commit que o git não acha sai como `unknown-commit: <commit>` e o diff que o git não conseguiu ler sai como `unreadable-diff`, para nunca ser chamado de vazio. Item sem nada commitado responde `empty-diff` mesmo com arquivo sem commit. Outra árvore, mudança sem commit e submódulo seguem `full` sem motivo próprio até o CS-5. Vete aqui se discordar.
- Construção do CS-5 (2026-12-26): todo `full` agora diz o motivo, inclusive `another-tree` (outra árvore, ou item sem árvore anotada), `uncommitted-work`, `unreadable-status` (o `git status` falhou) e `may-hold-submodule`; com `--json` o `none` traz o motivo `markdown-only`, e a lista de arquivos vem com os nomes reais, vazia quando nenhum diff foi lido. Vete aqui se discordar.
- Construção do CS-6 (2026-12-26): com `--write`, item que precisa de prova sai com o código 3 e nada é gravado; no item dispensado, o arquivo de prova de uma fila antiga com o mesmo número é substituído (o git guarda o anterior). Número de item que aponte para fora de `docs/proof/` (inclusive por atalho do sistema de arquivos) é recusado com o código 2, e falha ao gravar sai com o código 4, sem responder `none`. O arquivo gravado passa a contar como mudança do item, então uma segunda chamada com `--write` responde `full`: o CS-9 precisa chamar uma vez só e commitar o arquivo em seguida. Vete aqui se discordar.
- Construção do CS-7 (2026-12-27): o guard recusa o `none` cujo diff está vazio ou não pode ser calculado, e julga só o intervalo `base_commit..head_commit` gravado no arquivo (trabalho sem commit e configuração de submódulo seguem com o comando). A regra do que é `.md` comum tem uma cópia dentro do guard, porque um plugin não importa código de outro, e um teste falha se as duas divergirem. `proof_level: null` ou vazio é tratado como `none`, o lado mais rígido. Vete aqui se discordar.
- Construção do CS-8 (2026-12-27): valor de `proof_level` diferente de `none` e `full` é recusado com qualquer veredito, não só `proven`; `null` ou vazio segue tratado como `none`; maiúsculas e espaços em volta são aceitos. Vete aqui se discordar.
- Construção do CS-9 (2026-12-27): quem pergunta se há algo a provar são os três comandos que chamam a prova, uma vez, depois de salvar o trabalho do item no git e antes de qualquer revisor gravar o arquivo dele. Só a resposta "nada a provar" dispensa o revisor de prova; qualquer outra resposta ou erro roda a prova de hoje, e os outros revisores continuam. Se o item mudar depois da dispensa, ela cai e a prova roda. A lista em lote tinha a frase "quando o item mudou comportamento", que deixava o próprio agente pular a prova: a frase saiu. A dispensa também não se pede quando o trabalho já teve uma tentativa anterior (na fila) ou quando o resumo do card lista arquivo que não é `.md` ou não lista nada (no quadro): o programa só olha o que mudou desde a última reserva, e código de antes passaria sem prova. No quadro, também não se dispensa quando o card já teve uma tentativa anterior (mais de um resumo de implementação, um comentário anterior de reprovação ou de decisão pendente da prova, ou quando não dá para saber), e a prova cobre também o que foi feito antes. O `/review-gate:merge`, que faz o merge do PR, também chama a prova mas nunca a dispensa, por isso ficou como estava. Vete aqui se discordar.
- Construção do CS-10 (2026-12-27): o próprio comando que dispensa a prova registra o evento, porque ele grava o arquivo sem passar pelo guard. Arquivo de prova sem o campo `proof_level` conta como `full`; valor que não é `none` nem `full` (ou que não dá para ler) fica sem nível e aparece como `unrecorded`. Escrita recusada não conta. A conta é de gravações de arquivo de prova, não de itens: um item regravado conta de novo, e o item dispensado passa a entrar também na lista de itens provados da seção de devoluções. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- O ganho é pequeno. Depois da revisão, o teto é o dos itens sem linha de código: 7% do tempo de prova no cepa (129 ÷ 1867) e 4% nos repos WeGo (154 ÷ 4175), e a regra mais estreita (só `.md`) alcança uma parte deles.
