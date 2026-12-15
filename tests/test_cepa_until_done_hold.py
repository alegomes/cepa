#!/usr/bin/env python3
"""A run that ends with nothing for the owner stays open in Done until Enter
(CS-1 of docs/spec/run-termina-em-done-no-herdr.md).

Why: herdr-core keeps a terminal's status only while the program that wrote it is in
the foreground, so a run that exits right after writing `state=done` drops its row.

Every case drives a REAL `common/bin/cepa-run q ...` process (the dispatcher
`common/bin/cepa run` just execs it; the neighbors call `cepa-run` directly, so
do we) with a fake `claude`, stdin and stdout on the same pseudo-terminal and
`HC_TERMINAL_ID=t9`. The queue is named `q`, so the title is literally `q: finished`.
Every wait has a hard timeout; on timeout the process group is killed.
"""

import base64
import os
import pty
import re
import select
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, fake_claude, item, CEPA_UNTIL  # noqa: E402
from test_cepa_until_run_branch import WORKS, VERIFY, git  # noqa: E402
from test_cepa_until_land import with_origin  # noqa: E402

SEQ_7501 = re.compile(r"\033\]7501;([^\033]*)\033\\")
SEQ_TITLE = re.compile(r"\033\]2;([^\033]*)\033\\")


# The spec's anchor "Run now: nothing" is no longer printed by a real run: `closing_block`
# (the only place that writes "Run now:") has no caller since fechamento-do-run-por-sessao
# CS-2; a run ends with "Delivered / Stuck / Closing session" lines, then the closing
# session, then `herdr_release`. So the summary is anchored on its last line.
SUMMARY = "Stuck: 0 item(s)"


HOLD_LINE = "Press Enter to close; the Herdr panel keeps this run until then."
ANSI = re.compile(r"\033\][^\033\007]*(?:\033\\|\007)|\033\[[0-?]*[ -/]*[@-~]")


def visible_lines(out):
    """What the owner sees: the output without OSC/CSI sequences, as non-empty lines."""
    text = ANSI.sub("", out).replace("\r\n", "\n").replace("\r", "\n")
    return [ln for ln in text.split("\n") if ln.strip()]


def check_hold_line(label, r):
    """CS-3: the last visible line before the wait is the hold line, shown once."""
    lines = visible_lines(r.out)
    check(f"{label}: a última linha visível antes da espera é a linha da espera",
          bool(lines) and lines[-1] == HOLD_LINE, repr(lines[-2:]))
    check(f"{label}: a linha da espera aparece uma só vez", lines.count(HOLD_LINE) == 1,
          str(lines.count(HOLD_LINE)))


def check_no_hold_line(label, text):
    check(f"{label}: a linha da espera não aparece", HOLD_LINE not in text,
          repr(text[-300:]))


def check_reached_the_summary(label, text):
    """CS-5 is "exits right after the summary": an exit before the run reached its end
    (a crash at launch, a refused argument) must not pass for a run that did not hold."""
    check(f"{label}: a run chegou ao fim (o resumo foi impresso)", SUMMARY in text,
          repr(text[-300:]))


def b64(text):
    return base64.b64encode(text.encode()).decode()


def build_queue(tmp, items=None):
    """A git repo with the queue `q` (one item unless `items` says otherwise) and an
    origin, so `--auto-land` lands the run and nothing is left for the owner."""
    root = Path(tmp) / "repo"
    d = root / ".claude" / "programs" / "q"
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": "single-track", "program": "q",
            "source": "teste", "items": items or [item("a1")]}
    (d / "plan.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                 encoding="utf-8")
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "base"], cwd=root, check=True)
    with_origin(root)
    return root, d / "plan.yaml"


# The item takes a while, so a key or a signal can arrive while it is in flight.


def slow(seconds):
    return f"time.sleep({seconds})\n" + WORKS


# What the screen shows once the item's `claude` is running.
IN_FLIGHT = "claude rodando"


