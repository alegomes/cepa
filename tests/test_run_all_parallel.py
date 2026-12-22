#!/usr/bin/env python3
"""tests/run-all.sh runs the test files in parallel (CEPA_TEST_JOBS, default 8).

The full build ran ~312 files one at a time (4933 s on a 16-core machine). The
runner now keeps CEPA_TEST_JOBS files in flight. What must NOT change is guarded
here, along with what is new:

  - files really overlap with the default (proved by rendezvous: each file waits
    for the others to show up, so the proof needs no tight clock);
  - never more than N at once; `CEPA_TEST_JOBS=1` is serial;
  - an invalid value is exit 2 with a message, never green, nothing run;
  - a red file among green ones is named as `  - tests/x.py` under "com falha:"
    (cepa-run reads those lines), in selection order, exit 1;
  - the per-file ceiling still holds, and a timeout in one file does not touch the
    others;
  - each file gets its own TMPDIR and telemetry ledger (removed afterwards); a
    CEPA_TELEMETRY_DIR set from outside is still respected;
  - a file marked `# serial check: <why>` runs alone, after the parallel batch;
  - SIGTERM / SIGHUP / SIGINT / SIGQUIT on the runner reaches every running file (no orphan)
    and removes the temp dirs;
  - a file launched in the background still gets a working Ctrl-C (bash hands
    background jobs SIGINT and SIGQUIT ignored, and a pty test that sends \\x03 hung for 10 min);
  - a worker that dies without a verdict (SIGKILL) is red and still counted;
  - SIGINT on the limiter alone kills the test's whole group, and its group kill
    never signals pid 0, 1 or -1;
  - SIGKILL on the runner (its pid only, or its whole process group, as cepa-run does on a
    build over its limit) leaves no limiter, test or test child alive, pytest family
    included, and nobody else dies; a runner already gone means nothing is launched;
    the runner pid variable never reaches a test, and the limiter without it is unchanged;
  - a file that leaves no result at all is red `[SEM RESULTADO]` (tested on a
    mutated copy of the runner: no honest run reaches that branch);
  - the pytest family goes through the same pool and ceiling (needs pytest);
  - the test process gets SIGQUIT's default back, like SIGINT's;
  - `--real-claude` runs the marked files one at a time, whatever the jobs;
  - pytest-family files get their own TMPDIR and telemetry ledger too.

Each case builds a scratch repo with the runner, the limiter and fake `test_*.py`
files. No third-party deps. Run with `python3 tests/test_run_all_parallel.py`.
"""
import importlib.util
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _isolated_telemetry import isolate  # noqa: E402

isolate()

HERE = Path(__file__).resolve().parent
failures = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        failures.append(name)


# Every fake file shares ONE directory, `<scratch>/shared`, found from __file__.
PRELUDE = '''import os, sys, time, tempfile
from pathlib import Path
NAME = Path(__file__).stem
S = Path(__file__).resolve().parent.parent / "shared"
def put(sub, text=""):
    (S / sub).mkdir(parents=True, exist_ok=True)
    (S / sub / NAME).write_text(text)
def wait_for(sub, count, seconds):
    end = time.time() + seconds
    while time.time() < end:
        if len(list((S / sub).glob("*"))) >= count:
            return True
        time.sleep(0.05)
    return False
def enter():
    put("running")
    put("seen", str(len(list((S / "running").glob("*")))))
def leave():
    (S / "running" / NAME).unlink()
    put("done")
'''


def fake(body):
    return PRELUDE + body


# Holds the slot a moment, recording how many files were in flight with it.
HOLD = fake("enter()\ntime.sleep(0.6)\nleave()\n")
PASS = "print('ok')\n"
RED = "import sys\nprint('FAIL x')\nsys.exit(1)\n"


def rendezvous(count, seconds=6):
    """Joins the others and only passes if `count` files are alive at once."""
    return fake(f"enter()\nok = wait_for('running', {count}, {seconds})\n"
                "time.sleep(0.3)\nleave()\n"
                "print('ok' if ok else 'FAIL no rendezvous')\n"
                "sys.exit(0 if ok else 1)\n")


def scratch(files, limiter=None, runner=None):
    d = Path(tempfile.mkdtemp(prefix="runall-par-"))
    (d / "tests").mkdir()
    (d / "shared").mkdir()
    for n in ("run-all.sh", "_run_with_timeout.py"):
        shutil.copy(HERE / n, d / "tests" / n)
    if runner:
        (d / "tests" / "run-all.sh").write_text(runner)
    if limiter:
        (d / "tests" / "_run_with_timeout.py").write_text(limiter)
    for n, body in files.items():
        (d / "tests" / n).write_text(body)
    return d


