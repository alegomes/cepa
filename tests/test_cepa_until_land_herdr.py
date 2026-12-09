#!/usr/bin/env python3
"""`cepa-run land --yes` reports its steps to the Herdr desktop app
(docs/spec/land-reporta-ao-herdr.md).

CS-1: in a terminal of the Herdr desktop app (a pseudo-terminal with
`HC_TERMINAL_ID`), the landing writes status `state=working` (OSC 7501) and the
titles (OSC 2) `<queue>: landing, merge`, `<queue>: landing, full build` and
`<queue>: landing, push`, in that order, each before the `[n/3]` line of its step;
in the cepa repo also `<queue>: landing, install`, after the push and before the
install. A landing started by the armed main run or by `cepa-run decide` keeps
their reporting and writes none of these.

Every case runs a real `cepa-until` night against a fake repo, then the landing
in a pty, and reads the bytes the command wrote to that terminal.
"""

import base64
import json
import os
import pty
import re
import select
import signal
import subprocess
import sys
import time
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, item, build_repo)
from test_cepa_until_land import night, with_origin  # noqa: E402
from test_cepa_until_land_install import (  # noqa: E402
    as_cepa_repo, night as cepa_night, other_run, last_install_in,
    alive_supervisor, calls)

# One escape sequence of either kind, or one `[n/3]` step line, in the order the
# terminal received them. The step is not anchored to the line start: the title
# and the status of a step are written on the line its `[n/3]` then prints on.
EVENT = re.compile(r"\x1b\]7501;([^\x1b]*)\x1b\\|\x1b\]2;([^\x1b]*)\x1b\\"
                   r"|\[(\d)/3\] |MARK:(merge|build|push|install)")


def events(out):
    """The output as a list of ('status', payload), ('title', text), ('step', n)
    and ('work', step): the mark the step's own work wrote (see `mark_the_work`)."""
    got = []
    for m in EVENT.finditer(out):
        if m.group(1) is not None:
            got.append(("status", m.group(1)))
        elif m.group(2) is not None:
            got.append(("title", m.group(2)))
        elif m.group(3) is not None:
            got.append(("step", m.group(3)))
        else:
            got.append(("work", m.group(4)))
    return got


def working(message):
    return ("status", "state=working:app=cepa-until:msg="
            + base64.b64encode(message.encode()).decode())


MARK = '[ -n "$MARK_TTY" ] && printf "%%s:%%s\\n" MARK %s > "$MARK_TTY"; true'


def mark_the_work(root, run_id, install=False):
    """Each step's own work writes `MARK:<step>` straight to the terminal the
    landing runs in (`$MARK_TTY`, the pty's path: git captures the hooks' output
    and the build runs in a session of its own, with no controlling terminal):
    the merge by a `pre-merge-commit` hook, the push by a `pre-push` hook, the
    full build by the run's recorded `verify` and, with `install`, the fake
    installer. The title of a step must reach the terminal before the work
    starts, not just before the `[n/3]` line that follows it."""
    hooks = root / ".git" / "hooks"
    for hook, step in (("pre-merge-commit", "merge"), ("pre-push", "push")):
        (hooks / hook).write_text("#!/bin/sh\n" + MARK % step + "\n")
        (hooks / hook).chmod(0o755)
    path = next((root / ".claude/programs/fila/until").glob(f"{run_id}.estado.json"))
    st = json.loads(path.read_text())
    st["verify"] = (MARK % "build") + "; " + st["verify"]
    path.write_text(json.dumps(st))
    if install:
        installer = root / "bin" / "install.sh"
        installer.write_text(installer.read_text().replace(
            "#!/bin/sh\n", "#!/bin/sh\n" + MARK % "install" + "\n", 1))
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit",
                        "-qm", "instalador marca", "bin/install.sh"], cwd=root,
                       check=True)


def on_pty(cmd, cwd, env, timeout=120):
    """Runs `cmd` on a fresh pty that is its controlling terminal, with the pty's
    path in `MARK_TTY`, and returns (exit code, everything the terminal received).
    The pty must already belong to the landing's session: the full build runs in
    a session of its own, and on macOS a session with no terminal that opens a
    free pty takes it as its own and the build never returns."""
    pid, fd = pty.fork()
    if pid == 0:
        os.chdir(cwd)
        os.execve(cmd[0], cmd, dict(env, MARK_TTY=os.ttyname(0)))
    out, end = b"", time.time() + timeout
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
    if time.time() >= end:
        os.kill(pid, 9)
    _, st = os.waitpid(pid, 0)
    os.close(fd)
    return os.waitstatus_to_exitcode(st), out.decode(errors="replace")