class Run:
    """The run on a pty. `hc`: the value of `HC_TERMINAL_ID` (None leaves it unset,
    "" sets it empty). `stdin`: "tty" (the same pty), "devnull" or "pipe" (a pipe
    nobody writes to or closes while the run lives). `stdout_tty=False` sends stdout
    to a file and keeps stdin on the pty (the shape of `cepa run q > log`). `body` is
    the fake `claude`; `items` the queue. `analysis` leaves the end analysis on (the
    fake `claude` answers it), `auto_land=False` drops `--auto-land`, `extra` adds
    arguments and `env_extra` environment; `closing` is what the fake does as the
    closing session (indented python). `.out` collects what reached the pty."""

    def __init__(self, tmp, hc="t9", stdin="tty", stdout_tty=True, body=WORKS,
                 items=None, analysis=False, auto_land=True, extra=(), env_extra=None,
                 closing=None):
        root, plan = build_queue(tmp, items)
        binv = fake_claude(tmp, body)
        if closing:
            # What the fake `claude` does when it is the closing session (by default it
            # records the call and leaves).
            script = binv / "claude"
            leaves = "if any('/common:run-close' in a for a in ARGS):\n    sys.exit(0)\n"
            text = script.read_text(encoding="utf-8")
            assert leaves in text, "the fake `claude` no longer leaves on run-close"
            script.write_text(text.replace(
                leaves, leaves.replace("    sys.exit(0)\n", closing + "    sys.exit(0)\n")),
                encoding="utf-8")
        env = dict(os.environ)
        for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH", "HC_TERMINAL_ID"):
            env.pop(k, None)
        if hc is not None:
            env["HC_TERMINAL_ID"] = hc
        env.update(PATH=f"{binv}:{env['PATH']}", FAKE_PLANO=str(plan),
                   FAKE_CHAMADAS=str(Path(tmp) / "chamadas.jsonl"),
                   CEPA_WORKTREE_HOME=str(Path(tmp) / "worktrees"),
                   CEPA_RUN_READER="off")
        env.update(env_extra or {})
        argv = [sys.executable, str(CEPA_UNTIL), "q", "--repo", str(root),
                "--for", "2h", "--verify", VERIFY, *extra]
        if not analysis:
            argv.append("--no-analysis")
        if auto_land:
            argv.append("--auto-land")
        self.master, slave = pty.openpty()
        self.pipe = self.file = None
        if stdin == "pipe":
            read_end, self.pipe = os.pipe()
        self.file_path = Path(tmp) / "stdout.txt"
        if not stdout_tty:
            self.file = open(self.file_path, "wb")
        self.proc = subprocess.Popen(
            argv,
            stdin={"tty": slave, "devnull": subprocess.DEVNULL}.get(stdin)
            if stdin != "pipe" else read_end,
            stdout=slave if stdout_tty else self.file,
            stderr=slave, env=env, start_new_session=True)
        os.close(slave)
        if stdin == "pipe":
            os.close(read_end)
        self.buf = b""

    @property
    def out(self):
        return self.buf.decode("utf-8", "replace")

    def pump(self, seconds):
        """Read the pty for `seconds` (stops early on EOF)."""
        end = time.time() + seconds
        while time.time() < end:
            r, _, _ = select.select([self.master], [], [], 0.1)
            if r:
                try:
                    data = os.read(self.master, 65536)
                except OSError:
                    return
                if not data:
                    return
                self.buf += data

    def until(self, needle, timeout=90):
        end = time.time() + timeout
        while time.time() < end and needle not in self.out:
            self.pump(0.2)
            if self.proc.poll() is not None:
                self.pump(0.5)
                break
        return needle in self.out

    def wait_exit(self, timeout):
        """Exit code, or None (and the group is killed) when it did not exit."""
        end = time.time() + timeout
        while time.time() < end:
            self.pump(0.1)
            if self.proc.poll() is not None:
                self.pump(0.3)
                return self.proc.returncode
        self.kill()
        return None

    def kill(self):
        try:
            os.killpg(self.proc.pid, signal.SIGKILL)
        except OSError:
            pass
        self.proc.wait()

    def close(self):
        if self.proc.poll() is None:
            self.kill()
        os.close(self.master)
        if self.pipe is not None:
            os.close(self.pipe)
        if self.file is not None:
            self.file.close()


def last_ones(out):
    seqs, titles = SEQ_7501.findall(out), SEQ_TITLE.findall(out)
    return (seqs[-1] if seqs else None), (titles[-1] if titles else None)


def test_a_run_with_nothing_for_the_owner_holds_until_enter():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp)
        try:
            check("o resumo final foi impresso (" + SUMMARY + ")",
                  r.until(SUMMARY) and r.until("]7501;state=done"), repr(r.out[-600:]))
            r.pump(3)
            alive = r.proc.poll() is None
            check("3 s depois do resumo o processo segue vivo", alive,
                  f"saiu com {r.proc.returncode}")
            status, title = last_ones(r.out)
            check("a última 7501 é done com `q: finished`",
                  status == f"state=done:app=cepa-until:msg={b64('q: finished')}",
                  repr(status))
            check("o último título (OSC 2) é `q: finished`", title == "q: finished",
                  repr(title))
            check_hold_line("espera após o resumo", r)
            if not alive:
                check("Enter: nada a testar, o processo já saiu", False)
            else:
                mark = len(r.buf)
                os.write(r.master, b"\n")
                code = r.wait_exit(1)
                check("depois do Enter sai com código 0 em até 1 s", code == 0, str(code))
                after = r.buf[mark:].replace(b"\r\n", b"").replace(b"\n", b"")
                check("depois do Enter nada é escrito além do eco do tty", after == b"",
                      repr(r.buf[mark:]))
        finally:
            r.close()