def env_for(**extra):
    e = {k: v for k, v in os.environ.items()
         if k not in ("COLUMNS", "LINES", "CEPA_TEST_JOBS", "CEPA_TEST_TIMEOUT",
                      "CEPA_TELEMETRY_DIR")}
    e["SKIP_PYTEST"] = "1"
    e.update(extra)
    return e


def run(d, *args, **env):
    r = subprocess.run(["bash", str(d / "tests" / "run-all.sh"), *args],
                       cwd=d, env=env_for(**env), capture_output=True, text=True,
                       timeout=240)
    return r.returncode, r.stdout + r.stderr


def seen(d):
    s = d / "shared" / "seen"
    return [int(p.read_text()) for p in s.glob("*")] if s.is_dir() else []


def failed_list(out):
    lines = out.splitlines()
    if not any(l.startswith("com falha:") for l in lines):
        return []
    i = [n for n, l in enumerate(lines) if l.startswith("com falha:")][0]
    return [l for l in lines[i + 1:] if l.startswith("  - ")]


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def cleanup(d):
    shutil.rmtree(d, ignore_errors=True)


# ── overlap with the default, and its ceiling ────────────────────────────────
def test_default_overlaps():
    files = {f"test_a{i:02d}.py": rendezvous(8) for i in range(8)}
    files.update({f"test_b{i:02d}.py": HOLD for i in range(4)})
    d = scratch(files)
    rc, out = run(d)
    check("default: 8 files meet at once (rendezvous)", rc == 0, out)
    check("default: never more than 8 at once",
          seen(d) and max(seen(d)) <= 8, str(sorted(seen(d))))
    check("default: same verdict and count as serial",
          out.rstrip().endswith("tudo verde") and "arquivos rodados: 12 de 12" in out, out)
    check("default: every file has its ok line",
          len(re.findall(r"^  ok +tests/test_", out, re.M)) == 12, out)
    cleanup(d)


def test_jobs_limits():
    files = {f"test_h{i:02d}.py": HOLD for i in range(6)}
    d = scratch(files)
    rc, out = run(d, CEPA_TEST_JOBS="2")
    check("JOBS=2: green", rc == 0, out)
    check("JOBS=2: never more than 2 at once", max(seen(d)) <= 2, str(seen(d)))
    check("JOBS=2: two really overlap", max(seen(d)) == 2, str(seen(d)))
    cleanup(d)

    d = scratch(files)
    rc, out = run(d, CEPA_TEST_JOBS="1")
    check("JOBS=1: green", rc == 0, out)
    check("JOBS=1: strictly serial", seen(d) and max(seen(d)) == 1, str(seen(d)))
    cleanup(d)


def test_invalid_value_refused():
    for bad in ("0", "abc", "-1", "", "2.5", "08", "1000"):
        d = scratch({"test_x.py": fake("put('ran')\n")})
        rc, out = run(d, CEPA_TEST_JOBS=bad)
        check(f"CEPA_TEST_JOBS={bad!r}: exit 2 naming the variable",
              rc == 2 and "CEPA_TEST_JOBS" in out, f"rc={rc} {out}")
        check(f"CEPA_TEST_JOBS={bad!r}: nothing ran, nothing green",
              not (d / "shared" / "ran").exists() and "tudo verde" not in out, out)
        cleanup(d)


# ── verdicts ─────────────────────────────────────────────────────────────────
def test_red_among_green():
    files = {
        "test_a_slowred.py": fake("time.sleep(1.5)\nprint('FAIL slow')\nsys.exit(1)\n"),
        "test_b_green.py": PASS,
        "test_c_green.py": PASS,
        "test_z_fastred.py": RED,
    }
    d = scratch(files)
    rc, out = run(d)
    check("red among greens: exit 1", rc == 1, out)
    check("red files are named in selection order, not finishing order",
          failed_list(out) == ["  - tests/test_a_slowred.py", "  - tests/test_z_fastred.py"],
          str(failed_list(out)))
    check("greens still reported ok",
          "ok    tests/test_b_green.py" in out and "ok    tests/test_c_green.py" in out, out)
    check("count line is complete", "arquivos rodados: 4 de 4" in out, out)
    check("FALHA block carries the failure line",
          re.search(r"FALHA +tests/test_z_fastred\.py +\(saída 1\)", out)
          and "FAIL x" in out, out)
    cleanup(d)


