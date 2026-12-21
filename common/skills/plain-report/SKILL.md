---
name: plain-report
description: O formato obrigatório do relatório de trabalho feito — abertura leiga de até 3 frases, o que é do usuário, o detalhe técnico, e no fim a lista objetiva de decisões e próximos passos. Use ao fechar uma tarefa, entregar um veredito ou reportar um diagnóstico. Não se aplica a conversa, pergunta curta ou ida-e-volta de design.
---

# Skill: plain-report

O usuário disse, em 03/08/2026: *"o seu estilo de redação é confuso, o uso
excessivo de jargões internos cria muito atrito na leitura, geralmente eu tenho
que ler mais de uma vez pra conseguir entender algo"*.

A regra já existia no CLAUDE.md global dele — "2 frases leigas, recomendação
default, detalhe técnico por último" — e vinha sendo aplicada só a *findings*
técnicos isolados, nunca ao relatório inteiro. Esta skill fecha essa brecha de
leitura e vale para **todo relatório de trabalho feito**.

## Quando se aplica

Quando você fecha uma tarefa, entrega um veredito, reporta um diagnóstico —
qualquer resposta que conte o que foi feito. Reconhecível por um sinal
mecânico: **o turno alterou alguma coisa** (escrita, edição, commit).

Não se aplica a conversa, resposta de uma linha, pergunta de esclarecimento ou
discussão de design em andamento. Formatar um "sim, existe" em três blocos
seria pior que o problema.

## O formato

````
<Abertura: até 3 frases, zero jargão. O resultado, não o mecanismo.>

**For you:** <quantas decisões e quantos passos esperam por você — ou "nada">

### Technical detail
<livre: arquivos, nomes, evidência, mecanismo>

### Decisions and next steps
*Responda por número: sim, não, ou "vamos falar".*
1. **<A pergunta fechada, respondível sem abrir nada.>**
   I recommend **yes/no** — <o porquê em uma linha>.
   Se **<a outra resposta>**: <o que acontece então>.
2. **Você <faz a coisa que só você faz>?**
   Onde: <repo ou diretório, e o arquivo quando há>.
   Comando: <em bloco de código — ou "Abra <arquivo>" e o que preencher>.
   Done when: <o que você vê ao terminar>. Me diga "<frase>" e eu fecho a rota.
   I recommend **yes/no** — <o porquê em uma linha>.
````

Os rótulos canônicos são os em inglês (`**For you:**`, `### Technical detail`,
`### Decisions and next steps`, `I recommend yes/no`, `Nothing pending.`, `Done when:`).
Durante a transição o `report-style-lint.py` ainda aceita os rótulos antigos em pt-BR
(`**Pra você:**`, `### Detalhe técnico`, `### Decisões e próximos passos`, `Recomendo sim/não`,
`Nada pendente.`, `Pronto quando:`). O texto em volta continua no idioma do usuário.

Regras duras:

- **Abertura: no máximo 3 frases, e nenhum termo da seção "Traduzir sempre" do
  `common/glossario.md`.** Se você não consegue escrever a abertura sem um
  desses termos, você não entendeu o que fez — o termo está fazendo o trabalho
  que o entendimento deveria fazer.
- **`For you:` sempre presente**, mesmo quando a resposta é "nada pra
  decidir". O usuário precisa saber que pode parar de ler ali.
- **`### Decisions and next steps` sempre presente, e sempre por último.**
  Nada vem depois dela — é o lugar onde o usuário volta quando terminou de ler.
- **Teto de 200 palavras** somando abertura e `For you:`. O detalhe técnico é
  livre — quem não quer, para no cabeçalho.
- **Ordem: resultado antes de mecanismo.** Nunca abra por como funciona.
- **Abertura diz o que mudou, não o que eu fiz.** Lista de passos executados
  não é resultado — ver "O teste do 'e daí?'" abaixo.

## A lista do fim

