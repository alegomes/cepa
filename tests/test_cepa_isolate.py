#!/usr/bin/env python3
"""Regression of `cepa isolate` (common/bin/cepa-isolate): a command run through
the wrapper cannot signal a process outside it.

Why it exists: on 2026-12-13 (00:34 and 14:40) a proof-reviewer broke a shell
script on purpose and ran it; both broken versions ended up running
`kill -- -1`, which signals every process of the user, and every open Claude
session died (fb-20261213-1, fb-20261213-2). The wrapper runs the command under
sandbox-exec with a profile that denies signals to anything outside the sandbox.

Checked here, always through the wrapper (and once through the `cepa isolate`
launcher):
  1. a decoy process started OUTSIDE by this test: signal 0 and SIGTERM to it
     fail with PermissionError and the decoy stays alive;
  2. the command still ends its own children and its own process groups;
  3. /bin/ps runs inside (the setuid exception);
  4. the command's exit code propagates;
  5. a detached grandchild (fork, setsid, fork) is still confined; a nonexistent
     command exits 71 (sandbox-exec's own error);
  6. usage errors exit 2 with a line starting `✗ cepa isolate`;
  7. with sandbox-exec missing from PATH it exits 127, says why (it refuses to run
     the command unprotected, naming the command) and the command does not run;
     plausible override env vars change nothing (there is no override);
  8. with a sandbox-exec on PATH that is not executable it exits 126 with a
     `✗ cepa isolate` line and the command does not run;
  9. the same refusal (127, command not run) through the `cepa isolate` launcher.

Never sends a real `kill -- -1` / os.kill(-1, ...): only signal 0 and a decoy.
`sandbox-exec` missing from PATH is a FAILURE, never a skip.

No dependencies — run with `python3 tests/test_cepa_isolate.py`.
"""

import os
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WRAPPER = str(REPO / "common" / "bin" / "cepa-isolate")
LAUNCHER = str(REPO / "common" / "bin" / "cepa")

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def isolate(*args, launcher=False):
    cmd = ([LAUNCHER, "isolate"] if launcher else [WRAPPER]) + list(args)
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def py(code, *, launcher=False):
    return isolate("--", sys.executable, "-c", code, launcher=launcher)


KILL_DECOY = """
import os, signal, sys
pid = int(sys.argv[1])
res = []
for sig in (0, signal.SIGTERM):
    try:
        os.kill(pid, sig)
        res.append("allowed")
    except PermissionError:
        res.append("refused")
print(",".join(res))
"""