def test_timeout_is_per_file():
    files = {
        "test_hang.py": fake("time.sleep(300)\n"),
        "test_g1.py": fake("time.sleep(1)\nprint('ok')\n"),
        "test_g2.py": PASS,
    }
    d = scratch(files)
    rc, out = run(d, CEPA_TEST_TIMEOUT="3")
    check("timeout: exit 1", rc == 1, out)
    check("timeout: the hanging file is named with its ceiling",
          failed_list(out) == ["  - tests/test_hang.py  [TIMEOUT 3s]"], str(failed_list(out)))
    check("timeout: the others are untouched",
          "ok    tests/test_g1.py" in out and "ok    tests/test_g2.py" in out, out)
    check("timeout: block says TIMEOUT", re.search(r"^TIMEOUT tests/test_hang\.py", out, re.M), out)
    cleanup(d)


# ── isolation ────────────────────────────────────────────────────────────────
def test_own_tmpdir_and_telemetry():
    body = fake("import os\n"
                "put('tmp', tempfile.gettempdir() + '\\n' + os.environ['CEPA_TELEMETRY_DIR'])\n"
                "# stay alive until all three are here, so the dirs coexist\n"
                "put('running'); wait_for('running', 3, 6); time.sleep(0.3)\n"
                "assert Path(tempfile.gettempdir()).is_dir()\n")
    d = scratch({f"test_t{i}.py": body for i in range(3)})
    base = Path(tempfile.mkdtemp(prefix="runall-base-"))
    rc, out = run(d, TMPDIR=str(base))
    rows = [p.read_text().split("\n") for p in (d / "shared" / "tmp").glob("*")]
    tmps = [r[0] for r in rows]
    teles = [r[1] for r in rows]
    check("own tmp: green", rc == 0, out)
    check("own tmp: each file saw a different TMPDIR", len(set(tmps)) == 3, str(tmps))
    check("own tmp: each file saw a different telemetry ledger", len(set(teles)) == 3, str(teles))
    check("own tmp: telemetry sits inside the file's TMPDIR",
          all(t.startswith(m) for t, m in zip(teles, tmps)), str(rows))
    check("own tmp: path stays short (tests embed it in 99-column lines and unix sockets)",
          all(len(m) <= 24 for m in tmps), str(tmps))
    check("own tmp: removed afterwards, parent included",
          not any(Path(m).exists() or Path(m).parent.exists() for m in tmps), str(tmps))
    cleanup(d)
    shutil.rmtree(base, ignore_errors=True)

    d = scratch({f"test_t{i}.py": body for i in range(2)})
    rc, out = run(d, CEPA_TELEMETRY_DIR="/preset/ledger")
    teles = {p.read_text().split("\n")[1] for p in (d / "shared" / "tmp").glob("*")}
    check("a CEPA_TELEMETRY_DIR set from outside is respected", teles == {"/preset/ledger"}, str(teles))
    cleanup(d)


def test_serial_marker_runs_alone_at_the_end():
    alone = ("# serial check: shares a fixed port with the others\n" + PRELUDE +
             "others = {p.name for p in (S / 'done').glob('*')}\n"
             "enter()\n"
             "time.sleep(0.4)\n"
             "alone = len(list((S / 'running').glob('*'))) == 1\n"
             "leave()\n"
             "ok = alone and len(others) == 4\n"
             "print('ok' if ok else f'FAIL alone={alone} others={sorted(others)}')\n"
             "sys.exit(0 if ok else 1)\n")
    files = {"test_0_serial.py": alone}      # first in selection order, yet runs last
    files.update({f"test_p{i}.py": HOLD for i in range(4)})
    d = scratch(files)
    rc, out = run(d)
    check("serial marker: green, alone and after the parallel batch", rc == 0, out)
    check("serial marker: counted like any other file", "arquivos rodados: 5 de 5" in out, out)
    # Only the per-file result lines: the "mais lentos:" block of the summary also
    # names the files, ordered by whole-second durations, so it says nothing here.
    lines = [l for l in out.splitlines() if l.startswith("  ok    tests/test_")]
    check("serial marker: its line prints last", lines and "test_0_serial" in lines[-1], str(lines))
    cleanup(d)


