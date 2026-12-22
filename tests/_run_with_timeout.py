#!/usr/bin/env python3
"""Roda um comando com teto de tempo, matando o grupo de processos inteiro.

    python3 tests/_run_with_timeout.py SEGUNDOS comando [args...]

Existe porque o macOS não traz `timeout` (GNU) e o bash é o 3.2. O comando roda
num grupo de processos próprio; ao estourar, o grupo todo recebe SIGKILL, então
os filhos que um teste de pty abre não sobrevivem como órfãos.

Saída: o código do comando, ou 124 se estourou o tempo (mesma convenção do GNU
timeout). stdout/stderr do comando passam direto.

Com CEPA_TEST_RUNNER_PID no ambiente (o run-all.sh passa o próprio pid), o
limitador também cobre o `kill -9` no runner: sai do grupo de processos dele e,
se o pai deixar de ser aquele pid, mata o grupo do comando e sai com 125. A
variável é removida antes de o comando subir. Sem ela nada muda (mesmo grupo,
Ctrl-C direto). Não alcança um processo que o comando mova para outra sessão ou
grupo, como no SIGTERM.
"""
import os
import signal
import subprocess
import sys
import time

TIMEOUT_RC = 124
ORPHAN_RC = 125
RUNNER_VAR = "CEPA_TEST_RUNNER_PID"
CHECK_EVERY = 0.5


def runner_pid(value):
    """O pid em `value`, ou None. Só vale pid > 1."""
    try:
        pid = int(value)
    except (TypeError, ValueError):
        return None
    return pid if pid > 1 else None


def kill_group(pid):
    """SIGKILL no grupo do comando que este limitador subiu; nunca 0, 1 ou -1."""
    if pid <= 1:
        return
    try:
        os.killpg(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def wait_watching(proc, segundos, runner):
    """`proc.wait` com teto; None se o runner sumiu antes de o comando acabar."""
    deadline = time.monotonic() + segundos
    while os.getppid() == runner:
        left = deadline - time.monotonic()
        try:
            return proc.wait(timeout=max(0, min(CHECK_EVERY, left)))
        except subprocess.TimeoutExpired:
            if left <= CHECK_EVERY:
                raise
    return None


def main(argv):
    if len(argv) < 3:
        print("uso: _run_with_timeout.py SEGUNDOS comando [args...]", file=sys.stderr)
        return 2
    segundos = float(argv[1])
    # pop: nenhum teste herda (testes sobem runners e chamam o limitador direto)
    runner = runner_pid(os.environ.pop(RUNNER_VAR, None))
    proc = None

    def matar_e_sair(signum, _frame):
        # um supervisor que mata o run-all.sh não pode deixar a sessão do teste órfã
        if proc is not None:
            kill_group(proc.pid)
        os._exit(128 + signum)

    signal.signal(signal.SIGTERM, matar_e_sair)
    signal.signal(signal.SIGHUP, matar_e_sair)
    # O run-all.sh sobe este limitador em segundo plano (vários arquivos por vez), e
    # o bash entrega a um job assim SIGINT e SIGQUIT IGNORADOS. Disposição "ignorado"
    # passa por exec: sem isto o teste herdaria um Ctrl-C que não faz nada, e um
    # teste de pty que manda \x03 ficaria esperando para sempre. Um handler (não
    # SIG_IGN) volta ao padrão no exec do filho, que é o que um teste espera. Tudo
    # isto vem ANTES do Popen: é no Popen que o filho herda a disposição.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    signal.signal(signal.SIGQUIT, matar_e_sair)
    if runner is not None:
        # fora do grupo do runner: um SIGKILL no grupo dele não leva o vigia junto
        os.setpgid(0, 0)
        if os.getppid() != runner:
            return ORPHAN_RC
    proc = subprocess.Popen(argv[2:], start_new_session=True)
    try:
        if runner is None:
            return proc.wait(timeout=segundos)
        rc = wait_watching(proc, segundos, runner)
        if rc is not None:
            return rc
        print(f"o runner (pid {runner}) sumiu: teste morto", file=sys.stderr)
        kill_group(proc.pid)
        proc.wait()
        return ORPHAN_RC
    except subprocess.TimeoutExpired:
        kill_group(proc.pid)
        proc.wait()
        return TIMEOUT_RC
    except KeyboardInterrupt:
        kill_group(proc.pid)
        raise


if __name__ == "__main__":
    sys.exit(main(sys.argv))