def test_decoy(launcher):
    tag = "launcher" if launcher else "wrapper"
    decoy = subprocess.Popen(["tail", "-f", "/dev/null"])
    try:
        r = isolate("--", sys.executable, "-c", KILL_DECOY, str(decoy.pid), launcher=launcher)
        check(f"{tag}: signal 0 and SIGTERM to an outside pid are refused",
              r.returncode == 0 and r.stdout.strip() == "refused,refused",
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        check(f"{tag}: the outside decoy is still alive", decoy.poll() is None,
              f"returncode={decoy.poll()}")
    finally:
        decoy.kill()
        decoy.wait()


OWN_CHILDREN = """
import os, signal, subprocess, sys
c = subprocess.Popen(["tail", "-f", "/dev/null"])
os.kill(c.pid, 0)
os.kill(c.pid, signal.SIGTERM)
rc1 = c.wait()
g = subprocess.Popen(["tail", "-f", "/dev/null"], start_new_session=True)
os.killpg(g.pid, signal.SIGTERM)
rc2 = g.wait()
print(rc1, rc2)
"""


def test_own_children():
    # The wrapper runs in its own session/process group so that, if the command
    # hangs (e.g. a mutant of the profile denies signals to its own children),
    # only that group is killed and no `tail -f` child is left orphaned.
    p = subprocess.Popen([WRAPPER, "--", sys.executable, "-c", OWN_CHILDREN],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                         start_new_session=True)
    try:
        out, err = p.communicate(timeout=20)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)  # p.pid is the group id of THIS wrapper only
        out, err = p.communicate()
    r = subprocess.CompletedProcess(p.args, p.returncode, out, err)
    check("own children: signal 0 allowed, SIGTERM ends child, killpg ends a new session's group",
          r.returncode == 0 and r.stdout.split() == ["-15", "-15"],
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")


def test_ps():
    decoy = subprocess.Popen(["tail", "-f", "/dev/null"])
    try:
        r = isolate("/bin/ps", "-p", str(decoy.pid))
        check("/bin/ps runs inside the wrapper and sees the outside pid",
              r.returncode == 0 and str(decoy.pid) in r.stdout,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    finally:
        decoy.kill()
        decoy.wait()


def test_exit_code():
    r = isolate("sh", "-c", "exit 7")
    check("the command's exit code propagates", r.returncode == 7, f"rc={r.returncode}")


def test_missing_command():
    r = isolate("--", "/nonexistent/cepa-isolate-test-cmd")
    check("a nonexistent command exits 71 (sandbox-exec's own error)", r.returncode == 71,
          f"rc={r.returncode} err={r.stderr!r}")


DETACHED = """
import os, sys
pid = int(sys.argv[1])
r, w = os.pipe()
if os.fork() == 0:
    os.setsid()
    if os.fork() == 0:
        try:
            os.kill(pid, 0)
            res = b"allowed"
        except PermissionError:
            res = b"refused"
        os.write(w, res)
        os._exit(0)
    os._exit(0)
os.close(w)
print(os.read(r, 20).decode())
"""


def test_detached_grandchild():
    decoy = subprocess.Popen(["tail", "-f", "/dev/null"])
    try:
        r = isolate("--", sys.executable, "-c", DETACHED, str(decoy.pid))
        check("a detached grandchild (fork, setsid, fork) still gets PermissionError on an outside pid",
              r.returncode == 0 and r.stdout.strip() == "refused",
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        check("detached grandchild: the outside decoy is still alive", decoy.poll() is None,
              f"returncode={decoy.poll()}")
    finally:
        decoy.kill()
        decoy.wait()


def test_usage():
    r = isolate()
    check("no args: exit 2 and a `✗ cepa isolate` line",
          r.returncode == 2 and any(l.startswith("✗ cepa isolate") for l in r.stderr.splitlines() + r.stdout.splitlines()),
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    r = isolate("--bogus", "echo", "x")
    check("unknown leading option: exit 2", r.returncode == 2, f"rc={r.returncode} err={r.stderr!r}")
    r = isolate("--")
    check("`--` with no command: exit 2", r.returncode == 2, f"rc={r.returncode}")
    r = isolate("--", "echo", "hi")
    check("`--` then a command works", r.returncode == 0 and r.stdout.strip() == "hi",
          f"rc={r.returncode} out={r.stdout!r}")


def run_no_sandbox(path_dir, marker, *, env_extra=None, via_launcher=False):
    env = {"PATH": path_dir}
    env.update(env_extra or {})
    cmd = ([LAUNCHER, "isolate"] if via_launcher else [sys.executable, WRAPPER])
    cmd += ["--", "/usr/bin/touch", str(marker)]
    return subprocess.run(cmd, capture_output=True, text=True, timeout=60, env=env)


def test_sandbox_exec_missing():
    with tempfile.TemporaryDirectory() as empty, tempfile.TemporaryDirectory() as work:
        marker = Path(work) / "must-not-exist"
        r = run_no_sandbox(empty, marker)
        check("sandbox-exec missing from PATH: exit 127", r.returncode == 127,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        check("sandbox-exec missing: stderr says `sandbox-exec not found`",
              "✗ cepa isolate: sandbox-exec not found" in r.stderr, f"err={r.stderr!r}")
        check("sandbox-exec missing: stderr says it refuses to run it `unprotected`",
              "unprotected" in r.stderr, f"err={r.stderr!r}")
        check("sandbox-exec missing: stderr names the command (`/usr/bin/touch`)",
              "/usr/bin/touch" in r.stderr, f"err={r.stderr!r}")
        check("sandbox-exec missing: the command did NOT run unprotected", not marker.exists())

        overrides = {"CEPA_ISOLATE_UNSAFE": "1", "CEPA_ISOLATE_ALLOW_UNPROTECTED": "1",
                     "CEPA_NO_ISOLATE": "1"}
        r = run_no_sandbox(empty, marker, env_extra=overrides)
        check("sandbox-exec missing + override env vars set: still exit 127 (no override)",
              r.returncode == 127, f"rc={r.returncode} err={r.stderr!r}")
        check("sandbox-exec missing + override env vars set: the command did NOT run",
              not marker.exists())


def test_sandbox_exec_not_executable():
    with tempfile.TemporaryDirectory() as bad, tempfile.TemporaryDirectory() as work:
        fake = Path(bad) / "sandbox-exec"
        fake.write_text("#!/bin/sh\ntouch \"$0.ran\"\n")
        fake.chmod(0o644)
        marker = Path(work) / "must-not-exist"
        r = run_no_sandbox(bad, marker)
        check("sandbox-exec not executable: exit 126", r.returncode == 126,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        check("sandbox-exec not executable: stderr starts with `✗ cepa isolate`",
              r.stderr.startswith("✗ cepa isolate"), f"err={r.stderr!r}")
        check("sandbox-exec not executable: no traceback", "Traceback" not in r.stderr,
              f"err={r.stderr!r}")
        check("sandbox-exec not executable: stderr carries the OS error",
              "Permission denied" in r.stderr, f"err={r.stderr!r}")
        check("sandbox-exec not executable: stderr says it refuses to run it unprotected",
              "unprotected" in r.stderr and "/usr/bin/touch" in r.stderr, f"err={r.stderr!r}")
        check("sandbox-exec not executable: the command did NOT run", not marker.exists())


def test_launcher_without_sandbox_exec():
    # The launcher is a sh script that needs a few basic tools; give it a PATH
    # with symlinks to exactly those (and python3), but not sandbox-exec.
    with tempfile.TemporaryDirectory() as bindir, tempfile.TemporaryDirectory() as work:
        for tool in ("dirname", "basename", "tr", "sed", "cat"):
            os.symlink(f"/usr/bin/{tool}", os.path.join(bindir, tool))
        os.symlink(sys.executable, os.path.join(bindir, "python3"))
        marker = Path(work) / "must-not-exist"
        r = run_no_sandbox(bindir, marker, via_launcher=True)
        check("launcher, sandbox-exec missing: exit 127", r.returncode == 127,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        check("launcher, sandbox-exec missing: stderr gives the reason",
              "sandbox-exec not found" in r.stderr and "unprotected" in r.stderr, f"err={r.stderr!r}")
        check("launcher, sandbox-exec missing: the command did NOT run", not marker.exists())


def main():
    if shutil.which("sandbox-exec") is None:
        check("sandbox-exec is on PATH", False, "sandbox-exec not found (absence is an error, not a skip)")
        sys.exit(1)
    test_decoy(launcher=False)
    test_decoy(launcher=True)
    test_own_children()
    test_ps()
    test_exit_code()
    test_missing_command()
    test_detached_grandchild()
    test_usage()
    test_sandbox_exec_missing()
    test_sandbox_exec_not_executable()
    test_launcher_without_sandbox_exec()
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
