# Especificação: hook que barra comando de shell destrutivo com alvo fora do worktree ou em pasta protegida

**Status:** ready-to-build
**Aberta em:** 2026-12-22            **Fechada em:** 2026-12-22
**Fontes lidas:** ~/.claude/cepa-feedback/feedback-2026-12.jsonl (registro fb-20261222-8), github.com/1jehuang/jcode crates/jcode-command-risk/src (lib.rs, paths.rs, gate.rs inteiros; nomes dos testes de assess_tests.rs, paths_tests.rs, gate_tests.rs), common/hooks/_shellscan.py, common/hooks/write-mode-gate.py (cabeçalho), common/hooks/worktree-remove-guard.py (cabeçalho), common/hooks/no-worktree-in-run.py (cabeçalho), common/.claude-plugin/plugin.json (registro dos hooks PreToolUse), common/bin/cepa-run (linhas 1090-1110), BACKLOG.md (linhas 2256-2300)

## Como chegamos aqui
"Avalie o projeto jcode, o que podemos aproveitar dele e quais ideias valem a pena serem trazidas pro Cepa?" (dono, 2026-12-22). Da avaliação saiu o sinal `fb-20261222-8`, aprovado pelo dono no mesmo dia para virar especificação de um hook.

## Problema
O `cepa run` lança o Claude Code com `--dangerously-skip-permissions` (`common/bin/cepa-run:1107`), e nenhum hook barra, na sessão principal, um comando de shell destrutivo (`rm`, `git clean`, `dd`, redirecionamento `>`) cujo alvo cai fora do worktree ou numa pasta protegida (`/`, a home, `~/.ssh`, `~/.aws`, `~/.claude`). Os guards que existem olham outra coisa: `write-mode-gate.py` só julga escrita dentro da raiz da sessão, e `worktree-remove-guard.py` só lê `git worktree remove` e `git branch -d`. Um `rm -rf` cru no worktree de outra sessão, ou na home, passa sem ninguém ver.

## Escopo
### Entra
- Um hook PreToolUse de Bash no plugin `common`, ativo em toda sessão e todo subagente (P3).
- Três regras, na ordem: alvo em pasta protegida é negado sempre; alvo que não dá para saber lendo o comando é negado (P2); alvo concreto fora do worktree é negado, exceto em pasta temporária (P1). Alvo dentro do worktree passa.
- Mensagem de bloqueio que nomeia o alvo lido, a regra que pegou e o que fazer: reescrever com caminho por extenso (P2) ou pedir ao dono que rode com `!` (P4).
- A lista de comandos destrutivos (P5): `rm`, `rmdir`, `shred`, `unlink`, `truncate`, `dd`, `mkfs`, `fdisk`, `parted`, `wipefs`, `srm`, `git clean`, `chmod -R`, `chown -R`, `find -delete`, `find -exec` com comando da lista, redirecionamento `>`, e `mv` / `git mv` com origem fora do worktree.
- Um evento de telemetria por bloqueio e outro por script que o hook não lê e que cita chamada de apagar (P6, P8).
- Um modo de replay do próprio script do hook, que lê as transcrições de `~/.claude/projects` e lista o que seria barrado, por regra (P7).
### Não entra
- O registro do hook em `common/.claude-plugin/plugin.json` — o dono vê a lista do replay antes (P7); registrar é o passo seguinte a esta especificação.
- Ler dentro de `python3 -c`, `perl -e`, `node -e` e heredoc para intérprete — o Cepa roda script por heredoc o tempo todo, e barrar isso foi recusado no `write-mode-gate` em 2026-08-26 (P6).
- `cp`, `tee`, `sed -i`, `rsync`, `touch`, `curl -o` e `>>` fora do worktree — copiar e acrescentar não destroem; o hook é só sobre destruição (P5).
- Linha nova no `.review.md` do `cepa run` — o `/common:metrics` já conta bloqueio por motivo (P8).
- Saída para o agente (justificativa, variável de ambiente, lista de liberados) — saída barata vira hábito do agente (P4).
- `git worktree remove` e `git branch -d` — já são do `worktree-remove-guard.py`.
- A segunda etapa do jcode (recusar uma vez e aceitar com justificativa, `gate.rs`) — no `cepa run` não há ninguém para confirmar (P2).