# ── signals ──────────────────────────────────────────────────────────────────
HANGER = fake("import subprocess\n"
              "kid = subprocess.Popen(['sleep', '300'])\n"
              "put('pids', f'{os.getpid()} {kid.pid} {tempfile.gettempdir()}')\n"
              "time.sleep(300)\n")


def test_signal_leaves_no_orphan():
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):
        d = scratch({f"test_w{i}.py": HANGER for i in range(3)})
        base = Path(tempfile.mkdtemp(prefix="runall-sig-"))
        proc = subprocess.Popen(
            ["bash", str(d / "tests" / "run-all.sh")], cwd=d,
            env=env_for(TMPDIR=str(base), CEPA_TEST_TIMEOUT="120"),
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        pids_dir = d / "shared" / "pids"
        end = time.time() + 30
        while time.time() < end and len(list(pids_dir.glob("*"))) < 3:
            time.sleep(0.1)
        rows = [p.read_text().split(None, 2) for p in pids_dir.glob("*")]
        name = signal.Signals(sig).name
        check(f"{name}: all three files were running", len(rows) == 3, str(rows))
        proc.send_signal(sig)       # the runner ONLY, not its group
        try:
            proc.wait(timeout=20)
            exited = True
        except subprocess.TimeoutExpired:
            exited = False
            proc.kill()
        time.sleep(0.5)
        pids = [int(x) for r in rows for x in r[:2]]
        check(f"{name}: runner exits non-zero", exited and proc.returncode != 0,
              f"rc={proc.returncode}")
        check(f"{name}: no test process or child is left",
              not [p for p in pids if alive(p)], str([p for p in pids if alive(p)]))
        parents = {str(Path(r[2].strip()).parent) for r in rows}
        check(f"{name}: temp dirs are gone", not [p for p in parents if Path(p).exists()],
              str(parents))
        for p in pids:
            if alive(p):
                os.kill(p, signal.SIGKILL)
        cleanup(d)
        shutil.rmtree(base, ignore_errors=True)


def test_deaf_limiter_is_killed_after_grace():
    # A running file whose limiter ignores SIGTERM past the 5 s grace: the
    # runner must fall back to SIGKILL, not hang or leave it behind.
    deaf = ("import os, signal, sys, time\n"
            "for s in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT, signal.SIGQUIT):\n"
            "    signal.signal(s, signal.SIG_IGN)\n"
            "p = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'shared', 'deaf.pid')\n"
            "open(p, 'w').write(str(os.getpid()))\n"
            "time.sleep(600)\n")
    d = scratch({"test_deaf.py": PASS}, limiter=deaf)
    base = Path(tempfile.mkdtemp(prefix="runall-deaf-"))
    proc = subprocess.Popen(
        ["bash", str(d / "tests" / "run-all.sh")], cwd=d,
        env=env_for(TMPDIR=str(base), CEPA_TEST_TIMEOUT="120"),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    pidfile = d / "shared" / "deaf.pid"
    end = time.time() + 30
    while time.time() < end and not (pidfile.exists() and pidfile.read_text().strip()):
        time.sleep(0.1)
    started = pidfile.exists() and pidfile.read_text().strip() != ""
    check("deaf limiter: it started", started)
    pid = int(pidfile.read_text()) if started else 0
    proc.send_signal(signal.SIGTERM)
    try:
        proc.wait(timeout=30)
        exited = True
    except subprocess.TimeoutExpired:
        exited = False
        proc.kill()
    time.sleep(0.5)
    check("deaf limiter: runner exits non-zero", exited and proc.returncode != 0,
          f"rc={proc.returncode}")
    check("deaf limiter: it was SIGKILLed", pid and not alive(pid), str(pid))
    check("deaf limiter: the runner's ra.* dir is gone",
          not list(base.glob("ra.*")), str(list(base.glob("ra.*"))))
    if pid and alive(pid):
        os.kill(pid, signal.SIGKILL)
    cleanup(d)
    shutil.rmtree(base, ignore_errors=True)


# ── SIGKILL: the runner cannot clean up, so the limiters must ────────────────
# The same hanger, also recording its limiter's pid (its parent).
ABANDONED = HANGER.replace("put('pids'", "put('limiter', str(os.getppid()))\nput('pids'")


def sigkill_case(family, body, **env):
    """kill -9 on a runner with 8 hanging files of one family, in both shapes."""
    for shape in ("runner pid only", "runner process group"):
        label = f"SIGKILL {family}{shape}"
        d = scratch({f"test_w{i}.py": body for i in range(8)})
        base = Path(tempfile.mkdtemp(prefix="runall-kill-"))
        bystander = subprocess.Popen(["sleep", "300"], start_new_session=True)
        proc = None
        pids, tmps = [], []
        try:
            proc = subprocess.Popen(
                ["bash", str(d / "tests" / "run-all.sh")], cwd=d,
                env=env_for(TMPDIR=str(base), CEPA_TEST_TIMEOUT="120",
                            CEPA_TEST_JOBS="8", **env),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True)
            rows = []
            end = time.time() + 30
            while time.time() < end:
                rows = [p.read_text().split(None, 2)
                        for p in (d / "shared" / "pids").glob("*")]
                if len(rows) == 8 and all(len(r) == 3 for r in rows):
                    break
                time.sleep(0.1)
            limiters = [int(p.read_text())
                        for p in (d / "shared" / "limiter").glob("*")]
            tmps = [Path(r[2].strip()) for r in rows]
            pids = limiters + [int(x) for r in rows for x in r[:2]]
            check(f"{label}: 8 files were running",
                  len(rows) == 8 and len(limiters) == 8 and all(map(alive, pids)),
                  str(rows))
            if shape == "runner pid only":
                proc.kill()
            else:
                os.killpg(proc.pid, signal.SIGKILL)   # the scratch runner's own group
            proc.wait(timeout=20)
            end = time.time() + 8
            while time.time() < end and any(map(alive, pids)):
                time.sleep(0.1)
            left = {"limiters": [p for p in limiters if alive(p)],
                    "tests": [int(r[0]) for r in rows if alive(int(r[0]))],
                    "children": [int(r[1]) for r in rows if alive(int(r[1]))]}
            for what, survivors in left.items():
                check(f"{label}: no {what} left", pids and not survivors,
                      str(survivors))
            check(f"{label}: a bystander outside the run is alive",
                  bystander.poll() is None)
        finally:
            for p in pids:                      # exact recorded pids only
                if p > 1 and alive(p):
                    os.kill(p, signal.SIGKILL)
            for p in (proc, bystander):
                if p is not None:
                    p.kill()
                    p.wait()
            for t in tmps:                      # kill -9 also leaves the ra.* dir
                if t.parent.name.startswith("ra."):
                    shutil.rmtree(t.parent, ignore_errors=True)
            cleanup(d)
            shutil.rmtree(base, ignore_errors=True)


def test_sigkill_leaves_no_orphan():
    sigkill_case("", ABANDONED)


def test_sigkill_leaves_no_pytest_orphan():
    # The runner launches the pytest family on its own line, so it needs its own
    # proof. find_spec for the same reason as in test_pytest_family_in_pool.
    if importlib.util.find_spec("pytest") is None:
        print("  skip SIGKILL pytest family: pytest is not importable here "
              "(case did NOT run)")
        return
    sigkill_case("pytest family, ", "import pytest\n" + ABANDONED,
                 SKIP_PYTEST="0", PYTHON=sys.executable)


RUNNER_VAR = "CEPA_TEST_RUNNER_PID"


def test_runner_pid_is_not_visible_to_tests():
    body = fake(f"got = os.environ.get('{RUNNER_VAR}')\n"
                "print('ok' if got is None else f'FAIL leaked {got}')\n"
                "sys.exit(0 if got is None else 1)\n")
    d = scratch({"test_v.py": body})
    rc, out = run(d)
    check("runner pid variable: not visible to the test process", rc == 0, out)
    cleanup(d)


LIMITER = HERE / "_run_with_timeout.py"


def limiter_env(**extra):
    e = {k: v for k, v in os.environ.items() if k != RUNNER_VAR}
    e.update(extra)
    return e


def limit_argv(argv, **env):
    """The repo's limiter, called directly, running `argv` under it."""
    return subprocess.run([sys.executable, str(LIMITER), "30", *argv],
                          env=limiter_env(**env), capture_output=True, text=True,
                          timeout=60)


def limit(code, **env):
    return limit_argv([sys.executable, "-c", code], **env)


def test_limiter_without_the_runner_is_unchanged():
    # Same process group as the caller, so Ctrl-C on a direct run still reaches it.
    code = "import os, sys; print(os.getpgid(os.getppid())); sys.exit(7)"
    for label, env in [("unset", {})] + [
            (repr(v), {RUNNER_VAR: v}) for v in ("", "0", "1", "-1", "abc")]:
        r = limit(code, **env)
        check(f"limiter, variable {label}: same exit code and same process group",
              r.returncode == 7 and r.stdout.split() == [str(os.getpgrp())],
              f"rc={r.returncode} {r.stdout} {r.stderr}")


def test_runner_gone_before_the_start():
    gone = subprocess.Popen(["true"])
    gone.wait()
    r = limit("print('ran')", **{RUNNER_VAR: str(gone.pid)})
    check("limiter, runner already gone: the test is not started, exit non-zero",
          r.returncode != 0 and "ran" not in r.stdout, f"rc={r.returncode} {r.stdout}")
    # A command that does not exist tells "never launched" from "launched and
    # killed by the polling": launching it would raise, exit 1 with a traceback.
    r = limit_argv(["/nonexistent/cepa-no-such-command"], **{RUNNER_VAR: str(gone.pid)})
    check("limiter, runner already gone: the command is never launched (exit 125)",
          r.returncode == 125 and "Traceback" not in r.stderr,
          f"rc={r.returncode} {r.stderr}")


def test_kill_group_never_signals_0_1_or_minus_1():
    # killpg is a recorder from before the import until the end: no real signal
    # can leave this case, even with the guard broken.
    calls = []
    real_killpg = os.killpg
    os.killpg = lambda pid, sig: calls.append((pid, sig))
    try:
        spec = importlib.util.spec_from_file_location("_limiter_under_test", LIMITER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        for pid in (0, 1, -1):
            mod.kill_group(pid)
        refused = list(calls)
        calls.clear()
        mod.kill_group(4242)
    finally:
        os.killpg = real_killpg
    check("kill_group: no signal for pid 0, 1 or -1", refused == [], str(refused))
    check("kill_group: a normal pid gets one SIGKILL",
          calls == [(4242, signal.SIGKILL)], str(calls))


def test_sigint_on_the_limiter_alone_kills_the_group():
    d = Path(tempfile.mkdtemp(prefix="runall-int-"))
    pidfile = d / "pids"
    code = ("import os, subprocess, time\n"
            "kid = subprocess.Popen(['sleep', '300'])\n"
            f"open({str(d / 'tmp')!r}, 'w').write(f'{{os.getpid()}} {{kid.pid}}')\n"
            f"os.rename({str(d / 'tmp')!r}, {str(pidfile)!r})\n"
            "time.sleep(300)\n")
    proc = None
    pids = []
    try:
        proc = subprocess.Popen(
            [sys.executable, str(LIMITER), "120", sys.executable, "-c", code],
            env=limiter_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True,
            preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
        end = time.time() + 30
        while time.time() < end and not pidfile.exists():
            time.sleep(0.05)
        if pidfile.exists():
            pids = [int(x) for x in pidfile.read_text().split()]
        check("SIGINT on the limiter: the test and its child were running",
              len(pids) == 2 and all(map(alive, pids)), str(pids))
        proc.send_signal(signal.SIGINT)         # the limiter ONLY
        proc.wait(timeout=20)
        end = time.time() + 5
        while time.time() < end and any(map(alive, pids)):
            time.sleep(0.1)
        check("SIGINT on the limiter: it exits non-zero", proc.returncode != 0,
              f"rc={proc.returncode}")
        check("SIGINT on the limiter: the test's child is dead",
              pids and not alive(pids[1]), str(pids))
    finally:
        for p in pids:                          # exact recorded pids only
            if p > 1 and alive(p):
                os.kill(p, signal.SIGKILL)
        if proc is not None:
            proc.kill()
            proc.wait()
        cleanup(d)


# ── a worker that vanishes ───────────────────────────────────────────────────
def test_vanished_worker_is_red():
    real = (HERE / "_run_with_timeout.py").read_text()
    hook = ("def main(argv):\n"
            "    if any('vanish' in a for a in argv):\n"
            "        os.kill(os.getpid(), signal.SIGKILL)\n")
    assert "def main(argv):\n" in real
    limiter = real.replace("def main(argv):\n", hook, 1)
    files = {"test_a_ok.py": PASS, "test_b_vanish.py": PASS, "test_c_ok.py": PASS}
    d = scratch(files, limiter=limiter)
    rc, out = run(d)
    check("vanished worker: exit 1, never green", rc == 1 and "tudo verde" not in out, out)
    check("vanished worker: named under 'com falha:'",
          any(l.startswith("  - tests/test_b_vanish.py") for l in failed_list(out)), out)
    check("vanished worker: still counted", "arquivos rodados: 3 de 3" in out, out)
    check("vanished worker: the others are ok",
          "ok    tests/test_a_ok.py" in out and "ok    tests/test_c_ok.py" in out, out)
    cleanup(d)


def test_sigint_is_not_inherited_as_ignored():
    body = fake("import signal\n"
                "ok = signal.getsignal(signal.SIGINT) is not signal.SIG_IGN\n"
                "print('ok' if ok else 'FAIL SIGINT arrives ignored')\n"
                "sys.exit(0 if ok else 1)\n")
    d = scratch({f"test_i{i}.py": body for i in range(3)})
    rc, out = run(d)
    check("a file started in the background gets a live SIGINT", rc == 0, out)
    cleanup(d)


def test_sigquit_is_not_inherited_as_ignored():
    # Same hand-me-down as SIGINT: the limiter must give the test process back
    # SIGQUIT's default (not SIG_IGN), or a test that relies on it never sees it.
    body = fake("import signal\n"
                "got = signal.getsignal(signal.SIGQUIT)\n"
                "ok = got == signal.SIG_DFL\n"
                "print('ok' if ok else f'FAIL SIGQUIT arrives as {got!r}')\n"
                "sys.exit(0 if ok else 1)\n")
    d = scratch({f"test_q{i}.py": body for i in range(3)})
    rc, out = run(d)
    check("a file started in the background gets SIGQUIT's default", rc == 0, out)
    cleanup(d)


# ── the pytest family under the pool ─────────────────────────────────────────
def test_pytest_family_in_pool():
    # find_spec, not `import pytest`: the runner files any line starting with
    # `import pytest` under the pytest family, and this is a script-family file.
    if importlib.util.find_spec("pytest") is None:
        print("  skip pytest family under the pool: pytest is not importable here "
              "(case did NOT run)")
        return
    files = {
        "test_a_pyred.py": "import pytest\n\ndef test_red():\n    assert False\n",
        "test_b_pygreen.py": "import pytest\n\ndef test_green():\n    assert True\n",
        "test_c_pyhang.py": "import pytest, time\n\ndef test_hang():\n    time.sleep(300)\n",
        "test_d_scriptgreen.py": PASS,
    }
    d = scratch(files)
    rc, out = run(d, SKIP_PYTEST="0", PYTHON=sys.executable, CEPA_TEST_TIMEOUT="12")
    check("pytest pool: exit 1", rc == 1, out)
    check("pytest pool: red and over-ceiling files are named, green is not",
          failed_list(out) == ["  - tests/test_a_pyred.py",
                               "  - tests/test_c_pyhang.py  [TIMEOUT 12s]"],
          str(failed_list(out)))
    check("pytest pool: all four counted", "arquivos rodados: 4 de 4" in out, out)
    check("pytest pool: block says TIMEOUT for the hanging pytest file",
          re.search(r"^TIMEOUT tests/test_c_pyhang\.py", out, re.M), out)
    check("pytest pool: the script file is still ok",
          "ok    tests/test_d_scriptgreen.py" in out, out)
    cleanup(d)


# ── --real-claude stays serial ───────────────────────────────────────────────
REAL_MARK = "# real-claude" + " check"     # never a line start in THIS file


def test_real_claude_runs_one_at_a_time():
    # Each marked file waits up to 1.5 s for a SECOND file to show up. Serial: the
    # wait always runs out (so green needs no clock). If the runner let them
    # overlap with the default jobs, they would meet and both go red.
    body = (REAL_MARK + "\n" + fake(
        "enter()\n"
        "met = wait_for('running', 2, 1.5)\n"
        "leave()\n"
        "print('FAIL overlapped with another real-claude file' if met else 'ok')\n"
        "sys.exit(1 if met else 0)\n"))
    d = scratch({"test_rc1.py": body, "test_rc2.py": body})
    bindir = d / "bin"
    bindir.mkdir()
    stub = bindir / "claude"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    rc, out = run(d, "--real-claude", PATH=f"{bindir}:{os.environ['PATH']}")
    check("--real-claude: both marked files ran, green",
          rc == 0 and "arquivos rodados: 2 de 2" in out, out)
    check("--real-claude: the files never overlapped (default jobs)",
          "overlapped" not in out and seen(d) == [1, 1], f"{seen(d)} {out}")
    cleanup(d)


def test_pytest_own_tmpdir_and_telemetry():
    if importlib.util.find_spec("pytest") is None:
        print("  skip pytest own tmp: pytest is not importable here (case did NOT run)")
        return
    body = ("import pytest\n"
            "import os, tempfile, time\n"
            "from pathlib import Path\n\n"
            "def test_dirs():\n"
            "    S = Path(__file__).resolve().parent.parent / 'shared'\n"
            "    (S / 'tmp').mkdir(parents=True, exist_ok=True)\n"
            "    (S / 'running').mkdir(exist_ok=True)\n"
            "    n = Path(__file__).stem\n"
            "    (S / 'tmp' / n).write_text(tempfile.gettempdir() + '\\n'"
            " + os.environ['CEPA_TELEMETRY_DIR'])\n"
            "    (S / 'running' / n).write_text('')\n"
            "    end = time.time() + 6\n"
            "    while time.time() < end and len(list((S / 'running').glob('*'))) < 3:\n"
            "        time.sleep(0.05)\n"
            "    time.sleep(0.3)\n")
    d = scratch({f"test_pt{i}.py": body for i in range(3)})
    base = Path(tempfile.mkdtemp(prefix="runall-base-"))
    rc, out = run(d, SKIP_PYTEST="0", PYTHON=sys.executable, TMPDIR=str(base))
    rows = [p.read_text().split("\n") for p in (d / "shared" / "tmp").glob("*")]
    tmps = [r[0] for r in rows]
    teles = [r[1] for r in rows]
    check("pytest own tmp: green, all three ran", rc == 0 and len(rows) == 3, out)
    check("pytest own tmp: each file saw a different TMPDIR", len(set(tmps)) == 3, str(tmps))
    check("pytest own tmp: each file saw a different telemetry ledger",
          len(set(teles)) == 3, str(teles))
    check("pytest own tmp: telemetry sits inside the file's TMPDIR",
          all(t.startswith(m) for t, m in zip(teles, tmps)), str(rows))
    check("pytest own tmp: removed afterwards",
          not any(Path(m).exists() for m in tmps), str(tmps))
    cleanup(d)
    shutil.rmtree(base, ignore_errors=True)


# ── a file that leaves no result ─────────────────────────────────────────────
def test_no_result_is_red():
    # No honest run reaches `[SEM RESULTADO]`: every worker, even a SIGKILLed one,
    # goes through `registrar`. So this runs on a MUTATED COPY of run-all.sh in
    # the scratch dir, where `registrar` forgets to mark test_b_lost.py as done.
    real = (HERE / "run-all.sh").read_text()
    mark = "  r_feito[$idx]=1\n"
    assert real.count(mark) == 1
    runner = real.replace(
        mark, '  case "$t" in *test_b_lost*) ;; *) r_feito[$idx]=1 ;; esac\n', 1)
    files = {"test_a_ok.py": PASS, "test_b_lost.py": PASS, "test_c_ok.py": PASS}
    d = scratch(files, runner=runner)
    rc, out = run(d)
    check("no result: exit 1, never green", rc == 1 and "tudo verde" not in out, out)
    check("no result: named under 'com falha:' as [SEM RESULTADO]",
          failed_list(out) == ["  - tests/test_b_lost.py  [SEM RESULTADO]"],
          str(failed_list(out)))
    check("no result: the others are ok",
          "ok    tests/test_a_ok.py" in out and "ok    tests/test_c_ok.py" in out, out)
    cleanup(d)


def main():
    test_default_overlaps()
    test_jobs_limits()
    test_invalid_value_refused()
    test_red_among_green()
    test_timeout_is_per_file()
    test_own_tmpdir_and_telemetry()
    test_serial_marker_runs_alone_at_the_end()
    test_signal_leaves_no_orphan()
    test_deaf_limiter_is_killed_after_grace()
    test_sigkill_leaves_no_orphan()
    test_sigkill_leaves_no_pytest_orphan()
    test_runner_pid_is_not_visible_to_tests()
    test_limiter_without_the_runner_is_unchanged()
    test_runner_gone_before_the_start()
    test_kill_group_never_signals_0_1_or_minus_1()
    test_sigint_on_the_limiter_alone_kills_the_group()
    test_vanished_worker_is_red()
    test_sigint_is_not_inherited_as_ignored()
    test_sigquit_is_not_inherited_as_ignored()
    test_pytest_family_in_pool()
    test_pytest_own_tmpdir_and_telemetry()
    test_real_claude_runs_one_at_a_time()
    test_no_result_is_red()
    print(f"\n{'FAIL' if failures else 'ok'}: {len(failures)} falha(s)")
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
