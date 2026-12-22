#!/usr/bin/env python3
"""cepa run — a run that is cut short still ends with the closing lines.

A normal end prints three lines last (`Delivered:`, `Stuck:`, `Closing session:
cepa run close <queue>/<run>`). A run cut by Ctrl+C / SIGTERM, or by a fatal
exception once armed, ended without them, so the owner was not told which
command to type. The real CLI runs as a process here; only `claude` is fake.

Run: tests/run-all.sh cepa_run_interrupted_end
"""

import os
import pty
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, ledger_of, build_repo,
    known_green)
from test_cepa_until_run_branch import WORKS, VERIFY, plan_of  # noqa: E402
from test_cepa_until_dead_supervisor import (  # noqa: E402
    launches, waiting, state, until_dir)
from test_cepa_until_clean_tree import (  # noqa: E402
    _scenario, _launch, _WAITS_ON_A2)
from test_cepa_until_all import (  # noqa: E402
    _repo as all_repo, DONE_IN_ITS_QUEUE)

PIPED = dict(stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

# a1 is delivered; the session of `a2` (or of the item named in WAITS_ON) marks
# `segue.<id>` and waits for `segue`, so the test has a2 in flight.
_HOLD = (
    "segue = os.path.join(os.path.dirname(os.environ['FAKE_CHAMADAS']), 'segue')\n"
    "def segura(rotulo):\n"
    "    open(segue + '.' + rotulo, 'w').write(str(os.getpid()))\n"
    "    fim = time.time() + 60\n"
    "    while not os.path.exists(segue) and time.time() < fim:\n"
    "        time.sleep(0.1)\n")

WAITS_ON_A2_AFTER_A1 = (
    _HOLD
    + "if primeiro_pendente() == 'a2':\n"
    "    segura('a2')\n"
    + WORKS)

# a2 comes out `blocked`, then a3 is in flight.
BLOCKS_A2_WAITS_ON_A3 = (
    _HOLD
    + "if primeiro_pendente() == 'a2':\n"
    "    marca('a2', status='blocked', evidence='falta acesso')\n"
    "    sys.exit(0)\n"
    "if primeiro_pendente() == 'a3':\n"
    "    segura('a3')\n"
    + WORKS)

# While a2 is in flight the run's record turns into a directory: the next
# append to it raises inside the supervisor, a real uncaught exception.
BREAKS_THE_RECORD_ON_A2 = (
    "import glob\n"
    "if primeiro_pendente() == 'a2':\n"
    "    pasta = os.path.join(os.path.dirname(PLANO), 'until')\n"
    "    registro = glob.glob(os.path.join(pasta, '*.jsonl'))[0]\n"
    "    os.rename(registro, registro + '.antes')\n"
    "    os.mkdir(registro)\n"
    "    sys.exit(0)\n"
    + WORKS)


def run_id_of(root):
    return state(root)["run"]


def last_three(output):
    return [line.strip() for line in output.splitlines() if line.strip()][-3:]


def closing(root, delivered, stuck):
    return [f"Delivered: {delivered} item(s)", f"Stuck: {stuck} item(s)",
            f"Closing session: cepa run close fila/{run_id_of(root)}"]


def check_ends_with_lines(label, root, output, delivered, stuck):
    expected = closing(root, delivered, stuck)
    check(f"{label}: the last three lines are the closing lines",
          last_three(output) == expected,
          f"expected {expected}; got {output[-900:]!r}")
    rows = output.splitlines()
    at = next((i for i, row in enumerate(rows)
               if row.strip() == expected[0]), 0)
    check(f"{label}: a blank line comes right before `Delivered:`",
          at > 0 and not rows[at - 1].strip(), repr(rows[max(at - 3, 0):at + 1]))
    check(f"{label}: they are printed once",
          output.count("Closing session: ") == 1, output[-900:])


def finish(proc):
    try:
        output, _ = proc.communicate(timeout=90)
    except subprocess.TimeoutExpired:
        proc.kill()
        output, _ = proc.communicate()
    return output


def signal_at(proc, mark, sig, tmp):
    """Sends `sig` once `mark` exists, collects the output, releases the fake."""
    try:
        reached = waiting(lambda: mark.exists() or proc.poll() is not None, 60) \
            and mark.exists()
        if reached:
            os.kill(proc.pid, sig)
        return reached, finish(proc)
    finally:
        if proc.poll() is None:
            proc.kill()
        (Path(tmp) / "segue").write_text("")
        time.sleep(1.0)


def cli(root, *args, extra_env=None):
    env = dict(os.environ)
    env.update(extra_env or {})
    return subprocess.run([sys.executable, str(CEPA_UNTIL), *args,
                           "--repo", str(root)], env=env,
                          stdin=subprocess.DEVNULL, timeout=90,
                          capture_output=True, text=True)


# ── signals ─────────────────────────────────────────────────────────────────

def _mid_item(sig, code):
    label = f"{sig.name} mid item"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, WAITS_ON_A2_AFTER_A1)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        reached, output = signal_at(proc, Path(tmp) / "segue.a2", sig, tmp)
        check(f"{label}: a2 was in flight", reached, output[-900:])
        check(f"{label}: exits {code}", proc.returncode == code,
              f"{proc.returncode}: {output[-900:]}")
        check(f"{label}: still names a2 in flight",
              f"interrupted by {sig.name} with a2 in flight" in output,
              output[-900:])
        check(f"{label}: no close-dead on the screen",
              "close-dead" not in output, output[-900:])
        check_ends_with_lines(label, root, output, 1, 0)

        # The printed command is accepted and opens the session.
        calls = Path(tmp) / "chamadas.jsonl"
        r = cli(root, "close", f"fila/{run_id_of(root)}", extra_env={
            "PATH": f"{binv}:{os.environ['PATH']}",
            "FAKE_PLANO": str(plan_of(root)), "FAKE_CHAMADAS": str(calls),
            "CEPA_WORKTREE_HOME": str(Path(tmp) / "worktrees")})
        check(f"{label}: `cepa run close` of the run exits 0", r.returncode == 0,
              r.stdout + r.stderr)
        check(f"{label}: ...and calls claude with /common:run-close",
              f"/common:run-close fila/{run_id_of(root)}"
              in calls.read_text(encoding="utf-8"), r.stdout + r.stderr)