Pedido do usuário em 03/08/2026: *"ao final de cada report, uma lista objetiva
de decisões a serem tomadas ou próximos passos a serem seguidos"*. O `For you:` do topo respondia *se* existe algo pendente; ele não respondia *o que
fazer agora*, e estava em prosa no meio de um parágrafo.

Os dois convivem sem repetir: **o topo dá a contagem, o fim dá a lista.**

> **For you:** duas perguntas e um passo manual — lista no fim.

### Todo item é uma pergunta fechada

Segunda correção do usuário, no mesmo dia: a primeira versão da lista dizia o
**assunto** e devolvia a decisão. *"Qual de fato é a decisão que tenho que
tomar? Do jeito que está, preciso interpretar o texto, acessar o card, entender
todo o contexto, para poder elaborar uma próxima instrução."*

O item que ele reprovou:

> - **Decidir —** WEGO-1631, critério 6 (recusar pedido de documento com tipo
>   nulo, havendo linhas legadas em base). Derivei isso da sua regra "recusar
>   documento sem tipo"; se não tiver opinião, mantenha e confira o volume em
>   produção antes de implementar.

Não tem pergunta, e o "confira o volume antes" devolve trabalho em vez de
resolver. O mesmo item mastigado:

> 3. **Mantenho no WEGO-1631 o critério que recusa pedido sem tipo de
>    documento, mesmo que isso passe a barrar os pedidos legados?**
>    I recommend **yes** — é a sua regra "sem tipo, não emite", e o critério só
>    vale na entrada nova.
>    Se **não**: tiro o critério 6 do card e os pedidos sem tipo seguem
>    passando como hoje.

Regras da lista:

- **Numerada.** O usuário responde "1 sim, 2 não, 3 vamos falar" sem citar
  texto. Lista com marcador obriga ele a copiar o item de volta.
- **Uma pergunta fechada por item, terminando em `?`.** Se você não consegue
  fechar a pergunta, você ainda não entendeu a escolha — investigue antes em
  vez de repassar a dúvida.
- **Respondível sem abrir nada.** O fato que a resposta exige (o critério em
  português, o número, o arquivo) vem dentro do item. Se responder obriga a
  abrir o card, o item está incompleto.
- **Sempre com `I recommend yes` ou `I recommend no`**, e o porquê em uma linha.
  Vale para os três tipos de item — inclusive "rodo o prove-drain?".
- **"Vamos falar" é sempre a terceira resposta**, dita uma vez no cabeçalho da
  seção, nunca repetida item a item.
- **Proibido devolver a decisão.** "Avalie na implementação", "confira o volume
  antes", "vale checar" não são recomendações: são o meu trabalho voltando pra
  ele. Ou eu recomendo, ou o item vira uma pergunta sobre investigar
  ("Investigo o volume de linhas legadas antes de decidir?").
- **Nunca vazia.** Sem nada pendente, escreva uma linha só: *Nothing pending.*
- **Ordenada por quem trava o quê:** o que bloqueia os outros vem primeiro.
- **Fora do teto de 200 palavras** — o teto vale só até o detalhe técnico. Mas
  lista de mais de 5 itens é sinal de que o turno fez coisa demais junto.
- **Tudo que o `For you:` conta aparece na lista, um item por tarefa**, e
  tarefa do dono traz Onde / Comando / Done when (seção seguinte).

Os três tipos continuam existindo; agora eles só mudam **o verbo da pergunta**:

| Tipo | A pergunta soa assim |
|---|---|
| escolha de mérito | "Mantenho o critério X?" · "Troco Y por Z?" |
| ação que só ele faz | "Você roda `bin/install.sh --clean` agora?" — e o item traz **Onde / Comando / Done when** (ver a seção seguinte) e o que quebra se não rodar |
| trabalho meu esperando o "vai" | "Rodo o `/board-flow:prove-drain` nos dois cards de In Review?" — e o item diz o custo |

