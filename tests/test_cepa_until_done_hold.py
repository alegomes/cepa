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


def b64(text):
    return base64.b64encode(text.encode()).decode()


def build_queue(tmp):
    """A git repo with the queue `q` (one item) and an origin, so `--auto-land`
    lands the run and the summary says "Run now: nothing"."""
    root = Path(tmp) / "repo"
    d = root / ".claude" / "programs" / "q"
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": "single-track", "program": "q",
            "source": "teste", "items": [item("a1")]}
    (d / "plan.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                 encoding="utf-8")
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "base"], cwd=root, check=True)
    with_origin(root)
    return root, d / "plan.yaml"


class Run:
    """The run on a pty (`tty_stdin=False`: stdin is /dev/null; `hc=False`: no
    HC_TERMINAL_ID). `.out` collects everything the process wrote."""

    def __init__(self, tmp, hc=True, tty_stdin=True):
        root, plan = build_queue(tmp)
        binv = fake_claude(tmp, WORKS)
        env = dict(os.environ)
        for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH", "HC_TERMINAL_ID"):
            env.pop(k, None)
        if hc:
            env["HC_TERMINAL_ID"] = "t9"
        env.update(PATH=f"{binv}:{env['PATH']}", FAKE_PLANO=str(plan),
                   FAKE_CHAMADAS=str(Path(tmp) / "chamadas.jsonl"),
                   CEPA_WORKTREE_HOME=str(Path(tmp) / "worktrees"),
                   CEPA_RUN_READER="off")
        argv = [sys.executable, str(CEPA_UNTIL), "q", "--repo", str(root),
                "--for", "2h", "--verify", VERIFY, "--no-analysis", "--auto-land"]
        self.master, slave = pty.openpty()
        self.proc = subprocess.Popen(
            argv, stdin=slave if tty_stdin else subprocess.DEVNULL, stdout=slave,
            stderr=subprocess.DEVNULL, env=env, start_new_session=True)
        os.close(slave)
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


def test_no_hold_when_stdin_is_not_a_terminal():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, tty_stdin=False)
        try:
            code = r.wait_exit(90)
            check("stdin que não é terminal: sai sozinho com 0", code == 0, str(code))
        finally:
            r.close()


def test_no_hold_without_hc_terminal_id():
    with tempfile.TemporaryDirectory() as tmp:
        r = Run(tmp, hc=False)
        try:
            code = r.wait_exit(90)
            check("sem HC_TERMINAL_ID: sai sozinho com 0", code == 0, str(code))
        finally:
            r.close()


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all ok")
    sys.exit(1 if FAILURES else 0)
