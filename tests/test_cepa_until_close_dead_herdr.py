#!/usr/bin/env python3
"""`cepa-run close-dead --yes` reports around its full build to the Herdr desktop
app the way a landing does (docs/spec/land-reporta-ao-herdr.md, CS-5).

In a terminal of the Herdr desktop app (a pseudo-terminal with `HC_TERMINAL_ID`),
the closing writes status `state=working` and title `<queue>: closing, full build`
before the build; on green the last status is `state=done` and the last title
`<queue>: run closed, waiting to land`; on red, `state=blocked` and
`<queue>: closing stopped, build RED`. A SIGTERM during the build ends in "Needs
you" and a Ctrl+C drops the row, like the landing (spec, "Decided without asking").
A closing with no build (a run that died before its first commit) writes nothing.

Every case rewinds a real `cepa-until` night to a dead supervisor, then runs
`close-dead` in a pty and reads the bytes the command wrote to that terminal.
"""

import os
import pty
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import CEPA_UNTIL, FAILURES, check  # noqa: E402
from test_cepa_until_dead_supervisor import (  # noqa: E402
    night_that_died, night_that_died_without_commits, run_of, state)
from test_cepa_until_land_herdr import (  # noqa: E402
    MARK, events, last, on_pty, working, blocked, before)
from test_cepa_until_run_branch import VERIFY  # noqa: E402

import base64  # noqa: E402

GREEN = "fila: run closed, waiting to land"
RED = "fila: closing stopped, build RED"
STEP = "fila: closing, full build"


def done(message):
    return ("status", "state=done:app=cepa-until:msg="
            + base64.b64encode(message.encode()).decode())


def cmd(root, run_id, *extra):
    return [sys.executable, str(CEPA_UNTIL), "close-dead", f"fila/{run_id}",
            "--repo", str(root), *extra]


def env_for(root, **extra):
    env = dict(os.environ)
    env["CEPA_WORKTREE_HOME"] = str(root.parent / "worktrees")
    env["HC_TERMINAL_ID"] = "t7"
    env.update(extra)
    for k in [k for k, v in env.items() if v is None]:  # None drops the variable
        del env[k]
    return env


def close_on_hc_terminal(root, run_id, *extra, **env):
    return on_pty(cmd(root, run_id, *extra), str(root), env_for(root, **env))


def marked(verify):
    """The run's build writes `MARK:build` straight to the terminal first: the
    title has to reach the terminal before the build starts."""
    return (MARK % "build") + "; " + verify


def test_cs5_green_close_dead_reports_working_then_done():
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died(tmp, verify=marked(VERIFY))
        code, out = close_on_hc_terminal(root, run_of(start), "--yes")
        check("CS-5 verde: sai 0", code == 0, out)
        ev = events(out)
        check("CS-5 verde: `working` com `fila: closing, full build` antes do build",
              before(ev, working(STEP), ("work", "build"))
              and before(ev, ("title", STEP), ("work", "build")), str(ev))
        check("CS-5 verde: o último status é done com o texto do fechamento",
              last(ev, "status") == done(GREEN)[1], str(ev))
        check("CS-5 verde: o último título é `fila: run closed, waiting to land`",
              last(ev, "title") == GREEN, str(ev))
        # The Done comes after the state is written (`esperando-dono` printed).
        check("CS-5 verde: o Done vem depois do estado gravado",
              0 <= out.find("esperando-dono") < out.find("\x1b]7501;state=done"),
              out)
        check("CS-5 verde: o estado ficou esperando-dono",
              state(root).get("estado") == "esperando-dono", str(state(root)))


def test_cs5_red_close_dead_needs_you():
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died(tmp, verify=marked("false"))
        code, out = close_on_hc_terminal(root, run_of(start), "--yes")
        check("CS-5 vermelho: sai 1, como hoje", code == 1, out)
        ev = events(out)
        check("CS-5 vermelho: passou pelo `working` do build",
              before(ev, working(STEP), ("work", "build")), str(ev))
        check("CS-5 vermelho: o último status é blocked com `build RED`",
              last(ev, "status") == blocked(RED)[1], str(ev))
        check("CS-5 vermelho: o último título é `fila: closing stopped, build RED`",
              last(ev, "title") == RED, str(ev))
        check("CS-5 vermelho: nunca diz `run closed`", GREEN not in out, out)
        check("CS-5 vermelho: o estado não mudou",
              state(root).get("estado") == "rodando", str(state(root)))