def land_on_hc_terminal(root, run_id, **extra):
    env = dict(os.environ)
    env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
    env["HC_TERMINAL_ID"] = "t7"
    env.update(extra)
    for k in [k for k, v in env.items() if v is None]:  # None drops the variable
        del env[k]
    return on_pty([sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
                   "--repo", str(root), "--yes"], str(root), env)


def before(seq, first, second):
    return first in seq and second in seq and seq.index(first) < seq.index(second)


def test_cs1_green_landing_names_each_step_before_its_line():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        mark_the_work(root, run_id)
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-1: o pouso sai 0", code == 0, out)
        ev = events(out)
        titles = [x for k, x in ev if k == "title"]
        check("CS-1: os títulos são merge, full build, push, nesta ordem",
              titles[:3] == ["fila: landing, merge", "fila: landing, full build",
                             "fila: landing, push"], str(titles))
        check("CS-1: fora do repo do cepa, sem título de install",
              "fila: landing, install" not in titles, str(titles))
        for step, n, work in (("merge", "1", "merge"), ("full build", "2", "build"),
                              ("push", "3", "push")):
            message = f"fila: landing, {step}"
            check(f"CS-1: o trabalho de {step} marcou o terminal",
                  ("work", work) in ev, str(ev))
            check(f"CS-1: título `{message}` antes do trabalho da etapa",
                  before(ev, ("title", message), ("work", work)), str(ev))
            check(f"CS-1: status working de `{message}` antes do trabalho da etapa",
                  before(ev, working(message), ("work", work)), str(ev))
            check(f"CS-1: título `{message}` antes da linha [{n}/3]",
                  before(ev, ("title", message), ("step", n)), str(ev))
            check(f"CS-1: status working de `{message}` antes da linha [{n}/3]",
                  before(ev, working(message), ("step", n)), str(ev))
            if n != "1":
                prev = str(int(n) - 1)
                check(f"CS-1: título `{message}` depois da linha [{prev}/3]",
                      before(ev, ("step", prev), ("title", message)), str(ev))


def test_cs1_cepa_repo_also_names_the_install():
    with tempfile.TemporaryDirectory() as tmp:
        root = as_cepa_repo(build_repo(tmp, [item("a1")]))
        with_origin(root)
        run_id, _, _ = cepa_night(root)
        mark_the_work(root, run_id, install=True)
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-1: o pouso no repo do cepa sai 0", code == 0, out)
        ev = events(out)
        message = "fila: landing, install"
        check("CS-1: título `fila: landing, install` depois da linha [3/3]",
              before(ev, ("step", "3"), ("title", message)), str(ev))
        check("CS-1: com status working",
              before(ev, ("step", "3"), working(message)), str(ev))
        check("CS-1: o instalador marcou o terminal", ("work", "install") in ev,
              str(ev))
        check("CS-1: título de install antes do instalador rodar",
              before(ev, ("title", message), ("work", "install")), str(ev))
        check("CS-1: status working de install antes do instalador rodar",
              before(ev, working(message), ("work", "install")), str(ev))
        titles = [x for k, x in ev if k == "title"]
        check("CS-1: install é o quarto título",
              titles[:4] == ["fila: landing, merge", "fila: landing, full build",
                             "fila: landing, push", message], str(titles))


def last(ev, kind):
    seen = [x for k, x in ev if k == kind]
    return seen[-1] if seen else None


def test_cs2_green_landing_ends_in_done():
    """CS-2: the landing that went through leaves the row in Done: the last status
    is `state=done` and the last title `<queue>: landed`, after the push."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-2: o pouso sai 0", code == 0, out)
        ev = events(out)
        done = ("status", "state=done:app=cepa-until:msg="
                + base64.b64encode(b"fila: landed").decode())
        check("CS-2: o último status é done com `fila: landed`",
              last(ev, "status") == done[1], str(ev))
        check("CS-2: o último título é `fila: landed`",
              last(ev, "title") == "fila: landed", str(ev))
        check("CS-2: o Done vem depois da linha [3/3]",
              before(ev, ("step", "3"), done)
              and before(ev, ("step", "3"), ("title", "fila: landed")), str(ev))
        # `landed at HH:MM` prints right after the run is recorded `aterrissado`:
        # a Done written before that record would claim a landing not yet saved.
        landed_line = out.find("landed at ")
        check("CS-2: o Done vem depois do pouso gravado (linha `landed at`)",
              0 <= landed_line < out.find("\x1b]7501;state=done")
              and landed_line < out.find("\x1b]2;fila: landed"), out)


def test_cs2_red_landing_never_says_landed():
    """A landing that stopped (red build) does not write the Done row."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        path = next((root / ".claude/programs/fila/until").glob(f"{run_id}.estado.json"))
        st = json.loads(path.read_text())
        st["verify"] = "false"
        path.write_text(json.dumps(st))
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-2: build vermelho sai 5", code == 5, out)
        check("CS-2: sem state=done nem `fila: landed`",
              "state=done" not in out and "fila: landed" not in out, out)


