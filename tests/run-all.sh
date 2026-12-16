#!/usr/bin/env bash
#
# Roda TODA a suíte do cepa e diz, no fim, quantos arquivos rodaram.
#
#     tests/run-all.sh              # tudo
#     tests/run-all.sh drift proof  # só os arquivos cujo nome casa um dos termos
#     tests/run-all.sh --quick      # só os arquivos marcados `# repo-wide check`
#     tests/run-all.sh --quick x y  # os marcados, mais os que casam x ou y
#     tests/run-all.sh --real-claude          # só os marcados `# real-claude check`
#     tests/run-all.sh --real-claude x        # idem, só os que casam x
#     PYTHON=python3.12 tests/run-all.sh
#
# ## Por que este arquivo existe
#
# Os testes do repo vêm em duas famílias, e elas se rodam de maneiras
# diferentes:
#
#   - **script** — a maioria. `python3 tests/test_x.py` imprime `ok`/`FAIL` por
#     caso e sai não-zero em falha. Não precisa de nada instalado.
#   - **pytest** — os que fazem `import pytest` (hoje test_needs_human_reasons e
#     test_waivers). Sem o pytest instalado eles não rodam.
#
# O modo de falha que este runner existe para matar: sem o pytest, os arquivos
# da segunda família não davam erro — eles simplesmente sumiam de qualquer
# varredura, e um `for t in tests/test_*.py; do python3 "$t"; done` terminava
# parecendo verde. Em 22/08/2026 isso escondia quatro expectativas erradas em
# test_needs_human_reasons, que por sua vez faziam o classificador de motivos
# esconder quatro cards com achado de L4 da fila do /board-flow:decide. Falha
# silenciosa em cima de falha silenciosa.
#
# Então: **pytest ausente é ERRO, nunca skip.** O runner sai não-zero nomeando
# os arquivos que ficariam sem rodar e o comando que instala. Se um dia você
# quiser mesmo rodar só a primeira família, diga isso em voz alta com
# SKIP_PYTEST=1 — e o resumo final registra o que ficou de fora.
#
# ## Por que cada arquivo tem teto de tempo
#
# Um teste de pty com âncora errada fica esperando uma saída que nunca vem. Em
# 05/11/2026 isso prendeu a suíte por 3h e em 06/11/2026 por 10h, sem nenhum
# sinal de que estava travada. Agora cada arquivo roda sob um teto
# (CEPA_TEST_TIMEOUT, em segundos, padrão 900). Ao estourar, o grupo de
# processos do arquivo é morto (os filhos do pty junto), o arquivo conta como
# falha marcada [TIMEOUT] no resumo, e a suíte segue para o próximo. O teto é
# aplicado por tests/_run_with_timeout.py porque o macOS não tem `timeout` GNU.
#
# ## Por que existe o --quick
#
# Num run sem dono, agentes fechavam item sem rodar os testes que olham o repo
# inteiro (test_state_deposits, test_guiding_thread, test_isolated_telemetry...)
# e a suíte completa do supervisor (62 a 87 min) voltava vermelha e era refeita.
# `--quick` roda os arquivos que trazem, no começo de uma linha, o marcador
# `# repo-wide check` (testes que leem o repo real como um todo: uma edição em
# qualquer lugar pode derrubá-los, e cada um leva segundos), mais os arquivos
# que casam os termos. Nenhum arquivo marcado é erro, nunca verde. O repo
# declara esse comando em `.claude/quick-check`; `cepa-queue finish --status
# done` o roda antes de fechar o item.
#
# ## Por que existe o --real-claude
#
# O teste da sessão de fechamento (tests/test_run_close_session_real_claude.py)
# abre um `claude` de verdade e leva minutos. Dentro do build completo ele
# oscilava (falhou em 1 de 3 rodadas, e um vermelho ali manda item bom para
# branch lateral e custa um build de 65 min): o build do supervisor dependia da
# resposta de um modelo. Agora o arquivo que traz, no começo de uma linha, o
# marcador `# real-claude check` NUNCA roda na suíte completa, no `--quick` nem
# por filtro de nome. Toda vez que um deles fica de fora do que seria
# selecionado, o runner imprime uma linha dizendo o arquivo e o comando que o
# roda (não é uma linha "  - tests/x.py": o cepa-run lê essas, sob "com falha:").
# Um termo que casa SÓ arquivo marcado é exit 2 apontando para `--real-claude`,
# nunca verde.
#
# `--real-claude [termos]` roda só os marcados (e, com termos, só os que casam).
# Sem arquivo marcado, termo sem arquivo, ou sem `claude` no PATH: exit 2. Verde
# por ausência é o que este runner existe para matar, então "sem claude" não é
# skip. Neste modo CEPA_SKIP_REAL_CLAUDE é removida (pelo mesmo motivo) e o teto
# por arquivo sobe para 2100 s (a sessão do teste tem 1500 s mais o preparo);
# CEPA_TEST_TIMEOUT continua mandando. Rode depois de mudar
# common/commands/run-close.md ou a chamada da sessão de fechamento no cepa-run.
#
# ## Por que cada linha diz quanto o arquivo levou
#
# No run reforma-de-nomes/2026-11-25-2108 a suíte comeu 393 de 495 min e nada
# dizia qual arquivo pesava. Cada linha termina com "(Ns)" e o resumo traz o
# bloco "mais lentos:" (os 10 mais lentos, o mais lento primeiro). As linhas
# "  - tests/x.py" de "com falha:" não mudam: o cepa-run lê essas linhas para
# repetir só os arquivos que falharam.