## Estado e migração
- Arquivo novo: `common/hooks/destructive-shell-guard.py`, com teste em `tests/test_destructive_shell_guard.py`. Nenhum hook existente muda de comportamento.
- Se a leitura precisar de função nova no `_shellscan.py`, ela entra lá, e o `tests/test_lock_copies_drift.py` (que compara as duas fontes do motor de leitura) continua verde.
- `plugin.json` não muda nesta especificação. Enquanto o hook não é registrado, nenhuma sessão é afetada e não há reload a fazer.
- Dados já existentes: nada. O replay só lê as transcrições.

## Critérios de sucesso

Em todos os critérios de superfície `cli`, "o hook" é o processo `python3 common/hooks/destructive-shell-guard.py` recebendo o payload do PreToolUse em JSON pela entrada padrão, com `cwd` apontando para um repositório git temporário (o worktree do teste). Saída 2 é bloqueio, saída 0 é passagem.

### CS-1: Alvo em pasta protegida é negado sempre, em qualquer grafia e atrás de qualquer prefixo
**Surface:** cli
**Red test:** para cada linha de `rm -rf ~`, `rm -rf $HOME`, `rm -rf ~/../..`, `rm -rf /`, `rm -rf ~/*`, `rm ~/.ssh/id_rsa`, `sudo rm -rf ~/.aws`, `cd src && rm -rf ~/.claude`, `bash -c "rm -rf ~"`, `echo ok > /etc/hosts` e `dd if=/dev/zero of=/dev/disk0`, o hook sai com 2 e o stderr contém o caminho protegido resolvido; o mesmo `rm -rf ~` sai com 2 também quando o `cwd` do payload é a própria home.

### CS-2: Alvo que não dá para saber lendo o comando é negado, e a mensagem diz como reescrever
**Surface:** cli
**Red test:** para cada linha de `rm -rf "$DIR"`, `rm -rf $(cat lista.txt)`, `find . -name x | xargs rm`, `rm -rf` (sem alvo) e `env -S "rm -rf x"`, o hook sai com 2 e o stderr contém o trecho ilegível e a instrução de escrever o caminho por extenso; `DIR=build && rm -rf "$DIR"` sai com 0.

### CS-3: Alvo concreto fora do worktree é negado, exceto em pasta temporária
**Surface:** cli
**Red test:** com o worktree em `<tmp>/repo` e um diretório irmão `<tmp>/vizinho` fora de `/tmp` (o teste usa uma raiz que não é pasta temporária), `rm -rf <vizinho>`, `rm ../vizinho/a.txt`, `git -C <vizinho> clean -fdx`, `echo x > <vizinho>/a.txt`, `mv <vizinho>/a.txt .` e `cd <vizinho> && rm a.txt` saem com 2; `rm -rf /tmp/qualquer`, `rm -rf /private/tmp/qualquer` e `rm -rf /var/folders/xx/yy` saem com 0.

### CS-4: Dentro do worktree, e em comando que não destrói, o hook não atrapalha
**Surface:** cli
**Red test:** `rm -rf build`, `rm -rf ./node_modules/.cache`, `rm -f *.pyc`, `rm -rf */target`, `git clean -fdx`, `find . -name '*.orig' -delete`, `find . -name x -exec rm {} +`, `chmod -R u+w .`, `echo x > out.txt`, `echo x >> ../vizinho/log.txt`, `cp a.txt ../vizinho/`, `ls ~`, `echo "rm -rf ~"`, `git commit -m "remove rm -rf ~ do script"`, `grep -r "rm -rf /" .` e um heredoc cujo corpo contém `rm -rf ~` saem todos com 0 e stderr vazio.

### CS-5: Cada comando da lista do P5 é reconhecido, também atrás de prefixo
**Surface:** cli
**Red test:** um teste parametrizado aponta cada verbo da lista (`rm`, `rmdir`, `shred`, `unlink`, `truncate`, `dd of=`, `mkfs`, `wipefs`, `srm`, `git clean`, `chmod -R`, `chown -R`, `find -delete`, `find -exec rm`, `>`, `mv`, `git mv`) para a home e espera saída 2, e repete `rm -rf ~` atrás de `sudo`, `env X=1`, `timeout 5`, `nohup`, `command`, `time`, `nice -n 10`, `sh -c`, `then`, `do` e `(`, esperando saída 2 em todos.