def blocked(message):
    return ("status", "state=blocked:app=cepa-until:msg="
            + base64.b64encode(message.encode()).decode())


def set_verify(root, run_id, verify):
    path = next((root / ".claude/programs/fila/until").glob(f"{run_id}.estado.json"))
    st = json.loads(path.read_text())
    st["verify"] = verify
    path.write_text(json.dumps(st))


def check_needs_you(label, code, out, want_code, message):
    """The landing stopped with today's exit code, and its last status is
    `state=blocked` with `message`, its last title `message`."""
    check(f"CS-3 {label}: sai {want_code}, o código de hoje", code == want_code,
          f"{code}\n{out}")
    ev = events(out)
    check(f"CS-3 {label}: o último status é blocked com `{message}`",
          last(ev, "status") == blocked(message)[1], str(ev))
    check(f"CS-3 {label}: o último título é `{message}`",
          last(ev, "title") == message, str(ev))
    check(f"CS-3 {label}: nunca diz landed", "fila: landed" not in out, out)


def test_cs3_a_merge_conflict_needs_you():
    from test_cepa_until_land import commit
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        commit(root, "a1.txt", "outro conteudo", "main mexeu no a1.txt")
        code, out = land_on_hc_terminal(root, run_id)
        check_needs_you("(a) conflito", code, out, 4,
                        "fila: landing stopped, merge conflict")


def test_cs3_a_merge_that_fails_without_conflict_needs_you():
    """A merge git refuses with no conflicted file (here a `pre-merge-commit` hook
    that says no) stops the landing like a conflict does, exit 3 as today."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        hook = root / ".git" / "hooks" / "pre-merge-commit"
        hook.write_text("#!/bin/sh\necho recusado >&2\nexit 1\n")
        hook.chmod(0o755)
        code, out = land_on_hc_terminal(root, run_id)
        check_needs_you("(a) merge falhou sem conflito", code, out, 3,
                        "fila: landing stopped, merge failed")


def test_cs3_b_red_build_needs_you():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        set_verify(root, run_id, "false")
        code, out = land_on_hc_terminal(root, run_id)
        check_needs_you("(b) build vermelho", code, out, 5,
                        "fila: landing stopped, build RED")


def test_cs3_c_refused_push_needs_you():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        hook = root / ".git" / "hooks" / "pre-push"
        hook.write_text("#!/bin/sh\necho recusado >&2\nexit 1\n")
        hook.chmod(0o755)
        code, out = land_on_hc_terminal(root, run_id)
        check_needs_you("(c) push recusado", code, out, 6,
                        "fila: landing stopped, push failed")


def signal_during_the_build(sig):
    """A landing whose full build hangs (it records its pid and sleeps); once the
    build's mark reaches the terminal, the landing gets `sig`. Returns (the
    landing's wait status, everything the terminal received). The build, in a
    session of its own, is killed by the test afterwards."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        pidfile = Path(tmp) / "build.pid"
        set_verify(root, run_id, f"echo $$ > {pidfile}; " + (MARK % "build")
                   + "; sleep 60")
        env = dict(os.environ)
        env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
        env["HC_TERMINAL_ID"] = "t7"
        cmd = [sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
               "--repo", str(root), "--yes"]
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(str(root))
            os.execve(cmd[0], cmd, dict(env, MARK_TTY=os.ttyname(0)))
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
        check("CS-3: o sinal chegou durante o build", sent, out.decode(errors="replace"))
        return st, out.decode(errors="replace")


def test_cs3_d_sigterm_during_the_build_needs_you():
    st, out = signal_during_the_build(signal.SIGTERM)
    check("CS-3 (d): o pouso morre do SIGTERM, como hoje",
          os.WIFSIGNALED(st) and os.WTERMSIG(st) == signal.SIGTERM, f"{st}\n{out}")
    ev = events(out)
    message = "fila: landing stopped by SIGTERM"
    check("CS-3 (d): o último status é blocked com `fila: landing stopped by SIGTERM`",
          last(ev, "status") == blocked(message)[1], str(ev))
    check("CS-3 (d): o último título é `fila: landing stopped by SIGTERM`",
          last(ev, "title") == message, str(ev))