def test_sigint_mid_item():
    _mid_item(signal.SIGINT, 130)


def test_sigterm_mid_item():
    _mid_item(signal.SIGTERM, 143)


def test_stuck_items_are_counted():
    label = "counts"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
        binv = fake_claude(tmp, BLOCKS_A2_WAITS_ON_A3)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        reached, output = signal_at(proc, Path(tmp) / "segue.a3",
                                    signal.SIGINT, tmp)
        check(f"{label}: a3 was in flight", reached, output[-900:])
        check_ends_with_lines(label, root, output, 1, 1)


def _during_a_build(label, green_start):
    """`green_start` False: the build that blocks is the starting point's."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WORKS)
        mark = Path(tmp) / "build.pid"
        build = f"echo $$ > {mark}; sleep 60"
        if green_start:
            known_green(root, build)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", build], **PIPED)
        reached, output = signal_at(proc, mark, signal.SIGTERM, tmp)
        check(f"{label}: the build was running", reached, output[-900:])
        check(f"{label}: exits 143", proc.returncode == 143,
              f"{proc.returncode}: {output[-900:]}")
        check_ends_with_lines(label, root, output, 0, 0)
        if green_start:
            check(f"{label}: names a1 in flight",
                  "interrupted by SIGTERM with a1 in flight (verify)" in output,
                  output[-900:])


def test_signal_during_the_full_build():
    _during_a_build("signal during the full build", True)


def test_signal_while_checking_the_starting_point():
    _during_a_build("signal at the starting point", False)


def holding_git(binv, mark, release, when):
    """A `git` first in PATH that delegates to the real one, except for the first
    call where `when` (an expression over `args`) holds: that one marks `mark`
    and waits for `release` (bounded)."""
    script = binv / "git"
    script.write_text(
        f"#!{sys.executable}\n"
        "import glob, os, sys, time\n"
        "args = sys.argv[1:]\n"
        f"if not os.path.exists({str(mark)!r}) and ({when}):\n"
        f"    open({str(mark)!r}, 'w').close()\n"
        "    end = time.time() + 30\n"
        f"    while not os.path.exists({str(release)!r}) and time.time() < end:\n"
        "        time.sleep(0.1)\n"
        f"os.execv({shutil.which('git')!r}, ['git'] + args)\n",
        encoding="utf-8")
    script.chmod(0o755)


def states_of(root):
    return str(until_dir(root) / "*.estado.json")


def test_signal_right_after_arming():
    """Before the item loop: the counts of the closing lines must already exist."""
    label = "signal right after arming"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WORKS)
        mark = Path(tmp) / "git.held"
        # The cleanup of side branches is the first git call once armed; the
        # state file sets it apart from any call with these args before that.
        holding_git(binv, mark, Path(tmp) / "segue",
                    "args[:1] == ['for-each-ref'] "
                    "and args[-1] == 'refs/heads/until/' "
                    f"and glob.glob({states_of(root)!r})")
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        reached, output = signal_at(proc, mark, signal.SIGTERM, tmp)
        check(f"{label}: the call was held", reached, output[-900:])
        check(f"{label}: exits 143", proc.returncode == 143,
              f"{proc.returncode}: {output[-900:]}")
        check(f"{label}: no error in the handler",
              "NameError" not in output and "Traceback" not in output,
              output[-1500:])
        check_ends_with_lines(label, root, output, 0, 0)


def test_signal_after_a_red_starting_point():
    """Nothing ran, so a signal after the final state offers no run to close."""
    label = "signal after a red start"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WORKS)
        mark = Path(tmp) / "git.held"
        holding_git(binv, mark, Path(tmp) / "segue",
                    "any('\"motivo_fim\": \"partida-vermelha\"' in open(p).read() "
                    f"for p in glob.glob({states_of(root)!r}))")
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", "false"], **PIPED)
        reached, output = signal_at(proc, mark, signal.SIGTERM, tmp)
        check(f"{label}: the call was held", reached, output[-900:])
        check(f"{label}: exits 143", proc.returncode == 143,
              f"{proc.returncode}: {output[-900:]}")
        check(f"{label}: no closing session offered",
              "Closing session:" not in output, output[-900:])


def test_signal_during_the_end_analysis():
    label = "signal during the analysis"
    with tempfile.TemporaryDirectory() as tmp:
        root = _scenario(tmp)
        binv = fake_claude(tmp, _WAITS_ON_A2)
        plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
        proc = _launch(root, binv, plan, ["--for", "2h"])
        reached, output = signal_at(proc, Path(tmp) / "segue.analise",
                                    signal.SIGINT, tmp)
        check(f"{label}: the analysis had started", reached, output[-900:])
        check(f"{label}: exits 130", proc.returncode == 130,
              f"{proc.returncode}: {output[-900:]}")
        check_ends_with_lines(label, root, output, 1, 0)


def _second_signal_after_the_final_state(first, second):
    """The second signal lands after `commit_run_end` gave the handlers back:
    the records commit is refused by a hook, and the `git status` that builds
    the command for the owner is held."""
    label = f"{first.name} then {second.name} during the analysis"
    with tempfile.TemporaryDirectory() as tmp:
        root = _scenario(tmp)
        binv = fake_claude(tmp, _WAITS_ON_A2)
        refused = Path(tmp) / "hook.ran"
        mark, release = Path(tmp) / "git.held", Path(tmp) / "git.release"
        # Only after the hook ran: the first `git status` of the commit goes by.
        holding_git(binv, mark, release,
                    "args[:2] == ['status', '--porcelain'] "
                    f"and os.path.exists({str(refused)!r})")
        plan = root / ".claude" / "programs" / "fila" / "plan.yaml"
        proc = _launch(root, binv, plan, ["--for", "2h"])
        analysis = Path(tmp) / "segue.analise"
        try:
            started = waiting(
                lambda: analysis.exists() or proc.poll() is not None, 60) \
                and analysis.exists()
            check(f"{label}: the analysis had started", started)
            if started:
                # Installed now, after the item's commits: it only refuses the
                # records commit.
                hook = root / ".git" / "hooks" / "pre-commit"
                hook.write_text(f"#!/bin/sh\ntouch '{refused}'\nexit 1\n",
                                encoding="utf-8")
                hook.chmod(0o755)
                os.kill(proc.pid, first)
            held = waiting(lambda: mark.exists() or proc.poll() is not None,
                           60) and mark.exists()
            check(f"{label}: the call after the refusal was held", held)
            if held:
                os.kill(proc.pid, second)
                time.sleep(0.5)
            release.write_text("")
            output = finish(proc)
        finally:
            if proc.poll() is None:
                proc.kill()
            release.write_text("")
            (Path(tmp) / "segue").write_text("")
            time.sleep(1.0)
        check(f"{label}: exits with the first signal's code ({128 + first})",
              proc.returncode == 128 + first,
              f"{proc.returncode}: {output[-900:]}")
        check_ends_with_lines(label, root, output, 1, 0)


def test_sigterm_after_sigint_during_the_analysis():
    _second_signal_after_the_final_state(signal.SIGINT, signal.SIGTERM)


def test_sigint_after_sigterm_during_the_analysis():
    _second_signal_after_the_final_state(signal.SIGTERM, signal.SIGINT)


def test_signal_after_the_normal_lines_does_not_repeat_them():
    """On a terminal the lines are followed by the closing session; a SIGTERM
    that arrives while it is open must not print them again."""
    label = "signal after the normal end"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WORKS)
        script = binv / "claude"
        script.write_text(script.read_text(encoding="utf-8").replace(
            "    sys.exit(0)\n",
            "    open(os.environ['FAKE_CHAMADAS'] + '.close', 'w').close()\n"
            "    time.sleep(30)\n"
            "    sys.exit(0)\n", 1), encoding="utf-8")
        master, slave = pty.openpty()
        screen, stop = bytearray(), threading.Event()

        def drain():
            while not stop.is_set():
                try:
                    if not select.select([master], [], [], 0.1)[0]:
                        continue
                    data = os.read(master, 4096)
                    if not data:
                        return
                    screen.extend(data)
                except (OSError, ValueError):
                    return

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        env = {k: v for k, v in os.environ.items()
               if k != "HC_TERMINAL_ID" and not k.startswith("HERDR_")}
        env.update({"PATH": f"{binv}:{env['PATH']}",
                    "FAKE_PLANO": str(plan_of(root)),
                    "FAKE_CHAMADAS": str(Path(tmp) / "chamadas.jsonl"),
                    "CEPA_WORKTREE_HOME": str(Path(tmp) / "worktrees"),
                    "CEPA_RUN_READER": "off"})
        proc = subprocess.Popen(
            [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
             "--for", "2h", "--verify", VERIFY, "--no-analysis",
             "--no-pre-read", "--no-auto-land"], env=env, stdin=slave,
            stdout=slave, stderr=slave, start_new_session=True)
        os.close(slave)
        try:
            mark = Path(tmp) / "chamadas.jsonl.close"
            waiting(lambda: mark.exists() or proc.poll() is not None, 60)
            check(f"{label}: the closing session opened", mark.exists(),
                  screen.decode(errors="replace")[-900:])
            os.kill(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=60)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            time.sleep(0.5)
        finally:
            if proc.poll() is None:
                proc.kill()
            stop.set()
            reader.join(timeout=5)
            os.close(master)
        output = screen.decode(errors="replace")
        check(f"{label}: exits 143", proc.returncode == 143,
              f"{proc.returncode}: {output[-900:]}")
        check(f"{label}: the lines are printed once",
              output.count("Delivered: ") == 1
              and output.count("Stuck: ") == 1, output[-1200:])


# ── a second signal ─────────────────────────────────────────────────────────

# a2's session takes 4 s to die on SIGTERM and says when the SIGTERM arrived
# (`term`): until then the first handler is waiting inside `terminate_group`.
SLOW_TO_DIE_ON_A2 = (
    "import signal\n"
    "if primeiro_pendente() == 'a2':\n"
    "    base = os.path.dirname(os.environ['FAKE_CHAMADAS'])\n"
    "    def demora(*_):\n"
    "        open(os.path.join(base, 'term'), 'w').close()\n"
    "        time.sleep(4)\n"
    "        os._exit(0)\n"
    "    signal.signal(signal.SIGTERM, demora)\n"
    "    with open(os.path.join(base, 'pid.tmp'), 'w') as f:\n"
    "        f.write(str(os.getpid()))\n"
    "    os.rename(os.path.join(base, 'pid.tmp'), os.path.join(base, 'pid'))\n"
    "    time.sleep(60)\n"
    "    sys.exit(0)\n"
    + WORKS)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def _second_signal(second):
    label = f"SIGINT then {second.name}"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, SLOW_TO_DIE_ON_A2)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        pid_file, term = Path(tmp) / "pid", Path(tmp) / "term"
        child = None
        try:
            waiting(lambda: pid_file.exists() or proc.poll() is not None, 60)
            check(f"{label}: a2 was in flight", pid_file.exists())
            child = int(pid_file.read_text())
            os.kill(proc.pid, signal.SIGINT)
            waiting(term.exists, 30)
            time.sleep(0.5)
            check(f"{label}: the first handler is still waiting",
                  term.exists() and proc.poll() is None)
            os.kill(proc.pid, second)
            output = finish(proc)
            check(f"{label}: the child is dead at the end", not alive(child))
        finally:
            if proc.poll() is None:
                proc.kill()
            if child and alive(child):
                os.killpg(child, signal.SIGKILL)
        check(f"{label}: exits with the first signal's code (130)",
              proc.returncode == 130, f"{proc.returncode}: {output[-900:]}")
        check_ends_with_lines(label, root, output, 1, 0)
        records = "".join(p.read_text(encoding="utf-8")
                          for p in until_dir(root).glob("*.jsonl"))
        check(f"{label}: run_interrompido is recorded",
              records.count('"run_interrompido"') == 1, records[-600:])


def test_second_sigint_while_the_child_is_dying():
    _second_signal(signal.SIGINT)


def test_sigterm_while_the_child_is_dying():
    _second_signal(signal.SIGTERM)


# ── --all ───────────────────────────────────────────────────────────────────

# a1 is delivered in queue `a`; the session of queue `b` stays in flight.
HOLDS_B = DONE_IN_ITS_QUEUE.replace(
    "cp = [",
    "if queue == 'b':\n"
    "    open(os.environ['FAKE_CHAMADAS'] + '.b', 'w').close()\n"
    "    time.sleep(60)\n"
    "cp = [", 1)


def test_interrupted_all_run():
    label = "--all interrupted"
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = all_repo(tmp, {"a": [item("a1")], "b": [item("b1")]})
        binv = fake_claude(tmp, HOLDS_B)
        calls = Path(tmp) / "chamadas.jsonl"
        env = dict(os.environ)
        env.update({"PATH": f"{binv}:{env['PATH']}",
                    "FAKE_PLANO": str(Path(tmp) / "nenhum.yaml"),
                    "FAKE_CHAMADAS": str(calls), "CEPA_RUN_READER": "off",
                    "CEPA_WORKTREE_HOME": str(Path(tmp) / "worktrees"),
                    "FAKE_CEPA_PLAN": str(CEPA_UNTIL.parent / "cepa-queue")})
        proc = subprocess.Popen(
            [sys.executable, str(CEPA_UNTIL), "--all", "--repo", str(root),
             "--for", "1h", "--no-verify", "--no-analysis"], env=env,
            stdin=subprocess.DEVNULL, **PIPED)
        reached, output = signal_at(proc, Path(f"{calls}.b"), signal.SIGINT,
                                    tmp)
        check(f"{label}: b1 was in flight", reached, output[-900:])
        check(f"{label}: exits 130", proc.returncode == 130,
              f"{proc.returncode}: {output[-900:]}")
        states = list(root.glob(".claude/**/*.estado.json"))
        check(f"{label}: one run state", len(states) == 1, str(states))
        run_id = states[0].name.removesuffix(".estado.json") if states else "?"
        expected = f"Closing session: cepa run close all/{run_id}"
        check(f"{label}: the last line names the `all` run",
              last_three(output)[-1:] == [expected], output[-900:])
        r = cli(root, "close", f"all/{run_id}", extra_env=env)
        check(f"{label}: `cepa run close` accepts it", r.returncode == 0,
              r.stdout + r.stderr)
        check(f"{label}: ...and calls claude with /common:run-close",
              f"/common:run-close all/{run_id}"
              in calls.read_text(encoding="utf-8"), r.stdout + r.stderr)


# ── fatal error ─────────────────────────────────────────────────────────────

def test_fatal_error_mid_run():
    label = "fatal error mid run"
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, BREAKS_THE_RECORD_ON_A2)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        output = finish(proc)
        check(f"{label}: exits 1", proc.returncode == 1,
              f"{proc.returncode}: {output[-900:]}")
        check(f"{label}: the traceback still shows",
              "Traceback (most recent call last)" in output
              and "IsADirectoryError" in output, output[-1500:])
        check_ends_with_lines(label, root, output, 1, 0)
        check(f"{label}: the traceback comes after what the run had printed",
              -1 < output.find("cepa run · queue fila")
              < output.find("a2 — item a2") < output.find("Traceback"),
              output[:1500])
        check(f"{label}: the lines come after the traceback",
              output.rfind("Closing session:") > output.rfind("IsADirectoryError"),
              output[-1500:])
        check(f"{label}: the state file is left as it was (rodando)",
              state(root).get("estado") == "rodando", str(state(root)))
        log = subprocess.run(["git", "log", "-1", "--format=%s"], cwd=root,
                             capture_output=True, text=True).stdout.strip()
        check(f"{label}: no records commit", log == "base", log)

        # The printed command is accepted for this run (`rodando`, dead pid).
        calls = Path(tmp) / "chamadas.jsonl"
        r = cli(root, "close", f"fila/{run_id_of(root)}", extra_env={
            "PATH": f"{binv}:{os.environ['PATH']}",
            "FAKE_PLANO": str(plan_of(root)), "FAKE_CHAMADAS": str(calls),
            "CEPA_WORKTREE_HOME": str(Path(tmp) / "worktrees")})
        check(f"{label}: `cepa run close` of the run exits 0", r.returncode == 0,
              r.stdout + r.stderr)
        check(f"{label}: ...and calls claude with /common:run-close",
              f"/common:run-close fila/{run_id_of(root)}"
              in calls.read_text(encoding="utf-8"), r.stdout + r.stderr)


def _no_lines(label, result, error):
    out = result.stdout + result.stderr
    check(f"{label}: exits 1 with the traceback",
          result.returncode == 1 and "Traceback" in out and error in out,
          f"{result.returncode}: {out[-900:]}")
    check(f"{label}: prints no closing lines",
          "Closing session:" not in out and "Delivered:" not in out, out[-900:])


def test_fatal_error_in_a_subcommand_prints_no_lines():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        until_dir(root).mkdir(parents=True)
        (until_dir(root) / "x.estado.json").write_text("[]", encoding="utf-8")
        _no_lines("fatal error in a subcommand", cli(root, "close", "fila/x"),
                  "AttributeError")


def test_fatal_error_before_arming_prints_no_lines():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        # The run's record folder cannot be created: it is a file.
        until_dir(root).write_text("", encoding="utf-8")
        binv = fake_claude(tmp, WORKS)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY, "--dirty-ok"],
                        **PIPED)
        output = finish(proc)
        _no_lines("fatal error before arming", subprocess.CompletedProcess(
            [], proc.returncode, output, ""), "Error")


def test_normal_end_prints_the_lines_once():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WORKS)
        proc = launches(root, binv, plan_of(root),
                        ["--for", "2h", "--verify", VERIFY], **PIPED)
        output = finish(proc)
        check("normal end: exits 0", proc.returncode == 0, output[-900:])
        check_ends_with_lines("normal end", root, output, 1, 0)


def main():
    print("cepa run — closing lines of a run cut short\n")
    cases = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [(n, pool.submit(f)) for n, f in cases]
        for name, future in futures:
            try:
                future.result()
            except Exception as e:  # noqa: BLE001
                check(f"{name} ran to the end", False, repr(e))
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        return 1
    print("✓ all green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