def test_end_of_input_ends_the_hold_with_the_runs_code():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp)
        try:
            r.until("]7501;state=done")
            r.pump(1)
            alive = r.proc.poll() is None
            check("Ctrl+D: o processo está segurado antes", alive,
                  f"saiu com {r.proc.returncode}")
            if not alive:
                check("Ctrl+D: nada a testar, o processo já saiu", False)
            else:
                os.write(r.master, b"\x04")
                code = r.wait_exit(2)
                check("Ctrl+D encerra a espera com código 0", code == 0, str(code))
        finally:
            r.close()


def test_an_enter_pressed_as_soon_as_the_line_shows_ends_the_hold():
    """The line is printed after the input was flushed, so an Enter sent in reply to it
    at once is read, not discarded."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp)
        try:
            shown = r.until(HOLD_LINE)
            check("Enter imediato: a linha da espera apareceu", shown, repr(r.out[-400:]))
            os.write(r.master, b"\n")
            code = r.wait_exit(3)
            check("Enter imediato: sai com código 0", code == 0, str(code))
        finally:
            r.close()


def test_no_hold_when_stdin_is_not_a_terminal():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, stdin="devnull")
        try:
            code = r.wait_exit(90)
            check("stdin que não é terminal: sai sozinho com 0", code == 0, str(code))
            check_reached_the_summary("stdin que não é terminal", r.out)
            check_no_hold_line("stdin que não é terminal", r.out)
        finally:
            r.close()


def test_no_hold_without_hc_terminal_id():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, hc=None)
        try:
            code = r.wait_exit(90)
            check("sem HC_TERMINAL_ID: sai sozinho com 0", code == 0, str(code))
            check_reached_the_summary("sem HC_TERMINAL_ID", r.out)
            check_no_hold_line("sem HC_TERMINAL_ID", r.out)
        finally:
            r.close()


def test_no_hold_when_hc_terminal_id_is_set_and_empty():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, hc="")
        try:
            code = r.wait_exit(90)
            check("HC_TERMINAL_ID vazio: sai sozinho com 0", code == 0, str(code))
            check_reached_the_summary("HC_TERMINAL_ID vazio", r.out)
            check_no_hold_line("HC_TERMINAL_ID vazio", r.out)
        finally:
            r.close()


def test_no_hold_when_stdin_is_an_open_pipe():
    """/dev/null answers end of input at once, so it cannot tell a run that does not
    wait from one that waited and read EOF. A pipe nobody writes to can: a run that
    waited on it would never leave."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, stdin="pipe")
        try:
            code = r.wait_exit(90)
            check("stdin num pipe aberto e mudo: sai sozinho com 0", code == 0, str(code))
            check_reached_the_summary("stdin num pipe aberto e mudo", r.out)
            check_no_hold_line("stdin num pipe aberto e mudo", r.out)
        finally:
            r.close()


def test_no_hold_when_stdout_is_not_a_terminal():
    """`cepa run q > log` typed at a Herdr terminal: the keyboard is the terminal,
    stdout is not. No status reaches the panel, so there is nothing to hold."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, stdout_tty=False)
        try:
            code = r.wait_exit(90)
            check("stdout num arquivo, teclado no terminal: sai sozinho com 0",
                  code == 0, str(code))
            check("...e a run chegou ao fim (o resumo está no arquivo)",
                  SUMMARY in r.file_path.read_text(errors="replace"))
            check_no_hold_line("stdout num arquivo", r.file_path.read_text(errors="replace")
                               + r.out)
        finally:
            r.close()


def test_no_hold_when_the_launch_ends_before_the_run_arms():
    """A queue with nothing pending: the launch says so and leaves. It never armed,
    so it wrote no final status and there is nothing to hold."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, items=[item("a1", status="done")])
        try:
            code = r.wait_exit(60)
            check("fila sem item pendente: a largada sai sozinha", code is not None,
                  repr(r.out[-400:]))
            check("...sem nenhum `done` escrito", "state=done" not in r.out,
                  repr(r.out[-400:]))
            check_no_hold_line("largada sem run", r.out)
        finally:
            r.close()