def signal_during_the_build(sig):
    """A closing whose full build hangs; once the build's mark reaches the
    terminal, `close-dead` gets `sig`. Returns (wait status, terminal bytes)."""
    with tempfile.TemporaryDirectory() as tmp:
        pidfile = Path(tmp) / "build.pid"
        root, start = night_that_died(
            tmp, verify=f"echo $$ > {pidfile}; " + (MARK % "build") + "; sleep 60")
        argv = cmd(root, run_of(start), "--yes")
        env = env_for(root)
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(str(root))
            os.execve(argv[0], argv, dict(env, MARK_TTY=os.ttyname(0)))
        out, sent, end = b"", False, time.time() + 120
        try:
            while time.time() < end:
                r, _, _ = select.select([fd], [], [], 0.5)
                if r:
                    try:
                        chunk = os.read(fd, 4096)
                    except OSError:
                        break
                    if not chunk:
                        break
                    out += chunk
                if not sent and b"MARK:build" in out:
                    os.kill(pid, sig)
                    sent = True
            if time.time() >= end:
                os.kill(pid, 9)
            _, st = os.waitpid(pid, 0)
            os.close(fd)
        finally:
            try:
                os.killpg(int(pidfile.read_text().strip()), 9)
            except (OSError, ValueError):
                pass
        check("CS-5: o sinal chegou durante o build", sent,
              out.decode(errors="replace"))
        return st, out.decode(errors="replace")


def test_cs5_sigterm_during_the_build_needs_you():
    st, out = signal_during_the_build(signal.SIGTERM)
    check("CS-5 SIGTERM: o close-dead morre do SIGTERM, como hoje",
          os.WIFSIGNALED(st) and os.WTERMSIG(st) == signal.SIGTERM, f"{st}\n{out}")
    ev = events(out)
    message = "fila: closing stopped by SIGTERM"
    check("CS-5 SIGTERM: o último status é blocked com `closing stopped by SIGTERM`",
          last(ev, "status") == blocked(message)[1], str(ev))
    check("CS-5 SIGTERM: o último título é o mesmo texto",
          last(ev, "title") == message, str(ev))


def test_cs5_ctrl_c_during_the_build_drops_the_row():
    st, out = signal_during_the_build(signal.SIGINT)
    check("CS-5 Ctrl+C: sai 130",
          os.WIFEXITED(st) and os.WEXITSTATUS(st) == 130, f"{st}\n{out}")
    ev = events(out)
    check("CS-5 Ctrl+C: passou pelo título do build", ("title", STEP) in ev, str(ev))
    check("CS-5 Ctrl+C: o último status é state=clear",
          last(ev, "status") == "state=clear", str(ev))
    check("CS-5 Ctrl+C: o último título é vazio", last(ev, "title") == "", str(ev))
    check("CS-5 Ctrl+C: sem blocked", "state=blocked" not in out, out)


def test_cs5_close_dead_without_a_build_writes_nothing():
    """A run that died before its first commit has no build: the closing is
    immediate and writes neither status nor title."""
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died_without_commits(tmp)
        code, out = close_on_hc_terminal(root, run_of(start), "--yes")
        check("CS-5 sem build: sai 0", code == 0, out)
        check("CS-5 sem build: nem OSC 7501 nem OSC 2",
              "\x1b]7501;" not in out and "\x1b]2;" not in out, repr(out))


def test_cs5_silent_without_yes_piped_or_outside_herdr():
    """The guard of CS-7 for `close-dead`: without `--yes`, with stdout piped and
    in a pty without `HC_TERMINAL_ID`, not one byte of status or title."""
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died(tmp)
        code, out = close_on_hc_terminal(root, run_of(start))
        check("sem --yes: sai 0 e não escreve nada",
              code == 0 and "\x1b]7501;" not in out and "\x1b]2;" not in out,
              repr(out))
        check("sem --yes: mostrou o plano e não fechou o run",
              "nothing was done" in out and "--yes" in out
              and state(root).get("estado") != "esperando-dono", repr(out))
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died(tmp)
        p = subprocess.run(cmd(root, run_of(start), "--yes"), cwd=str(root),
                           env=env_for(root), capture_output=True, text=True,
                           timeout=120)
        check("stdout em pipe: fecha e não escreve nada",
              p.returncode == 0 and "\x1b]" not in p.stdout, repr(p.stdout))
        check("stdout em pipe: o run foi fechado de verdade",
              "esperando-dono" in p.stdout
              and state(root).get("estado") == "esperando-dono", repr(p.stdout))
    with tempfile.TemporaryDirectory() as tmp:
        root, start = night_that_died(tmp)
        code, out = close_on_hc_terminal(root, run_of(start), "--yes",
                                         HC_TERMINAL_ID=None)
        check("pty sem HC_TERMINAL_ID: fecha e não escreve nada",
              code == 0 and "\x1b]7501;" not in out and "\x1b]2;" not in out,
              repr(out))
        check("pty sem HC_TERMINAL_ID: o run foi fechado de verdade",
              "esperando-dono" in out
              and state(root).get("estado") == "esperando-dono", repr(out))


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print(f"\nok: {len(tests)} testes")


if __name__ == "__main__":
    main()