def test_cs3_e_ctrl_c_during_the_build_drops_the_row():
    st, out = signal_during_the_build(signal.SIGINT)
    check("CS-3 (e): Ctrl+C sai 130, como hoje",
          os.WIFEXITED(st) and os.WEXITSTATUS(st) == 130, f"{st}\n{out}")
    ev = events(out)
    check("CS-3 (e): passou pelo título do build antes",
          ("title", "fila: landing, full build") in ev, str(ev))
    check("CS-3 (e): o último status é state=clear",
          last(ev, "status") == "state=clear", str(ev))
    check("CS-3 (e): o último título é vazio", last(ev, "title") == "", str(ev))
    check("CS-3 (e): sem blocked", "state=blocked" not in out, out)


def test_cs3_sigterm_handler_only_where_the_landing_reports():
    """The SIGTERM handler is installed only for a landing that reports on its own
    and only over the default handler; it is put back after."""
    from test_cepa_until_land_steps import cepa_until_module
    mod = cepa_until_module()
    prev = signal.getsignal(signal.SIGTERM)
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        restore = mod.land_sigterm_report({})
        check("instala o handler no pouso solto",
              signal.getsignal(signal.SIGTERM) is not signal.SIG_DFL)
        restore()
        check("...e devolve o padrão depois",
              signal.getsignal(signal.SIGTERM) is signal.SIG_DFL)
        for flag in ("_herdr_armed", "_hc_asking", "_decide_landing"):
            setattr(mod, flag, True)
            mod.land_sigterm_report({})
            setattr(mod, flag, False)
            check(f"com {flag}, não instala",
                  signal.getsignal(signal.SIGTERM) is signal.SIG_DFL)
        mod.cmd_land(["sem-barra"])
        check("cmd_land devolve o handler padrão ao sair",
              signal.getsignal(signal.SIGTERM) is signal.SIG_DFL)
    finally:
        signal.signal(signal.SIGTERM, prev)


def test_cs1_landing_inside_the_run_or_decide_keeps_their_reporting():
    """A landing the armed main run (`--auto-land`) or `cepa-run decide` started
    writes none of the landing's titles: those two report on their own."""
    from test_cepa_until_land_steps import cepa_until_module
    mod = cepa_until_module()
    written = []
    mod._hc_write = written.append
    mod.land_step_report("fila", "merge")
    check("fora da run e do decide, escreve título e status", len(written) == 2,
          str(written))
    written.clear()
    mod.land_install_waits_report("fila")
    check("CS-4: fora da run e do decide, o aviso da instalação escreve título "
          "e status", len(written) == 2, str(written))
    for flag in ("_herdr_armed", "_hc_asking", "_decide_landing"):
        written.clear()
        setattr(mod, flag, True)
        mod.land_step_report("fila", "merge")
        mod.land_done_report("fila")
        mod.land_stopped_report("fila", ", build RED")
        mod.land_clear_report()
        mod.land_install_waits_report("fila")
        setattr(mod, flag, False)
        check(f"com {flag}, não escreve nada", written == [], str(written))


def test_cs1_decide_lands_without_step_reports_even_without_its_questions():
    """The landing `decide` runs is silent on its own, also when `decide` does not
    report (`_hc_asking` is only set with stdin and stdout a terminal): the flag is
    up while `_cmd_land` runs and down after it, whatever the landing returned."""
    from test_cepa_until_land_steps import cepa_until_module
    mod = cepa_until_module()
    seen = []

    def fake_land(argv, wrote):
        seen.append((list(argv), mod._decide_landing, mod._hc_asking))
        return 0
    mod._cmd_land = fake_land
    state = {"estado": "esperando-dono",
             "acoes": [{"id": "aterrissar", "frase": "funde", "destino": "main"}]}
    mod.decide(Path("/nao/existe"), "fila", "run1", state, [], {},
               question=lambda prompt: "y", output=lambda *a, **k: None)
    check("decide chamou o pouso uma vez", len(seen) == 1, str(seen))
    argv, flag, asking = seen[0] if seen else ([], None, None)
    check("o pouso do decide roda com --yes", "--yes" in argv, str(argv))
    check("...com _decide_landing ligado, sem depender de _hc_asking",
          flag is True and asking is False, str(seen))
    check("...e desligado depois", mod._decide_landing is False)