def test_a_key_typed_during_the_run_does_not_close_the_hold():
    """A line typed while the item runs sits in the terminal's input. The hold throws
    it away before it waits; only an Enter pressed after the end closes it."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, body=slow(3))
        try:
            check("tecla durante a run: o item está em curso", r.until(IN_FLIGHT),
                  repr(r.out[-400:]))
            os.write(r.master, b"x\n")
            r.until("]7501;state=done")
            r.pump(3)
            alive = r.proc.poll() is None
            check("tecla durante a run: 3 s depois do fim o processo segue vivo", alive,
                  f"saiu com {r.proc.returncode}")
            if alive:
                os.write(r.master, b"\n")
                code = r.wait_exit(2)
                check("...e o Enter dado depois do fim encerra com 0", code == 0,
                      str(code))
        finally:
            r.close()


def _held(label, tmp):
    r = Run(tmp)
    r.until("]7501;state=done")
    r.pump(1.5)
    alive = r.proc.poll() is None
    check(f"{label}: o processo está segurado antes", alive,
          f"saiu com {r.proc.returncode}")
    return r, alive


def test_ctrl_c_during_the_hold_ends_it_with_the_runs_code():
    with tempfile.TemporaryDirectory() as tmp:
        r, alive = _held("Ctrl+C na espera", tmp)
        try:
            if alive:
                mark = len(r.buf)
                os.kill(r.proc.pid, signal.SIGINT)
                code = r.wait_exit(3)
                check("Ctrl+C na espera: sai com o código da run (0)", code == 0,
                      str(code))
                check("Ctrl+C na espera: nada é escrito (nem traceback)",
                      r.buf[mark:].strip() == b"", repr(r.buf[mark:][-400:]))
        finally:
            r.close()


def test_sigterm_during_the_hold_kills_the_process_as_a_signal():
    """A `kill` on a held run must not read as a clean exit: the process dies by the
    signal (the run itself is over and recorded; its last status stays `done`)."""
    with tempfile.TemporaryDirectory() as tmp:
        r, alive = _held("SIGTERM na espera", tmp)
        try:
            if alive:
                mark = len(r.buf)
                os.kill(r.proc.pid, signal.SIGTERM)
                code = r.wait_exit(3)
                check("SIGTERM na espera: o processo morre pelo sinal, não sai 0",
                      code == -signal.SIGTERM, str(code))
                check("SIGTERM na espera: nada é escrito",
                      r.buf[mark:].strip() == b"", repr(r.buf[mark:][-400:]))
        finally:
            r.close()


def test_a_run_stopped_by_a_signal_mid_item_does_not_hold():
    """A stop must not wait for a key: SIGTERM mid-item leaves `blocked` with
    `run stopped by SIGTERM` as the last status, SIGINT leaves `clear`, and both
    exit by themselves with 128 + the signal."""
    cases = ((signal.SIGTERM, f"state=blocked:app=cepa-until:msg="
                              f"{b64('q: run stopped by SIGTERM')}"),
             (signal.SIGINT, "state=clear"))
    for sig, last in cases:
        name = sig.name
        with tempfile.TemporaryDirectory() as tmp:
            r = Run(tmp, body=slow(60))
            try:
                check(f"{name} no meio do item: o item está em curso",
                      r.until(IN_FLIGHT), repr(r.out[-400:]))
                r.pump(0.5)
                os.kill(r.proc.pid, sig)
                code = r.wait_exit(30)
                check(f"{name} no meio do item: sai sozinho com {128 + sig}",
                      code == 128 + sig, str(code))
                status, _ = last_ones(r.out)
                check(f"{name} no meio do item: a última 7501 é a de sempre",
                      status == last, repr(status))
                check_no_hold_line(f"{name} no meio do item", r.out)
            finally:
                r.close()


class _FakeTty:
    """A terminal for the in-process case: says it is one and answers Enter (or, with
    `answer=""`, end of input, as Ctrl+D)."""

    def __init__(self, answer="\n"):
        self.read = 0
        self.answer = answer

    def isatty(self):
        return True

    def fileno(self):
        raise OSError("no file behind the fake")

    def readline(self):
        self.read += 1
        return self.answer

    def write(self, _text):
        return 0

    def flush(self):
        pass


def _load():
    """`cepa-run` loaded as a module, a fresh copy for each in-process case."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("cepa_run_hold", str(CEPA_UNTIL))
    spec = importlib.util.spec_from_loader("cepa_run_hold", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class _RecordingTty(_FakeTty):
    """A fake terminal that writes what happens to a shared list, in order."""

    def __init__(self, events, fails_on_write=False):
        super().__init__()
        self.events, self.fails_on_write = events, fails_on_write

    def fileno(self):
        return 0

    def readline(self):
        self.events.append("readline")
        return super().readline()

    def write(self, text):
        if self.fails_on_write:
            raise OSError("the terminal is gone")
        self.events.append(("write", text))
        return len(text)

    def flush(self):
        self.events.append("flush")


def _hold_in_process(fails_on_write=False):
    """`hold_for_enter` in this process on fake terminals; returns (events, what it
    raised or None). stdin/stdout, env, signals and termios.tcflush are restored."""
    import termios
    mod = _load()
    events = []
    saved = (sys.stdin, sys.stdout, os.environ.get("HC_TERMINAL_ID"),
             signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT),
             termios.tcflush)
    raised = None
    try:
        os.environ["HC_TERMINAL_ID"] = "t9"
        sys.stdin = _RecordingTty(events)
        sys.stdout = _RecordingTty(events, fails_on_write)
        termios.tcflush = lambda *_a: events.append("discard input")
        try:
            mod.hold_for_enter()
        except BaseException as e:  # noqa: BLE001
            raised = e
    finally:
        sys.stdin, sys.stdout = saved[0], saved[1]
        termios.tcflush = saved[5]
        if saved[2] is None:
            os.environ.pop("HC_TERMINAL_ID", None)
        else:
            os.environ["HC_TERMINAL_ID"] = saved[2]
        signal.signal(signal.SIGTERM, saved[3])
        signal.signal(signal.SIGINT, saved[4])
    return events, raised