set -uo pipefail

cd "$(dirname "$0")/.." || exit 2
PYTHON="${PYTHON:-python3}"
LIMITADOR="tests/_run_with_timeout.py"   # relativo à raiz, já depois do cd

# ── telemetria da suíte não entra no seu ledger ───────────────────────────
# Os hooks gravam eventos em ~/.claude/cepa-telemetry/, e esta suíte executa os
# hooks. Sem isto, um `run-all.sh` inventa repos ("main-repo", "r3", "sem-git")
# no relatório do /common:metrics e desloca as conclusões dele — foi o que
# aconteceu até 26/08/2026. tests/sitecustomize.py faz o mesmo para quem roda um
# teste solto; aqui é explícito para ficar à vista de quem lê o runner.
export CEPA_TELEMETRY_DIR="${CEPA_TELEMETRY_DIR:-${TMPDIR:-/tmp}/cepa-telemetry-tests}"

# ── tamanho de terminal herdado não entra na suíte ────────────────────────
# A suíte renderiza telas (cepa-until, cepa-queue) cuja largura vem de
# shutil.get_terminal_size(), que lê COLUMNS primeiro. Um COLUMNS exportado pelo
# shell que lançou o runner muda a quebra de linha e derruba asserções de texto:
# em 18/11/2026 isso deixou vermelho o pouso do run until-todas-as-filas/
# 2026-11-17-1431, em test_cepa_plan_answer_waiver e test_cepa_until_decide.
unset COLUMNS LINES

# ── variáveis de sessão de agente não entram na suíte ─────────────────────
# O build do supervisor (cepa-run, run_verify) não tem nenhuma destas; a sessão
# de um agente tem todas. Um teste que roda sob CEPA_RUN ou CLAUDECODE vê hooks e
# CLIs se comportando como "dentro de um run", e o resultado do agente deixa de
# ser igual ao do supervisor. Autenticação e configuração (CLAUDE_CODE_OAUTH_TOKEN,
# CLAUDE_CONFIG_DIR, ANTHROPIC_*) ficam: tirá-las quebraria o que chama o claude.
unset CEPA_RUN CEPA_UNTIL_RUN CEPA_AUTONOMOUS_RUN_ID CLAUDE_AUTONOMOUS_RUN_ID \
      CLAUDECODE CLAUDE_PROJECT_DIR CLAUDE_SESSION_ID CLAUDE_EFFORT CLAUDE_PID \
      CLAUDE_CODE_SESSION_ID CLAUDE_CODE_CHILD_SESSION CLAUDE_CODE_CHILD_NOTES_DIR \
      CLAUDE_CODE_ENTRYPOINT CLAUDE_CODE_EXECPATH CLAUDE_CODE_MESSAGING_SOCKET \
      CLAUDE_CODE_MESSAGING_TOKEN CLAUDE_CODE_SESSION_ATTENDED \
      CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS \
      CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS

# ── seleção ───────────────────────────────────────────────────────────────
MARCADOR='^# repo-wide check'
MARCADOR_REAL='^# real-claude check'
rapido=0 ; real=0
case "${1:-}" in
  --quick) rapido=1 ; shift ;;
  --real-claude) real=1 ; shift ;;
esac
case "${1:-}" in
  --quick|--real-claude)
    echo "ERRO: --quick e --real-claude não se combinam (ficou '$1' depois de um deles)."
    exit 2 ;;
esac

# Os marcados `# real-claude check` saem da lista de uma vez: nenhum caminho
# abaixo (completo, --quick, filtro) os enxerga. Só o --real-claude os usa.
todos=() ; reais=()
for t in tests/test_*.py; do
  if grep -qE "$MARCADOR_REAL" "$t"; then reais+=("$t"); else todos+=("$t"); fi
done

# `nome_do_termo tests/test_x.py` → "x": o termo que roda aquele arquivo sozinho.
termo_de() { local b="${1##*/}" ; b="${b#test_}" ; echo "${b%.py}" ; }

# Termo que casa só arquivo marcado: exit 2 apontando para o --real-claude.
so_real() {
  local t
  for t in ${reais[@]+"${reais[@]}"}; do
    case "$t" in *"$1"*)
      echo "ERRO: '$1' casa só arquivo que roda com claude de verdade: $t"
      echo "  Ele não entra na suíte, nem no --quick, nem por filtro."
      echo "  Rode:  tests/run-all.sh --real-claude $(termo_de "$t")"
      return 0 ;;
    esac
  done
  return 1
}

if [ "$real" -eq 1 ]; then
  TETO="${CEPA_TEST_TIMEOUT:-2100}"
  # Verde por ausência é o que este runner mata: aqui a variável de pular não vale.
  unset CEPA_SKIP_REAL_CLAUDE
  if [ "${#reais[@]}" -eq 0 ]; then
    echo "ERRO: --real-claude não achou arquivo nenhum com a linha '# real-claude check' em tests/."
    echo "  Sem arquivo marcado não há o que rodar, e verde por ausência é pior que vermelho."
    exit 2
  fi
  if ! command -v claude >/dev/null 2>&1; then
    echo "ERRO: --real-claude precisa do \`claude\` no PATH e ele não está."
    echo "  Isto é erro e não skip de propósito: sem o claude o teste não provou nada."
    exit 2
  fi
  for termo in "$@"; do
    achou=0
    for t in "${reais[@]}"; do
      case "$t" in *"$termo"*) achou=1; break ;; esac
    done
    [ "$achou" -eq 0 ] && { echo "nenhum teste marcado '# real-claude check' casa: $termo"; exit 2; }
  done
  selecionados=()
  for t in "${reais[@]}"; do
    if [ "$#" -eq 0 ]; then selecionados+=("$t"); continue; fi
    for termo in "$@"; do
      case "$t" in *"$termo"*) selecionados+=("$t"); break ;; esac
    done
  done
  todos=("${selecionados[@]}")
  reais=()
  echo "real-claude: ${#todos[@]} arquivo(s)${*:+ (termos: $*)}"