WAITS = "fila: landed, install waits for you"


def check_install_waits(label, code, out):
    """CS-4: merge, build and push green, the install left for the owner: exit 0,
    last status `state=blocked` and last title `<queue>: landed, install waits for
    you`, written after the landing is recorded; never the plain Done."""
    check(f"CS-4 {label}: o pouso sai 0", code == 0, f"{code}\n{out}")
    ev = events(out)
    check(f"CS-4 {label}: o último status é blocked com `{WAITS}`",
          last(ev, "status") == blocked(WAITS)[1], str(ev))
    check(f"CS-4 {label}: o último título é `{WAITS}`",
          last(ev, "title") == WAITS, str(ev))
    check(f"CS-4 {label}: nunca escreve state=done",
          "state=done" not in out, out)
    landed_line = out.find("landed at ")
    check(f"CS-4 {label}: o aviso vem depois do pouso gravado (linha `landed at`)",
          0 <= landed_line < out.find("\x1b]2;" + WAITS), out)


def cepa_landing(tmp):
    root = as_cepa_repo(build_repo(tmp, [item("a1")]))
    with_origin(root)
    run_id, _, _ = cepa_night(root)
    home = Path(tmp) / "home"
    home.mkdir()
    return root, run_id, home


def test_cs4_install_rolled_back_waits_for_you():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, home = cepa_landing(tmp)
        code, out = land_on_hc_terminal(root, run_id, HOME=str(home),
                                        FAKE_INSTALL_EXIT="1")
        check("CS-4 (desfeita): o instalador rodou e o --rollback também",
              [c.get("args") for c in calls(root)] == [[], ["--rollback"]],
              str(calls(root)))
        check_install_waits("(desfeita)", code, out)


def test_cs4_rollback_that_also_failed_waits_for_you():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, home = cepa_landing(tmp)
        code, out = land_on_hc_terminal(root, run_id, HOME=str(home),
                                        FAKE_INSTALL_EXIT="1",
                                        FAKE_ROLLBACK_EXIT="3")
        check_install_waits("(rollback também falhou)", code, out)


def test_cs4_install_skipped_for_a_live_run_waits_for_you():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, home = cepa_landing(tmp)
        other_tree = Path(tmp) / "worktrees" / "outra-rodada"
        alive = alive_supervisor()
        try:
            other_run(root, other_tree, alive.pid)
            last_install_in(home, other_tree)
            code, out = land_on_hc_terminal(root, run_id, HOME=str(home))
        finally:
            alive.kill()
            alive.wait()
        check("CS-4 (adiada): o instalador não foi chamado", calls(root) == [],
              str(calls(root)))
        check_install_waits("(adiada)", code, out)


def test_cs4_outside_a_herdr_terminal_writes_nothing():
    """The same rolled-back install in a pseudo-terminal without `HC_TERMINAL_ID`:
    not one byte of status or title."""
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, home = cepa_landing(tmp)
        code, out = land_on_hc_terminal(root, run_id, HOME=str(home),
                                        FAKE_INSTALL_EXIT="1",
                                        HC_TERMINAL_ID=None)
        check("CS-4 (sem Herdr): o pouso sai 0", code == 0, out)
        check("CS-4 (sem Herdr): o rollback rodou",
              [c.get("args") for c in calls(root)] == [[], ["--rollback"]],
              str(calls(root)))
        check("CS-4 (sem Herdr): nenhum OSC 7501 nem OSC 2",
              "\x1b]7501;" not in out and "\x1b]2;" not in out, out)


def test_cs4_green_install_still_ends_in_done():
    """The control: in the cepa repo an install that went through ends in the plain
    Done of CS-2, never in "Needs you"."""
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, home = cepa_landing(tmp)
        code, out = land_on_hc_terminal(root, run_id, HOME=str(home))
        check("CS-4 (instalada): o pouso sai 0", code == 0, out)
        ev = events(out)
        check("CS-4 (instalada): o instalador rodou uma vez, sem --rollback",
              [c.get("args") for c in calls(root)] == [[]], str(calls(root)))
        check("CS-4 (instalada): o último título é `fila: landed`",
              last(ev, "title") == "fila: landed", str(ev))
        check("CS-4 (instalada): o último status é done",
              (last(ev, "status") or "").startswith("state=done"), str(ev))
        check("CS-4 (instalada): sem `install waits for you`", WAITS not in out, out)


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