def test_the_hold_line_comes_after_the_input_is_discarded():
    """An Enter pressed in reply to the line must not be thrown away by the flush."""
    events, raised = _hold_in_process()
    kinds = [e[0] if isinstance(e, tuple) else e for e in events]
    check("ordem: descarta a entrada, escreve a linha, descarrega a saída, lê",
          kinds == ["discard input", "write", "flush", "readline"], repr(events))
    written = [e[1] for e in events if isinstance(e, tuple)]
    check("a linha escrita é a da espera, começa na coluna 0 e termina em nova linha",
          len(written) == 1 and written[0].lstrip("\r") == HOLD_LINE + "\n"
          and written[0].startswith("\r"), repr(written))
    check("a espera termina sem erro", raised is None, repr(raised))


def test_a_failed_print_of_the_hold_line_still_waits():
    events, raised = _hold_in_process(fails_on_write=True)
    check("escrita falha: a espera acontece uma vez", events.count("readline") == 1,
          repr(events))
    check("escrita falha: hold_for_enter volta normalmente", raised is None, repr(raised))


def test_the_hold_gives_back_a_code_that_is_not_zero():
    """Every armed run that returns today returns 0, so a real process cannot show
    that the hold keeps another code. In-process: `_main` arms and returns 7, the
    terminal is a fake that answers Enter, then end of input (Ctrl+D, CS-4); `main`
    must wait once and return 7 both times."""
    for key_label, answer in (("Enter", "\n"), ("Ctrl+D", "")):
        _hold_returns_7(key_label, answer)


def _hold_returns_7(key_label, answer):
    mod = _load()

    def armed_and_returns_7(_argv=None):
        mod._herdr_armed = True
        return 7

    mod._main = armed_and_returns_7
    mod.herdr_release = lambda **_kw: None
    saved = (sys.stdin, sys.stdout, os.environ.get("HC_TERMINAL_ID"),
             signal.getsignal(signal.SIGTERM), signal.getsignal(signal.SIGINT))
    keyboard = _FakeTty(answer)
    try:
        os.environ["HC_TERMINAL_ID"] = "t9"
        sys.stdin, sys.stdout = keyboard, _FakeTty()
        try:
            code = mod.main([])
        except SystemExit as e:
            # `main` returns the code; an exit from inside it would end this script
            # with that code before the checks below (a forced `sys.exit(0)` read
            # as green to whoever looks only at the script's exit code).
            code = f"SystemExit({e.code!r}) instead of a return"
    finally:
        sys.stdin, sys.stdout = saved[0], saved[1]
        if saved[2] is None:
            os.environ.pop("HC_TERMINAL_ID", None)
        else:
            os.environ["HC_TERMINAL_ID"] = saved[2]
        signal.signal(signal.SIGTERM, saved[3])
        signal.signal(signal.SIGINT, saved[4])
    check(f"código 7, {key_label}: a espera aconteceu uma vez", keyboard.read == 1,
          str(keyboard.read))
    check(f"código 7, {key_label}: `main` devolve o 7 da run, não 0", code == 7,
          str(code))


# CS-2: a run that ends with something for the owner holds in "Needs you".
REVIEW_ONE_DECISION = (
    "# Run review\n\n**For you:** 1 decisions and 0 tasks.\n")