else
  TETO="${CEPA_TEST_TIMEOUT:-900}"
  if [ "$rapido" -eq 1 ]; then
    marcados=()
    for t in "${todos[@]}"; do
      grep -qE "$MARCADOR" "$t" && marcados+=("$t")
    done
    if [ "${#marcados[@]}" -eq 0 ]; then
      echo "ERRO: --quick não achou arquivo nenhum com a linha '# repo-wide check' em tests/."
      echo "  Sem arquivo marcado não há o que rodar, e verde por ausência é pior que vermelho."
      exit 2
    fi
    for termo in "$@"; do
      achou=0
      for t in "${todos[@]}"; do
        case "$t" in *"$termo"*) achou=1; break ;; esac
      done
      if [ "$achou" -eq 0 ]; then
        so_real "$termo" && exit 2
        echo "nenhum teste casa: $termo" ; exit 2
      fi
    done
    selecionados=()
    for t in "${todos[@]}"; do
      if grep -qE "$MARCADOR" "$t"; then selecionados+=("$t"); continue; fi
      for termo in "$@"; do
        case "$t" in *"$termo"*) selecionados+=("$t"); break ;; esac
      done
    done
    todos=("${selecionados[@]}")
    cabecalho="quick: ${#marcados[@]} marcado(s)${*:+ + termos: $*} → ${#todos[@]} arquivo(s)"
  elif [ "$#" -gt 0 ]; then
    for termo in "$@"; do
      achou=0
      for t in "${todos[@]}"; do
        case "$t" in *"$termo"*) achou=1; break ;; esac
      done
      [ "$achou" -eq 0 ] && so_real "$termo" && exit 2
    done
    selecionados=()
    for t in "${todos[@]}"; do
      for termo in "$@"; do
        case "$t" in *"$termo"*) selecionados+=("$t"); break ;; esac
      done
    done
    # `${#arr[@]:-0}` é "bad substitution" no bash 5 (Linux): a linha morria, o
    # filtro não valia e a "repetição só dos que falharam" rodava a suíte inteira.
    [ "${#selecionados[@]}" -eq 0 ] && { echo "nenhum teste casa: $*"; exit 2; }
    todos=("${selecionados[@]}")
    cabecalho="filtro: $* → ${#todos[@]} arquivo(s)"
  else
    cabecalho=""
  fi
  [ -n "$cabecalho" ] && echo "$cabecalho"
  # Os marcados `# real-claude check` que o pedido selecionaria e ficam de fora:
  # uma linha por arquivo, que NÃO tem a forma "  - tests/x.py" (essa é a do
  # "com falha:" que o cepa-run lê).
  for t in ${reais[@]+"${reais[@]}"}; do
    # A suíte completa selecionaria todos; o --quick e o filtro, só os que um
    # termo casa.
    if [ "$rapido" -eq 1 ] || [ "$#" -gt 0 ]; then
      casa=0
      for termo in "$@"; do
        case "$t" in *"$termo"*) casa=1; break ;; esac
      done
      [ "$casa" -eq 0 ] && continue
    fi
    echo "fora desta rodada (claude de verdade): $t — para rodar: tests/run-all.sh --real-claude $(termo_de "$t")"
  done
fi

# ── separa as duas famílias ───────────────────────────────────────────────
scripts=() ; pytests=()
for t in "${todos[@]}"; do
  if grep -qE '^[[:space:]]*import pytest' "$t"; then pytests+=("$t"); else scripts+=("$t"); fi
done

# ── pytest ausente é erro, não skip ───────────────────────────────────────
tem_pytest=0
"$PYTHON" -m pytest --version >/dev/null 2>&1 && tem_pytest=1

if [ "${#pytests[@]}" -gt 0 ] && [ "$tem_pytest" -eq 0 ] && [ "${SKIP_PYTEST:-0}" != "1" ]; then
  echo
  echo "ERRO: ${#pytests[@]} arquivo(s) precisam do pytest e ele não está instalado em $PYTHON:"
  printf '  - %s\n' "${pytests[@]}"
  echo
  echo "  Instale:  $PYTHON -m pip install pytest"
  echo "  Ou rode a suíte sem eles, ASSUMINDO a lacuna:  SKIP_PYTEST=1 $0"
  echo
  echo "  Isto é erro e não skip de propósito: um teste que some sem avisar"
  echo "  deixa a suíte verde por ausência, que é pior do que vermelha."
  exit 2
fi

