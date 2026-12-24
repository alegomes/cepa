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

## Escopo
### Entra
- Um comando classifica o diff do item e decide o nível de prova; o agente não decide (P1).
- Item sem linha de código nem de prompt mudada fecha sem `proof-reviewer`: o comando grava o arquivo de prova com nível `none` e o guard confere o diff (P2).
- Prova leve para item de até 20 linhas de código ou prompt; item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/` fica sempre com a prova completa (P3).
- Os caminhos que ficam sempre com a prova completa vêm de um arquivo do repo, um padrão de caminho por linha; repo sem o arquivo decide só pelo tamanho (P4).
- Prova leve: uma perturbação por trecho mudado, na superfície mais externa que o trecho alcança, sem o nível de cobertura (L2) e sem o de entrada adversária (L4) (P5).
### Não entra
- Mudar a prova completa: itens de mais de 20 linhas seguem como hoje. Quem ataca esses é a M3.
- Prova de interface (`ui-proof-reviewer`).
- Reclassificar os arquivos de prova já gravados.
- Pular `pair-reviewer` ou `completion-auditor` em item pequeno: é a M4.

## Estado e migração
Arquivos de prova já gravados não mudam e não ganham o campo novo; arquivo sem `proof_level` é lido como prova completa. `schema_version` continua 2. Eventos `proof_verdict` antigos da telemetria não têm o campo `level` e o `cepa metrics` os conta como `unrecorded`. O repo cepa ganha `docs/proof/always-full.txt` com os padrões de `hooks/` e `bin/` de plugin; os repos WeGo ficam sem o arquivo até o dono criar. Os plugins instalados em `~/.claude/cepa-live` precisam ser reinstalados depois de a mudança entrar.

## Critérios de sucesso

Os testes ficam em `tests/test_proof_level.py` (CS-1 a CS-8), `tests/test_proof_level_guard.py` (CS-9 a CS-11), `tests/test_proof_level_prompts.py` (CS-12 e CS-13) e `tests/test_cepa_metrics_proof_levels.py` (CS-14). Os de comando usam um repo git de mentira com `base_commit` gravado no item.

### CS-1: `cepa queue proof-level <item>` responde `none` para item cujo diff só mexe em `docs/` e em `.md` que não é prompt
**Surface:** cli
**Red test:** em repo de mentira com um commit que só muda `docs/x.md` e `README.md`, o comando imprime `none` e `0` linhas. Hoje `cepa queue` recusa `proof-level` como subcomando desconhecido.

### CS-2: Responde `light` até 20 linhas de código ou prompt e `full` a partir de 21
**Surface:** cli
**Red test:** diff com 12 linhas somadas e 8 removidas em `common/lib/x.py` dá `light` com `20`; uma linha a mais dá `full` com `21`.

### CS-3: `.md` de `agents/`, `skills/` e `commands/` conta como linha; `tests/`, `src/test/`, `docs/` e `.claude/` não contam
**Surface:** cli
**Red test:** diff com 5 linhas em `build-solo/agents/pair-dev.md`, 40 em `tests/test_x.py` e 30 em `docs/y.md` dá `light` com `5`.

### CS-4: Item que só mexe em teste dá `light`, não `none`
**Surface:** cli
**Red test:** diff com 15 linhas só em `tests/test_x.py` (ou só em `src/test/java/XTest.java`) dá `light` com `0` linhas e o motivo `tests-only`.

### CS-5: Arquivo que casa com um padrão de `docs/proof/always-full.txt` dá `full`, qualquer que seja o tamanho
**Surface:** cli
**Red test:** com `*/hooks/*` no arquivo, um diff de 1 linha em `common/hooks/x.py` dá `full` com o motivo que cita o padrão; sem o arquivo, o mesmo diff dá `light`. No repo cepa o arquivo existe e lista `*/hooks/*` e `*/bin/*`.

### CS-6: Sem `base_commit` do item, ou com commit que o git não acha, dá `full` e diz por quê
**Surface:** cli
**Red test:** item sem `base_commit` gravado dá `full` com o motivo `no-base-commit` e código de saída zero.

### CS-7: `--json` devolve nível, linhas, motivo e os arquivos contados
**Surface:** cli
**Red test:** `cepa queue proof-level <item> --json` no cenário do CS-2 devolve `{"level": "light", "changed_lines": 20, "reason": ..., "files": [...]}`.

### CS-8: `--write` grava o arquivo de prova só quando o nível é `none`
**Surface:** cli
**Red test:** no cenário do CS-1, `cepa queue proof-level <item> --write` cria `docs/proof/<item>.yaml` com `verdict: proven`, `proof_level: none`, `changed_lines: 0`, `base_commit` e `head_commit`; no cenário do CS-2 o mesmo comando sai com código diferente de zero e não cria o arquivo.

### CS-9: O guard recusa arquivo de prova `proven` que declara um nível menor que o do diff
**Surface:** cli
**Red test:** `build-hex/hooks/proof-verdict-guard.py` recebe pela entrada padrão a gravação de um arquivo com `verdict: proven` e `proof_level: none` (ou `light`) num repo cujo diff `base_commit..head_commit` dá `full`; sai com código 2 e a mensagem diz o nível que o diff exige. Hoje o campo é ignorado e a gravação passa.

### CS-10: O guard aceita `proven` com `proof_level: light` e os níveis L2 e L4 marcados `n/a` quando o diff dá `light`
**Surface:** cli
**Red test:** arquivo com `proof_level: light`, perturbação `pass`, `l2_coverage` e `l4_adversarial_input` em `n/a` com o motivo `proof_level: light`, sobre diff de 10 linhas: o guard sai com código 0. O mesmo arquivo sobre diff de 30 linhas sai com código 2.

### CS-11: Arquivo de prova sem `proof_level` segue julgado como hoje
**Surface:** cli
**Red test:** os arquivos de `tests/fixtures` que o guard aceita e recusa hoje continuam com o mesmo resultado; o teste passa hoje e precisa continuar passando, e a parte vermelha é um arquivo com `proof_level: banana`, que o guard recusa com código 2 citando os três valores aceitos.

### CS-12: O `proof-reviewer` descreve a prova leve com as mesmas palavras do comando
**Surface:** application
**Red test:** `build-hex/agents/proof-reviewer.md` cita `cepa queue proof-level`, os três valores `none`, `light`, `full`, e a regra "uma perturbação por trecho mudado, na superfície mais externa"; o teste compara os três valores com a constante do comando. Hoje o arquivo não cita nenhum dos três.

### CS-13: Os comandos que chamam a prova rodam `cepa queue proof-level` antes e não chamam o `proof-reviewer` quando o nível é `none`
**Surface:** application
**Red test:** `common/commands/queue-run.md`, `board-flow/commands/prove.md` e `board-flow/commands/prove-drain.md` trazem o passo com `cepa queue proof-level <item> --write` antes da chamada ao `proof-reviewer` e a frase que dispensa o agente no nível `none`. Hoje nenhum dos três cita o comando.

### CS-14: O evento `proof_verdict` leva o nível e o `cepa metrics` mostra quantas provas houve por nível
**Surface:** cli
**Red test:** a gravação de um arquivo de prova com `proof_level: light` deixa na telemetria um evento `proof_verdict` com `level: light`; `cepa metrics` sobre um ledger de mentira com 2 eventos `light`, 1 `full` e 1 sem o campo mostra `light 2`, `full 1`, `unrecorded 1`, e `--json` traz os mesmos números. Hoje o evento não tem o campo e a seção não existe.

## Perguntas em aberto
- [x] P1. Quem decide o nível de prova do item é um comando (conta as linhas do diff e classifica), e não o agente? Resposta do dono (2026-12-23): sim.
- [x] P2. Item sem nenhuma linha de código nem de prompt mudada (só `docs/` ou só texto) fecha sem chamar o `proof-reviewer`: o comando grava o arquivo de prova com o nível `none` e o guard confere o diff antes de aceitar? Resposta do dono (2026-12-23): sim.
- [x] P3. A prova leve vale para item de até 20 linhas de código ou prompt, e nunca para item que mexe em `<plugin>/hooks/` ou `<plugin>/bin/`, que fica sempre com a prova completa? Resposta do dono (2026-12-23): sim, e pediu a mesma medida nos repos WeGo, que entrou em "O que a leitura mostrou".
- [x] P4. Os caminhos que ficam sempre com a prova completa vêm de um arquivo do repo (`.claude/proof-always-full`, um padrão de caminho por linha), com `hooks/` e `bin/` de plugin no do cepa, e repo sem o arquivo decide só pelo tamanho? Resposta do dono (2026-12-23): sim. O arquivo fica em `docs/proof/always-full.txt` e não em `.claude/`, ver "Decided without asking".
- [x] P5. A prova leve é: uma perturbação por trecho mudado (em vez de uma por linha), na superfície mais externa que o trecho alcança, sem o nível de cobertura (L2) e sem o de entrada adversária (L4)? Resposta do dono (2026-12-23): sim.
- [x] P6. Com o teto medido (18% no cepa, 4% nos repos WeGo), a próxima a especificar passa a ser a M3 (mutação mecânica antes do agente), que ataca os itens de mais de 100 linhas? Resposta do dono (2026-12-23): sim.

## Decided without asking
- O comando é `cepa queue proof-level <item>`, com `--json` e `--write`: `cepa prove` já é outro comando (prova a coluna Review do Jira) e o `cepa queue` já é quem lê o item e o `base_commit` dele. Vete aqui se discordar. · mantida em 2026-12-23
- O arquivo dos caminhos sempre com prova completa fica em `docs/proof/always-full.txt`, e não em `.claude/`: nos repos WeGo o `.gitignore` ignora `.claude/*`, e `docs/proof/` já é versionado. Vete aqui se discordar. · mantida em 2026-12-23
- Item que só mexe em teste recebe a prova leve, não a dispensa: um teste enfraquecido sem mudança de código é justamente o que a prova existe para pegar. Vete aqui se discordar. · mantida em 2026-12-23
- "Linha mudada" é linha somada mais linha removida do diff `base_commit..head_commit`, contando só código e prompt (`.md` de `agents/`, `skills/`, `commands/`). Vete aqui se discordar. · mantida em 2026-12-23
- Os campos novos do arquivo de prova chamam `proof_level` (`none`, `light`, `full`) e `changed_lines`; arquivo sem `proof_level` vale como `full`. Vete aqui se discordar. · mantida em 2026-12-23
- Na prova leve os níveis L2 e L4 ficam gravados como `n/a` com o motivo `proof_level: light`, sem criar status novo no vocabulário fechado de status. Vete aqui se discordar. · mantida em 2026-12-23
- Em item de bug, a prova leve mantém a checagem de que o teste de regressão fica vermelho no `base_commit`. Vete aqui se discordar. · mantida em 2026-12-23
- O guard recalcula o nível a partir do diff e recusa o arquivo `proven` que declara nível menor; nível maior que o do diff é aceito. Vete aqui se discordar. · mantida em 2026-12-23

## Riscos e o que ficou de fora desta especificação
- O ganho é pequeno pelo teto medido (18% do tempo de prova). A prova é cerca de 46% da sessão do item (296 ÷ 648 no run `cepa/2026-12-21-1820`), então o teto na sessão do item é 18% × 46% = 8%.