# The analysis call (`claude -p /common:run-review ...`) answers with the review; every
# other call is the item's work.
WITH_ANALYSIS = ("if any('run-review' in a for a in ARGS):\n"
                 f"    print({REVIEW_ONE_DECISION!r})\n"
                 "    sys.exit(0)\n" + WORKS)
BLOCKED = "marca(primeiro_pendente(), status='blocked', evidence='travou')\n"


# The last lines of any run's summary: unlike SUMMARY, it holds whatever the count of
# stuck items is.
CLOSING = "Closing session:"


def _leave_questions_for_later(r, timeout=90):
    """A stuck or red item is an owner question, and on a terminal the end of the run
    asks it at the keyboard (`decide`). The owner presses Enter ("later") on each one,
    so the run goes on to its summary and the questions stay open. No answer would
    end the wait on its own after 10 min and mark the run as `questions wait for
    you`, the other branch of `herdr_release`, which is not what CS-2 measures."""
    asked = 0
    end = time.time() + timeout
    while time.time() < end and CLOSING not in r.out and r.proc.poll() is None:
        r.pump(0.2)
        waiting = r.out.count("state=blocked:kind=question:app=cepa-until:msg="
                              + b64("q: waiting for your answer"))
        if waiting > asked:
            asked = waiting
            os.write(r.master, b"\n")


def _needs_you(label, answer_later=False, **kw):
    """Run `q` with `kw`; 3 s after the summary the process is alive and the last
    status is `blocked:kind=question` with `q: finished, waiting for you` and a `msg`
    that is the command the summary printed."""
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, **kw)
        try:
            if answer_later:
                _leave_questions_for_later(r)
            check(f"{label}: o resumo final foi impresso",
                  r.until(CLOSING) and r.until("]7501;state="), repr(r.out[-600:]))
            r.until("]7501;state=", timeout=30)
            r.pump(3)
            alive = r.proc.poll() is None
            check(f"{label}: 3 s depois do resumo o processo segue vivo", alive,
                  f"saiu com {r.proc.returncode}")
            status, title = last_ones(r.out)
            m = re.search(r"cepa run close (q/\S+)", r.out)
            command = f"cepa run close {m.group(1)}" if m else "?"
            check(f"{label}: a última 7501 é blocked:kind=question com o comando",
                  status == ("state=blocked:kind=question:app=cepa-until:msg="
                             f"{b64(command)}"), repr((status, command)))
            check(f"{label}: o último título é `q: finished, waiting for you`",
                  title == "q: finished, waiting for you", repr(title))
            check_hold_line(label, r)
        finally:
            r.close()


def test_a_run_with_a_decision_for_the_owner_holds_in_needs_you():
    _needs_you("(a) decisão da análise", body=WITH_ANALYSIS, analysis=True)


def test_a_run_with_a_blocked_item_holds_in_needs_you():
    # `--no-resume-on-answer`: no panel before the run closes, only the one at its end.
    _needs_you("(b) item blocked", body=BLOCKED, extra=("--no-resume-on-answer",),
               answer_later=True)


def test_a_run_ended_by_the_failure_breaker_holds_in_needs_you():
    _needs_you("(c) disjuntor", body=WORKS,
               items=[item("a1"), item("a2"), item("a3")],
               extra=("--max-failures", "3"),
               env_extra={"FAKE_QUEBRA": "a1,a2,a3"}, answer_later=True)


def test_a_run_whose_branch_waits_to_land_holds_in_needs_you():
    # `--no-auto-land` skips the launch question "merge and push without asking?".
    _needs_you("(d) sem --auto-land", auto_land=False, extra=("--no-auto-land",))


# The first item never moves (its `claude` exits 1 on every attempt) and the second is
# delivered green after it: the green build must not hide the item left behind.
STUCK_THEN_GREEN = ("if primeiro_pendente() == 'a1':\n"
                    "    sys.exit(1)\n" + WORKS)


def test_an_item_left_without_progress_before_a_green_one_holds_in_needs_you():
    _needs_you("(e) sem progresso e depois verde", body=STUCK_THEN_GREEN,
               items=[item("a1"), item("a2")],
               extra=("--no-resume-on-answer",), answer_later=True)


def test_one_item_without_progress_and_nothing_else_holds_in_needs_you():
    # The breaker stops at the first failure: no commit, no red build, no stuck item,
    # no run branch to land. The item that did not move is the only thing waiting.
    _needs_you("(f) só um item sem progresso", body="sys.exit(1)\n",
               extra=("--max-failures", "1", "--no-resume-on-answer"),
               answer_later=True)


DROPPED = "marca(primeiro_pendente(), status='dropped', evidence='fora')\n"