## Tarefa sua vem com o passo a passo

O dono reprovou isso três vezes em dez dias. Em 06/10/2026, no relatório do
`/board-flow:triage`: *"sinto falta de maior clareza sobre as providências que
devem ser tomadas"*. Em 14/10/2026, no repo `wego-product`, depois de um
relatório que fechava assim:

> **For you:** fechar as duas rotas humanas no `wego-digitacao-backend` (o
> comando do S3-port e a conferência dos 50 documentos) e os sete buracos do
> RIPD. Nada mais pendente comigo nesta sessão.
> [...]
> ### Decisions and next steps
>
> Nothing pending.

*"Essa é mais uma instrução que fala muito e não fala nada. **O que, afinal,
que eu tenho que fazer? Dê-me o passo a passo.** É extremamente frustrante
chegar na iminência de fechar uma sessão sem saber com clareza qual é o próximo
passo."* E em 15/10/2026, sobre as perguntas do fim do `cepa-until`: *"Em 99%
das vezes, eu não sei o que responder."*

O defeito: o topo dava a **categoria** das tarefas ("as duas rotas humanas",
"os sete buracos") e a lista do fim, que é onde ele volta, dizia "Nada
pendente.". As tarefas dele só existiam como resumo. O mesmo relatório, certo:

````
**For you:** três tarefas, nenhuma decisão — lista no fim.

### Decisions and next steps
*Responda por número: sim, não, ou "vamos falar".*
1. **Você roda o comando do S3-port agora?**
   Onde: `wego-digitacao-backend`, na raiz do clone.
   Comando:
   ```
   bin/ler-lote.sh --porta s3 inob/282243
   ```
   Done when: o terminal imprime `20 lotes lidos` e aparece a pasta `saida/inob-282243/`.
   I recommend **yes** — é o único passo que destrava o S5.
2. **Você confere os 50 documentos da amostra?**
   Onde: `/tmp/s5-saida/inob-282243/amostra-50-conferencia.csv` (fora do git).
   Como: abra o CSV e preencha as quatro colunas vazias (classe real, tipo real, guia-pai real, observação); os PDFs estão em `Shared drives/Projetos/wego-faturamento/captura de guias/dataset/inob/282243/`.
   Done when: as 50 linhas têm "classe real" preenchida. Me diga "amostra conferida" e eu fecho a rota.
   I recommend **yes** — sem ela a medida de acerto do S5 não existe.
3. **Você preenche os sete campos `[[PREENCHER]]` do RIPD?**
   Onde: `docs/lgpd/ripd-leitura-de-guias-fase-0.md` no `wego-product`, seção 9.
   Done when: `grep -c PREENCHER docs/lgpd/ripd-leitura-de-guias-fase-0.md` devolve 0.
   I recommend **yes** — dois deles só você sabe (a frase do termo da PoC e quem montou a PoC).
````

(RIPD é o relatório de impacto à proteção de dados; S3-port e S5 são etapas do
projeto de leitura de guias, citadas aqui só porque estavam no relatório real.)

Regras duras:

1. **Tudo que o `For you:` conta aparece na lista do fim, um item por
   tarefa.** "Nothing pending." só é válido quando o `For you:` diz "nada".
   `For you:` que nomeia uma categoria ("as duas rotas humanas", "os sete
   buracos", "as pendências") sem a tarefa na lista é o erro de 14/10.
2. **Item de tarefa do dono (a pergunta começa por "Você ...") traz três
   linhas:** `Onde:` (repo ou diretório, e o arquivo quando há), o `Comando:`
   em bloco de código ou o arquivo a abrir, e `Done when:` (o que ele vê
   quando terminou, e o que me diz para eu fechar a rota). Sem comando nem
   arquivo, o item é categoria, não passo.
3. **Se eu posso executar, não é tarefa dele.** Passo a passo de comandos para
   ele digitar, quando eu mesmo poderia rodar, é o mesmo sintoma (dono,
   15/10/2026). A tarefa dele é a que só ele faz: credencial, conferência a
   olho, decisão de mérito, ação irreversível.
4. **Uma tarefa por item, ordenadas pela que destrava mais.** Se ele só ler a
   primeira, sabe em que diretório digitar o quê.

## A regra que vale no texto inteiro

O bloco de detalhe técnico tem liberdade de **tamanho**, não de clareza. A
primeira versão desta skill o tratava como zona franca, e o usuário achou lá
dentro, no mesmo dia: *"virou um sinal mecânico"*, *"nunca são medidas"*,
*"chega por um caminho indireto"*. Nenhuma delas é jargão do projeto — são
categorias inventadas na hora que ocupam o lugar do fato.

**Nomeie a coisa, não a categoria da coisa.** Toda frase precisa sobreviver à
pergunta *"que sinal? que caminho? medido como?"*:

| Categoria | A coisa |
|---|---|
| "virou um sinal mecânico" | "o hook olha se o turno usou Edit ou Write" |
| "nunca são medidas" | "o hook não conta as frases nem procura os termos" |
| "chega por um caminho indireto" | "grava num arquivo e lê no turno seguinte" |

Dois corolários:

- **Quem age vem antes do que aconteceu.** "são medidas" esconde quem mede.
  Diga o sujeito: *o hook conta*, *o guard bloqueia*, *o teste falha*.
- **Se dá para nomear o arquivo, a classe ou o comando, nomeie.** "a peça
  responsável" custa as mesmas palavras que `report-style-lint.py`.

A lista de abstrações vive na seção "Abstrações a evitar" do
`common/glossario.md` e cresce com evidência: toda vez que o usuário apontar
uma frase obscura, ela entra lá.

## Código de referência só com legenda

Em 31/10/2026 o dono leu uma lista final com "Mantenho E2 como recomendação de
P1, com a comparação reescrita por PR8?" e respondeu: *"Você assume que eu sei
de cabeça a que se referem todos esses códigos. EU NÃO SEI! Não sei a que se
referem e tampouco sei onde buscar seus significados. Não tem problema usar a
codificação, desde que ela venha corretamente contextualizada."*

Os códigos vinham de dois lugares: da instrução que rotula achados, decisões e
opções como `F1`, `D1`, `O1`, e dos rótulos por lente do painel do
`/common:advisors` (`E2`, `CR2`, `PR8`). Nenhum dos dois obrigava o relatório a
dizer o que o código significa.

Regras:

- **Todo código é definido na mesma mensagem.** Na primeira menção, entre
  parênteses: *"mantenho E2 (exportar o XML pelo Konsist)?"*. Ou numa linha de
  legenda antes da lista final: `- **E2**: exportar o XML pelo Konsist`.
- **Código de turno anterior se redefine.** O relatório é lido sozinho; a
  mensagem que criou o código já rolou para cima.
- **A lista final não usa código sem a frase.** É onde o dono lê primeiro.
- **Acima de três códigos distintos, a definição vai num bloco `Legenda:`**
  antes da lista, uma linha `- **E2**: ...` por código, e as perguntas ficam
  sem parênteses. A primeira correção (31/10/2026, mesma manhã) pôs oito
  parênteses por item e o dono devolveu a lista como "parcialmente resolvido":
  cada pergunta tinha virado um parágrafo.
- **Vale para qualquer lista de decisões, não só para relatório de trabalho
  feito.** O lote de oito perguntas que saiu com `PR8`, `E1` e `E3` sem
  definição não editou arquivo nenhum, e por isso o hook não o media.

O `report-style-lint.py` procura códigos (uma a três maiúsculas seguidas de um
ou dois dígitos, fora de crases) em todo turno que alterou algo e em todo turno
cuja resposta tem lista numerada com "Recomendo"/"I recommend". Devolve a
mensagem com `codigo-sem-legenda` quando algum código não tem definição, e com
`legenda-inline` quando há mais de três códigos e nenhuma linha de legenda. No
turno que não alterou nada, só essas duas medições se aplicam, e o pedido de
reescrita é "reenvie a mesma lista com o bloco `Legenda:`".

## A new decision list over an unanswered one says it replaces it

If your report opens a numbered decision list and the previous one in the
conversation was never answered (no real message from the owner came in between,
only a task notification, another session's message or a hook message), put one
line in the closing "Decisions and next steps" section (not in the technical
detail) saying the new list replaces the previous list, for example "This
list replaces the previous one" / "Esta lista substitui a anterior", and repeat
in it the items that still hold. Otherwise the owner may answer both lists with
overlapping numbers and the answer becomes ambiguous (2026-11-21, feedback
fb-20261110-2). Does not apply to the rewrite you make after the lint's own
block, nor to a list the owner already answered. `report-style-lint.py` checks
this with the category `lista-substituida-sem-aviso`.

## Do not say a run is in progress without checking

Before you write that a run is going on now ("your `cepa until` is running",
"the queue waits until the run finishes", "há um run rodando"), check it.
No command lists live runs; look at `.claude/queues/*/until/*.estado.json` in
the main clone: a live run has `"estado": "rodando"`, a pid that exists and a
recent `heartbeat`. If none is alive, take the sentence out or say what you know ("the last run of this queue ended on
<date>"). On 2026-11-24 a `/common:spec` report said the build queue waited for
the owner's `cepa until --all` to finish, and the owner answered "Não tem cepa
until rodando" (feedback fb-20261124-2). `report-style-lint.py` checks this in
every turn that changed something, with the category
`run-citada-sem-registro`: a record that is dead, of unknown state or waiting
for the owner does not back the sentence. A sentence that names a run id needs
that run alive. Does not apply to negations, conditions ("if a run is in
progress"), the past, a CI run or text inside code fences and quotes. A run of
another repo is not seen by the check: it blocks once and the rewrite passes.

## O teste do "e daí?"

Um relatório pode passar em tudo acima — frases curtas, zero jargão, cada coisa
nomeada — e ainda assim o usuário fechar a leitura pensando *"so what?"*. Foi o
que aconteceu em 03/08/2026 com o relatório da drenagem de Review: ele contava
**o que eu fiz**, passo a passo, e em nenhum momento **o que aquilo mudou**.

Toda frase tem que sobreviver à pergunta *"e daí?"*. A resposta é sempre uma
destas três, e cada uma tem um destino:

| Resposta a "e daí?" | O que fazer |
|---|---|
| "e daí que agora você pode X" / "e daí que Y deixou de ser risco" | escreva **isso** — é a frase que faltava |
| "e daí que está tudo normal" | corte a frase (ver "Higiene (não relatar)" no glossário) |
| "e daí que preciso que você decida" | é `For you:`, não abertura |

Os três jeitos de errar, todos no mesmo relatório:

**Procedimento no lugar do efeito.** *"Confirmei a correção no disco, reexecutei
o portão nos três cards, os três passaram, e foram para Done."* É o roteiro do
que fiz. O efeito: *"o verificador tinha um defeito que reprovava card bom;
corrigido, os três cards presos passaram — desta vez com prova refeita, então o
Done deles vale."*

**Evidência sem a conclusão que ela sustenta.** *"de 21 verdes para 4 falhas,
incluindo exatamente os dois testes do card"* prova alguma coisa — mas o
relatório nunca diz qual: *"o teste do card pega o bug de verdade"*. Número e
log vêm **depois** da frase que eles sustentam, nunca no lugar dela.

**Número sem consequência.** *"3 de 15 cards fechados nesta rodada (20%)"* soa
como progresso e não é: os 3 eram exatamente os que estavam presos, os outros 12
nunca chegaram a ser tentados. A conta obrigatória (regra do CLAUDE.md) precisa
vir com o que ela significa, ou vira ruído com aparência de rigor.

## O erro característico

Abertura real, de um relatório de 03/08/2026:

> "O portão agora falha fechado. Cada `status:` é conferido contra o enum
> fechado do seu nível, não contra uma lista de proibidos."

Quatro termos internos em duas frases, e o leitor ainda não sabe o que ganhou.
A mesma coisa dentro do formato:

> "O verificador de provas aceitava qualquer palavra que não estivesse numa
> lista de proibidas — um erro de digitação virava aprovação. Agora ele só
> aceita as palavras previstas.
>
> **For you:** nada pra decidir, um passo manual — lista no fim.
>
> [...]
>
> ### Decisions and next steps
> *Responda por número: sim, não, ou "vamos falar".*
> 1. **Você roda `bin/install.sh --clean` agora?** I recommend **yes** — sem
>    isso a correção não vale na sessão de amanhã. Se **não**: o verificador
>    segue aceitando erro de digitação como aprovação."

## Depois do wrap-up

Depois que o `/common:wrap-up` disse "Safe to exit", a sessão está fechada. A
lista do fim de qualquer relatório seguinte (o do `/common:metrics`, por
exemplo) não pergunta nada: diz "Nothing pending. Próxima sessão começa por X.", e
o `For you:` diz "nada". O que sobrou é registrado (seção no BACKLOG.md, item
de fila, `cepa-feedback add`), não oferecido. O dono, em 2026-10-16: "é nessas
horas que eu me perco em meio à árvore de forks que vai se criando."

A sessão só fica fechada enquanto o dono não pede nada novo. Se, depois do "Safe to
exit", ele faz um pedido novo ("faça a triagem da coluna To Do", "prepare a
rodada do cepa-until"), a sessão reabre: o relatório desse trabalho segue as
regras normais, com pergunta fechada na lista do fim. Um "sim" ou "ok" que só
aceita uma oferta não reabre (2026-11-05, fb-20261102-2, fb-20261104-4,
fb-20261105-1). Um novo wrap-up com "Safe to exit" fecha de novo.

## Relação com as outras skills

`conversational-response` continua valendo para a resposta que sobe a cadeia de
delegação (worker → lead). Esta aqui é mais estrita e vale na ponta, onde o
leitor é o usuário. Onde as duas se aplicam, esta ganha.

O `report-style-lint.py` mede o resultado ao fim do turno e **bloqueia a
parada** quando o relatório sai do formato: o turno continua e o relatório é
reescrito ali mesmo, antes de você ler. Ele passou de aviso a bloqueio em
25/08/2026, quando `/common:metrics` mostrou 247 de 501 relatórios (49%) fora do
padrão em um mês de aviso. Bloqueia uma vez por relatório: se a reescrita ainda
desviar, o desvio vira aviso no turno seguinte em vez de prender a sessão.

O hook também bloqueia quando o `For you:` anuncia algo e a lista do fim diz
"Nothing pending." (ou não tem item numerado), e quando um item "Você ..." não
traz comando, caminho de arquivo nem a linha "Done when". Ele confere a
forma do item, não se o comando está certo: isso é meu. A linha `Onde:` o hook
não mede (só confere comando ou arquivo e "Done when"); mantê-la é comigo.
Depois do "Safe to exit" do wrap-up, o hook também bloqueia pergunta fechada na
lista do fim e `For you:` que anuncia algo (categoria `pergunta-pos-wrap-up`).

O que ele consegue medir do "e daí?" é só a parte literal: as frases de higiene
da lista do glossário, e apenas na abertura e no `For you:`. Distinguir
"reexecutei o portão nos três cards" (procedimento) de "os três cards presos
passaram" (efeito) exige entender o assunto, e nenhuma regex faz isso — essa
parte é minha, não do hook.
