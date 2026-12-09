#!/usr/bin/env python3
"""`cepa-run pending` is a `working` agent of the Herdr desktop app only while it
closes a landed run and reinstalls the plugins, and drops the row when it exits
(docs/spec/land-reporta-ao-herdr.md, CS-6).

In a terminal of the Herdr desktop app (a pseudo-terminal with `HC_TERMINAL_ID`),
in the cepa repo, with one run already landed upstream and not yet closed,
`pending` writes status `state=working` and title `closing landed run <run>,
install` before the install, and ends with `state=clear` and an empty title. With
nothing to close, outside the cepa repo (no install), with `--json`, with stdout
piped or in a pty without `HC_TERMINAL_ID`, not one byte of status or title.

Each case builds a temporary git repo with a remote and a fake HOME (never the real
`~/.claude`), whose `bin/install.sh` writes `MARK:install` straight to the terminal,
so the test can tell whether the title reached the terminal before the install.

Run with `python3 tests/test_cepa_until_pending_herdr.py`.
"""
import base64
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until_pending_says_what_closed import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, git, make_repo, add_run)
from test_cepa_until_pending_install import as_cepa_repo  # noqa: E402
from test_cepa_until_land_herdr import (  # noqa: E402
    MARK, events, last, on_pty, working, before)

RED = {"parou": "build-vermelho", "motivo": "exit 1"}
TITLE = "closing landed run r1, install"


def cepa_repo_with_a_landed_run(tmp, cepa=True, runs=("r1",)):
    """A repo whose `a/r1` is in `origin/main` and not yet closed; as the cepa repo,
    its `bin/install.sh` marks the terminal when it runs."""
    root = make_repo(tmp)
    if cepa:
        as_cepa_repo(root)
        (root / "bin" / "install.sh").write_text(
            "#!/bin/sh\n" + (MARK % "install") + "\n")
        git(root, "add", "-A")
        git(root, "commit", "-qm", "install marks the terminal")
    for r in runs:
        add_run(root, r, keep_branch=True, aterrissagem=RED)
    git(root, "push", "-q", "origin", "main")
    return root


def env_for(tmp, **extra):
    env = dict(os.environ, HOME=str(Path(tmp) / "home"), HC_TERMINAL_ID="t7")
    env.update(extra)
    for k in [k for k, v in env.items() if v is None]:  # None drops the variable
        del env[k]
    return env


def cmd(root, *extra):
    return [sys.executable, str(CEPA_UNTIL), "pending", "--repo", str(root), *extra]


def pending_on_hc_terminal(tmp, root, *extra, **env):
    return on_pty(cmd(root, *extra), str(root), env_for(tmp, **env))


def silent(out):
    return "\x1b]7501;" not in out and "\x1b]2;" not in out


def test_cs6_a_closing_a_landed_run_is_working_then_drops_the_row():
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp)
        code, out = pending_on_hc_terminal(tmp, root)
        check("CS-6 (a): sai 0", code == 0, out)
        check("CS-6 (a): fechou a/r1", "closed: queue a · run r1: landed" in out, out)
        ev = events(out)
        check("CS-6 (a): o install rodou e marcou o terminal",
              ("work", "install") in ev, str(ev))
        check(f"CS-6 (a): status working com `{TITLE}` antes do install",
              before(ev, working(TITLE), ("work", "install")), str(ev))
        check(f"CS-6 (a): título `{TITLE}` antes do install",
              before(ev, ("title", TITLE), ("work", "install")), str(ev))
        check("CS-6 (a): o último status é state=clear",
              last(ev, "status") == "state=clear", str(ev))
        check("CS-6 (a): o último título é vazio", last(ev, "title") == "", str(ev))
        check("CS-6 (a): o clear vem depois do install",
              before(ev, ("work", "install"), ("status", "state=clear")), str(ev))
        check("CS-6 (a): nem done nem blocked",
              "state=done" not in out and "state=blocked" not in out, out)


def test_cs6_two_landed_runs_one_install_one_row():
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp, runs=("r1", "r2"))
        code, out = pending_on_hc_terminal(tmp, root)
        check("CS-6 dois runs: sai 0", code == 0, out)
        ev = events(out)
        statuses = [x for k, x in ev if k == "status"]
        check("CS-6 dois runs: um único working (um install por chamada)",
              len([s for s in statuses if s.startswith("state=working")]) == 1,
              str(ev))
        check("CS-6 dois runs: termina em state=clear e título vazio",
              last(ev, "status") == "state=clear" and last(ev, "title") == "",
              str(ev))


def test_cs6_b_nothing_to_close_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        as_cepa_repo(root)
        code, out = pending_on_hc_terminal(tmp, root)
        check("CS-6 (b) nada a fechar: sai 0", code == 0, out)
        check("CS-6 (b) nada a fechar: nem OSC 7501 nem OSC 2", silent(out), repr(out))
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        as_cepa_repo(root)
        add_run(root, "r9", keep_branch=True, merged=False, aterrissagem=RED)
        code, out = pending_on_hc_terminal(tmp, root)
        check("CS-6 (b) run esperando, não pousado: lista e não escreve nada",
              code == 0 and "waits to land" in out and silent(out), repr(out))


def test_cs6_outside_the_cepa_repo_no_install_writes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp, cepa=False)
        code, out = pending_on_hc_terminal(tmp, root)
        check("CS-6 fora do repo do cepa: fecha o run",
              code == 0 and "closed: queue a · run r1: landed" in out, out)
        check("CS-6 fora do repo do cepa: sem install, nada escrito",
              silent(out), repr(out))


def test_cs6_guard_json_piped_and_outside_herdr_write_nothing():
    """CS-7's guard for `pending`: `--json` on a Herdr terminal, stdout piped, and a
    pty without `HC_TERMINAL_ID`: each closes and installs, and writes not one byte
    of status or title."""
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp)
        code, out = pending_on_hc_terminal(tmp, root, "--json")
        check("--json no terminal do Herdr: instala e não escreve nada",
              code == 0 and "MARK:install" in out and silent(out), repr(out))
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp)
        p = subprocess.run(cmd(root), cwd=str(root), env=env_for(tmp),
                           capture_output=True, text=True, timeout=120)
        check("stdout em pipe: fecha e não escreve nada",
              p.returncode == 0 and "closed: queue a" in p.stdout
              and silent(p.stdout + p.stderr), repr(p.stdout))
    with tempfile.TemporaryDirectory() as tmp:
        root = cepa_repo_with_a_landed_run(tmp)
        code, out = pending_on_hc_terminal(tmp, root, HC_TERMINAL_ID=None)
        check("pty sem HC_TERMINAL_ID: instala e não escreve nada",
              code == 0 and "MARK:install" in out and silent(out), repr(out))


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