def test_a_run_whose_only_item_was_dropped_ends_in_done():
    # Nothing delivered, nothing to land, nothing stuck: a dropped item waits for nobody.
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, body=DROPPED, extra=("--no-resume-on-answer",))
        try:
            _leave_questions_for_later(r)
            check("dropped: o resumo final foi impresso",
                  r.until(CLOSING) and r.until("]7501;state=done"), repr(r.out[-600:]))
            r.pump(3)
            status, title = last_ones(r.out)
            check("dropped: a última 7501 é done",
                  status == f"state=done:app=cepa-until:msg={b64('q: finished')}",
                  repr(status))
            check("dropped: o último título é `q: finished`", title == "q: finished",
                  repr(title))
        finally:
            r.close()


def test_a_question_left_from_before_holds_in_needs_you():
    # a0 came into the run already waiting for the owner; a1 is dropped, so no commit
    # waits to land and no item is left unclosed. The open question is the only thing
    # left (with a1 delivered, the run branch also waits: the run does not land by
    # itself over an open question).
    _needs_you("(g) pergunta que já estava na fila", body=DROPPED,
               items=[item("a0", human_pending="validar na tela"), item("a1")],
               extra=("--no-resume-on-answer",), answer_later=True)


def test_each_reason_alone_makes_the_end_wait_for_the_owner():
    """`owner_has_pending`, one reason at a time (in-process: the real function, the
    review a real file)."""
    mod = _load()
    with tempfile.TemporaryDirectory() as tmp:
        def review(sentence):
            f = Path(tmp) / f"r{len(list(Path(tmp).iterdir()))}.review.md"
            f.write_text(f"# Run review\n\n**For you:** {sentence}\n", encoding="utf-8")
            return f

        cases = [
            ("nada em lugar nenhum", (None, 0, False, []), False),
            ("análise diz 0 e 0", (review("0 decisions and 0 tasks."), 0, False, []),
             False),
            ("análise diz nothing", (review("nothing."), 0, False, []), False),
            ("análise conta 1 decisão", (review("1 decisions and 0 tasks."), 0, False,
                                         []), True),
            ("análise conta só tarefas", (review("0 decisions and 2 tasks."), 0, False,
                                          []), True),
            ("análise conta uma tarefa só", (review("0 decisions and 1 task."), 0, False,
                                             []), True),
            ("análise sem contagem", (review("see the review."), 0, False, []), True),
            ("pergunta do dono em aberto", (None, 1, False, []), True),
            ("branch esperando aterrissar", (None, 0, True, []), True),
            ("item não fechado", (None, 0, False, [("q", "a1")]), True),
            ("arquivo de análise que não existe", (Path(tmp) / "none.md", 0, False,
                                                   []), False),
        ]
        for label, args, expected in cases:
            got = mod.owner_has_pending(*args)
            check(f"owner_has_pending, {label}: {expected}", got is expected, repr(got))


def test_the_end_reads_the_state_and_the_last_outcome_of_each_item():
    """`run_waits_for_owner` (in-process, a real state file)."""
    mod = _load()
    landed = {"estado": "aterrissado", "acoes": [{"id": "aterrissar"}]}
    to_land = {"estado": "esperando-dono", "acoes": [{"id": "aterrissar"}]}
    ended = {"estado": "encerrado", "acoes": []}
    question = [{"id": "a0", "reason": "human_pending"}]
    reserved = [{"id": "a0", "reason": "reserved"}]

    def out(*kinds):
        return {("q", f"a{n}"): (kind, "texto") for n, kind in enumerate(kinds)}

    cases = [
        ("aterrissado, tudo entregue", (landed, None, out("entregue")), False),
        ("encerrado sem nada, item dropped", (ended, None, out("dropped")), False),
        ("branch ainda por aterrissar", (to_land, None, out("entregue")), True),
        ("pergunta do dono adiada", (landed, question, out("entregue")), True),
        ("item reservado por outra sessão não é pergunta", (landed, reserved,
                                                            out("entregue")), False),
        ("um item travado entre entregues", (landed, None,
                                             out("entregue", "travado")), True),
        ("item que voltou vermelho", (ended, None, out("volta-vermelha")), True),
        ("item cortado pela cota", (ended, None, out("limite-de-uso")), True),
        ("estado que não é um objeto", (["x"], None, out("entregue")), True),
    ]
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "run.state.json"
        for label, (state, deferred, outcomes), expected in cases:
            f.write_text(__import__("json").dumps(state), encoding="utf-8")
            got = mod.run_waits_for_owner(f, None, deferred, outcomes)
            check(f"run_waits_for_owner, {label}: {expected}", got is expected,
                  repr(got))
        got = mod.run_waits_for_owner(Path(tmp) / "missing.json", None, None,
                                      out("entregue"))
        check("run_waits_for_owner, estado ilegível: True", got is True, repr(got))