# ── roda ──────────────────────────────────────────────────────────────────
falhas=() ; rodados=0
duracoes=()   # "segundos arquivo", para o bloco "mais lentos:"
TIMEOUT_RC=124   # convenção do GNU timeout, devolvida por _run_with_timeout.py

echo
echo "── família script (${#scripts[@]}) ──"
# `${arr[@]+...}` é o guarda de array vazio: o bash 3.2 que vem no macOS trata
# "${arr[@]}" de um array vazio como variável não-definida sob `set -u` e aborta.
for t in ${scripts[@]+"${scripts[@]}"}; do
  inicio=$(date +%s)
  saida=$("$PYTHON" "$LIMITADOR" "$TETO" "$PYTHON" "$t" 2>&1) ; rc=$?
  seg=$(( $(date +%s) - inicio ))
  duracoes+=("$seg $t")
  rodados=$((rodados + 1))
  if [ "$rc" -eq 0 ]; then
    printf '  ok    %s  (%ss)\n' "$t" "$seg"
  elif [ "$rc" -eq "$TIMEOUT_RC" ]; then
    falhas+=("$t  [TIMEOUT ${TETO}s]")
    printf 'TIMEOUT %s  (passou de %ss e foi morto)  (%ss)\n' "$t" "$TETO" "$seg"
    printf '%s\n' "$saida" | tail -5 | sed 's/^/          /'
  else
    falhas+=("$t")
    printf 'FALHA   %s  (saída %d)  (%ss)\n' "$t" "$rc" "$seg"
    printf '%s\n' "$saida" | grep -E '^FAIL|failure|Error|Traceback' | sed 's/^/          /' | head -12
  fi
done

pulados_pytest=0
if [ "${#pytests[@]}" -gt 0 ]; then
  if [ "$tem_pytest" -eq 1 ]; then
    echo
    echo "── família pytest (${#pytests[@]}) ──"
    # Um pytest por arquivo (não uma chamada só): o teto vale por arquivo, e
    # assim o resumo nomeia exatamente qual travou em vez de acusar todos.
    for t in "${pytests[@]}"; do
      inicio=$(date +%s)
      saida=$("$PYTHON" "$LIMITADOR" "$TETO" "$PYTHON" -m pytest "$t" -q 2>&1) ; rc=$?
      seg=$(( $(date +%s) - inicio ))
      duracoes+=("$seg $t")
      rodados=$((rodados + 1))
      echo "  $t  (${seg}s)"
      if [ "$rc" -eq "$TIMEOUT_RC" ]; then
        falhas+=("$t  [TIMEOUT ${TETO}s]")
        printf 'TIMEOUT %s  (passou de %ss e foi morto)  (%ss)\n' "$t" "$TETO" "$seg"
        printf '%s\n' "$saida" | tail -5 | sed 's/^/          /'
      else
        printf '%s\n' "$saida" | tail -3 | sed 's/^/    /'
        [ "$rc" -ne 0 ] && falhas+=("$t")
      fi
    done
  else
    pulados_pytest=${#pytests[@]}
  fi
fi

# ── resumo: o que rodou E o que não rodou ─────────────────────────────────
echo
echo "─────────────────────────────────────────"
echo "arquivos rodados: $rodados de ${#todos[@]}"
if [ "${#duracoes[@]}" -gt 0 ]; then
  echo "mais lentos:"
  printf '%s\n' "${duracoes[@]}" | sort -rn -k1,1 | head -10 \
    | while read -r seg t; do printf '  %ss  %s\n' "$seg" "$t"; done
fi
if [ "$pulados_pytest" -gt 0 ]; then
  echo "NÃO rodados (SKIP_PYTEST=1, pytest ausente): $pulados_pytest"
  printf '  - %s\n' "${pytests[@]}"
fi
if [ "${#falhas[@]}" -gt 0 ]; then
  echo "com falha: ${#falhas[@]}"
  printf '  - %s\n' "${falhas[@]}"
  exit 1
fi
if [ "$pulados_pytest" -gt 0 ]; then
  echo "verde no que rodou — e a lacuna acima segue aberta."
  exit 0
fi
echo "tudo verde"