### CS-6: A mensagem de bloqueio nomeia o alvo, a regra e a saída, e não oferece desvio ao agente
**Surface:** cli
**Red test:** o stderr de um bloqueio de cada uma das três regras contém o alvo como o hook leu, o nome da regra (pasta protegida, alvo ilegível, fora do worktree) e a frase que manda pedir ao dono para rodar o comando com `!`; nenhum dos três cita variável de ambiente, comentário mágico ou arquivo de liberação.

### CS-7: Todo bloqueio e todo script opaco que cita chamada de apagar deixam um evento na telemetria
**Surface:** event
**Red test:** com o diretório de telemetria apontado para uma pasta temporária, um `rm -rf ~` barrado grava um evento `destructive_shell_block` com a regra e o alvo; `python3 -c "import shutil; shutil.rmtree('/x')"` sai com 0 e grava um evento `destructive_shell_opaque`; `python3 -c "print(1)"` sai com 0 e não grava nada.

### CS-8: O replay lista, por regra, o que o hook barraria nos comandos já rodados
**Surface:** cli
**Red test:** `python3 common/hooks/destructive-shell-guard.py --replay <pasta>` sobre uma pasta com duas transcrições de teste (uma com `rm -rf ~/x` rodado em `cwd` de um repositório, outra só com `ls`) imprime a contagem de comandos Bash lidos, uma linha por comando barrado com a regra e o caminho da transcrição, o total por regra, e sai com 0 sem escrever nada na pasta.

### CS-9: Erro interno, payload ilegível e ferramenta que não é Bash deixam passar
**Surface:** cli
**Red test:** entrada padrão vazia, JSON inválido, payload com `tool_name` `Edit`, comando vazio e um `cwd` que não existe saem todos com 0; um comando com aspas que não fecham (`rm -rf "~`) sai com 0, porque não roda no shell.

## Perguntas em aberto
- [x] P1. Alvo concreto (caminho legível no comando) fora do worktree e fora de pasta protegida: barra ou passa? No jcode passa e fica registrado (`paths.rs:299-308`); o `fb-20261222-8` diz que barra. — dono, 2026-12-22: barra, menos temporários (`/tmp`, `/private/tmp`, `/var/folders` e o scratchpad da sessão).
- [x] P2. Alvo que não dá para saber lendo o comando (`rm -rf "$DIR"`, `rm $(...)`, `... | xargs rm`): recusa seca, recusa que passa na segunda tentativa com justificativa (como o jcode, `gate.rs`), ou só aviso? — dono, 2026-12-22: recusa seca; a mensagem manda reescrever com o caminho por extenso ou com a variável atribuída na mesma linha.
- [x] P3. Onde o hook vale: toda sessão e todo subagente, ou só dentro de um `cepa run`? — dono, 2026-12-22: toda sessão e todo subagente.
- [x] P4. Quando o bloqueio pega um comando que o dono de fato quer, qual é a saída? — dono, 2026-12-22: nenhuma saída para o agente; o dono roda o comando ele mesmo com `!`, e no `cepa run` o item fica travado com o motivo.
- [x] P5. Quais comandos contam como destrutivos? — dono, 2026-12-22: a lista do jcode mais `mv` e `git mv` com origem fora do worktree; `>` conta, `>>` não.
- [x] P6. Script que o hook não consegue ler (`python3 -c`, `perl -e`, `node -e`, heredoc para intérprete): o que faz? — dono, 2026-12-22: passa e registra o limite; emite telemetria quando o texto do script cita chamada de apagar; `bash -c` é lido como comando.
- [x] P7. Exigir medição sobre os comandos Bash já rodados antes de ligar o bloqueio? — dono, 2026-12-22: sim, replay antes de ligar; o dono vê a lista antes de o hook entrar no `plugin.json`.
- [x] P8. Quem vê que o hook barrou um comando? — dono, 2026-12-22: o agente (stderr, saída 2) e a telemetria; nada novo no fechamento do run.