# The closing session lands the run, as a real one may (`cepa run land <queue>/<run>`).
LANDS = ("    import subprocess\n"
         "    run = [a for a in ARGS if '/common:run-close' in a][0].split()[-1]\n"
         f"    subprocess.run([sys.executable, {str(CEPA_UNTIL)!r}, 'land', run, '--yes',\n"
         "                    '--repo', os.environ['FAKE_REPO']])\n")


def test_a_run_the_closing_session_landed_ends_in_done():
    # Without `--auto-land` the branch waits to land when the summary is printed; the
    # closing session lands it, and what the panel shows is read after that.
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, auto_land=False, extra=("--no-auto-land",), closing=LANDS,
                env_extra={"FAKE_REPO": str(Path(tmp) / "repo")})
        try:
            check("fechamento aterrissa: o resumo final foi impresso",
                  r.until(CLOSING) and r.until("]7501;state=done", timeout=120),
                  repr(r.out[-900:]))
            r.pump(3)
            status, title = last_ones(r.out)
            check("fechamento aterrissa: a última 7501 é done",
                  status == f"state=done:app=cepa-until:msg={b64('q: finished')}",
                  repr(status))
            check("fechamento aterrissa: o último título é `q: finished`",
                  title == "q: finished", repr(title))
            state = list((Path(tmp) / "repo").rglob("*.estado.json"))
            landed = [f for f in state if '"aterrissado"' in f.read_text(encoding="utf-8")]
            check("fechamento aterrissa: o estado da run diz aterrissado", bool(landed),
                  repr([str(f) for f in state]))
        finally:
            r.close()


# CS-4: Enter (or Ctrl+D) gives back the run's own exit code. Each CS-1 and CS-2 variant
# runs three times: with stdout to a file (no hold), then held and ended by Enter, then
# held and ended by end of input. The two held codes must equal the one without hold.
CS4_VARIANTS = [
    ("CS-1 nada para o dono", {}),
    ("CS-2 (a) decisão da análise", {"body": WITH_ANALYSIS, "analysis": True}),
    ("CS-2 (b) item blocked", {"body": BLOCKED, "extra": ("--no-resume-on-answer",),
                               "answer_later": True}),
    ("CS-2 (c) disjuntor", {"body": WORKS, "items": [item("a1"), item("a2"), item("a3")],
                            "extra": ("--max-failures", "3"),
                            "env_extra": {"FAKE_QUEBRA": "a1,a2,a3"},
                            "answer_later": True}),
    ("CS-2 (d) sem --auto-land", {"auto_land": False, "extra": ("--no-auto-land",)}),
]


def _code_without_hold(label, kw):
    """The run with stdout to a file: it ends by itself, and its code is the reference."""
    kw = {k: v for k, v in kw.items() if k != "answer_later"}
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, stdout_tty=False, **kw)
        try:
            code = r.wait_exit(180)
            text = r.file_path.read_text(errors="replace")
            check(f"{label}, sem espera: a run saiu sozinha e chegou ao resumo",
                  code is not None and CLOSING in text, f"{code!r} {text[-400:]!r}")
            check_no_hold_line(f"{label}, sem espera", text + r.out)
            return code
        finally:
            r.close()


def _code_after_the_hold(label, key, kw):
    """The held run ended by `key` (Enter or Ctrl+D); its code, or None."""
    kw = dict(kw)
    answer_later = kw.pop("answer_later", False)
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, **kw)
        try:
            if answer_later:
                _leave_questions_for_later(r, timeout=180)
            held = r.until(HOLD_LINE, timeout=180)
            r.pump(1)
            alive = r.proc.poll() is None
            check(f"{label}: a run está na espera antes da tecla", held and alive,
                  f"{r.proc.returncode!r} {r.out[-400:]!r}")
            if not alive:
                return r.proc.returncode
            os.write(r.master, key)
            code = r.wait_exit(3)
            check(f"{label}: a tecla encerra a espera em até 3 s", code is not None,
                  repr(r.out[-300:]))
            return code
        finally:
            r.close()


def test_enter_and_end_of_input_give_back_the_code_of_the_run_without_hold():
    for label, kw in CS4_VARIANTS:
        reference = _code_without_hold(label, kw)
        for key_label, key in (("Enter", b"\n"), ("Ctrl+D", b"\x04")):
            code = _code_after_the_hold(f"{label}, {key_label}", key, kw)
            check(f"{label}: o código depois do {key_label} é o da run sem espera",
                  reference is not None and code == reference,
                  f"sem espera {reference!r}, depois do {key_label} {code!r}")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all ok")
    sys.exit(1 if FAILURES else 0)