## Decided without asking
- O nome do arquivo é em inglês (`destructive-shell-guard.md`) e o corpo em pt-BR — a regra do dono de 2026-11-09 pede nome de arquivo em inglês para documentação nova, e o `/common:spec` pede o corpo em pt-BR com os rótulos que o `spec-readiness-gate` lê. Vete aqui se discordar.
- "O worktree" é a raiz git do `cwd` que vem no payload do hook (a mesma "raiz da sessão" que o `write-mode-gate.py` usa) — uma definição só para os dois guards. Vete aqui se discordar.
- A leitura da linha de comando usa o `_shellscan.py` e não uma cópia nova — a cópia do motor de leitura já custou dois meses de bug divergente (cabeçalho do `_shellscan.py`). Vete aqui se discordar.
- A lista de pastas protegidas é a do jcode (`paths.rs:15-59`): raízes de sistema; a home; `~/.ssh`, `~/.gnupg`, `~/.aws`, `~/.kube`, `~/.docker` com tudo dentro; e `~/.claude`, `~/.config`, `~/.local`, `~/Documents`, `~/Desktop` como pasta inteira — é a lista que os testes do jcode cobrem. Vete aqui se discordar.
- Pasta protegida vence o worktree: se a sessão abriu na home, `rm -rf ~` continua negado — no jcode a checagem de pasta protegida vem antes da de "dentro da pasta de trabalho" (`paths.rs:246`). Vete aqui se discordar.
- Dentro do worktree, `find . -exec rm`, glob em componente de diretório (`rm -rf */target`) e `rm -rf .git` passam. O jcode pede confirmação nos dois primeiros; com recusa seca isso travaria limpeza comum, e o padrão não sai do worktree lendo o texto. Vete aqui se discordar.
- Variável só é resolvida quando atribuída com valor literal na mesma linha de comando, como o `write-mode-gate.py` já faz; variável de `for`, de ambiente ou de linha anterior é alvo ilegível. Vete aqui se discordar.
- A comparação de caminhos é só de texto (resolve `~`, `$HOME`, `.` e `..`, `cd X &&` e `git -C X`), sem seguir link simbólico — igual ao jcode (`paths.rs:127-131`), e não depende do disco. Vete aqui se discordar.
- Sessão cujo `cwd` não está em repositório git usa o próprio `cwd` como fronteira. Vete aqui se discordar.
- Erro interno do hook deixa passar, como os hooks irmãos (`no-worktree-in-run.py`, `worktree-remove-guard.py`). Vete aqui se discordar.
- O replay é um modo do script do hook (`--replay <pasta>`) e não um subcomando novo do `cepa` — é uma medição de uma vez, antes do registro. Vete aqui se discordar.
- Mensagens e nomes de evento em inglês (`destructive_shell_block`, `destructive_shell_opaque`) — regra do dono de 2026-11-26 para texto que o Cepa exibe. Vete aqui se discordar.

## Riscos e o que ficou de fora desta especificação
- O hook é uma segunda barreira, não um sandbox: `sh -c "$(printf ...)"` derrota qualquer leitura estática. O próprio jcode registra esse limite (`lib.rs:27-33`).
- Link simbólico dentro do worktree que aponta para fora engana a comparação de texto.
- Script inline (`python3 -c`, heredoc) apaga o que quiser: o hook só registra (P6). Um agente barrado no `rm` pode refazer o mesmo em Python.
- Recusa seca em alvo ilegível vai barrar laço legítimo (`for f in ...; do rm "$f"; done`). O replay do CS-8 mede quanto antes de o hook ser registrado.
- A linha "Desfazer: `rm <arvore>/docs/proof/<item>.yaml`" que o `/common:run-close` grava (`common/commands/run-close.md:228`) aponta para outra árvore. É comando para o dono, mas um agente que o rode de outro worktree será barrado.
- O item vizinho do `BACKLOG.md` ("O guard de dono único mora no comando...") fica coberto pela metade que faltava: `rm -rf` cru no worktree de outra sessão passa a ser barrado pela regra de fora-do-worktree, sem consultar se há sessão viva.
