#!/usr/bin/env python3
"""The guard of docs/spec/land-reporta-ao-herdr.md, CS-7: where nothing ran, or
nobody is looking at a Herdr terminal, not one byte of OSC 7501 (status) or OSC 2
(title) is written.

This test passes before CS-1 to CS-6 and must keep passing after them: it goes
red if the reporting is wired before the `--yes` check, before the refusals or
around the tty rule. The land cases live here; the close-dead and pending ones
live next to their features and are called from here, so that running this one
file runs the whole CS-7 guard:
  - `close-dead` without `--yes`, piped, and in a pty without `HC_TERMINAL_ID`:
    test_cepa_until_close_dead_herdr.test_cs5_silent_without_yes_piped_or_outside_herdr
  - `pending --json`, piped, and in a pty without `HC_TERMINAL_ID`:
    test_cepa_until_pending_herdr.test_cs6_guard_json_piped_and_outside_herdr_write_nothing

Each land case runs a real `cepa-until` night against a fake repo and also checks
the exit code and a phrase of the output, so a silent crash does not pass.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import CEPA_UNTIL, FAILURES, check, item, build_repo  # noqa: E402
from test_cepa_until_pending_says_what_closed import (  # noqa: E402
    FAILURES as PENDING_FAILURES)
from test_cepa_until_land import night, with_origin, land  # noqa: E402
from test_cepa_until_land_herdr import on_pty, land_on_hc_terminal  # noqa: E402
from test_cepa_until_run_branch import git  # noqa: E402
from test_cepa_until_close_dead_herdr import (  # noqa: E402
    test_cs5_silent_without_yes_piped_or_outside_herdr as close_dead_guard)
from test_cepa_until_pending_herdr import (  # noqa: E402
    test_cs6_guard_json_piped_and_outside_herdr_write_nothing as pending_guard)


def clean(out):
    return "\x1b]7501;" not in out and "\x1b]2;" not in out


def land_plan_on_hc_terminal(root, run_id):
    """`land` without `--yes`, in a pty with `HC_TERMINAL_ID` set."""
    env = dict(os.environ)
    env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
    env["HC_TERMINAL_ID"] = "t7"
    return on_pty([sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
                   "--repo", str(root)], str(root), env)


def set_estado(root, estado):
    d = root / ".claude" / "programs" / "fila" / "until"
    path = sorted(d.glob("*.estado.json"))[-1]
    st = json.loads(path.read_text())
    st["estado"] = estado
    path.write_text(json.dumps(st))


def test_land_without_yes_is_silent_on_a_herdr_terminal():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, branch, _ = night(root)
        head = git(root, "rev-parse", "HEAD")
        code, out = land_plan_on_hc_terminal(root, run_id)
        check("land sem --yes: sai 0 e mostra o plano",
              code == 0 and "--yes" in out and branch in out, repr(out))
        check("land sem --yes: não escreve status nem título", clean(out), repr(out))
        check("land sem --yes: não mexe na main",
              git(root, "rev-parse", "HEAD") == head)


def test_land_yes_refused_before_the_merge_is_silent():
    # Run not waiting for the owner.
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        set_estado(root, "rodando")
        head = git(root, "rev-parse", "HEAD")
        code, out = land_on_hc_terminal(root, run_id)
        check("run que não espera o dono: recusa com 3 e diz o estado",
              code == 3 and "rodando" in out, f"{code} {out!r}")
        check("run que não espera o dono: silêncio", clean(out), repr(out))
        check("run que não espera o dono: main intacta",
              git(root, "rev-parse", "HEAD") == head)
    # Uncommitted change in the clone.
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        (root / "rascunho.txt").write_text("x")
        head = git(root, "rev-parse", "HEAD")
        code, out = land_on_hc_terminal(root, run_id)
        check("clone sujo: recusa com 3 e diz `uncommitted changes`",
              code == 3 and "uncommitted changes" in out, f"{code} {out!r}")
        check("clone sujo: silêncio", clean(out), repr(out))
        check("clone sujo: main intacta", git(root, "rev-parse", "HEAD") == head)
    # Run already landed (landed for real, off the terminal).
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        p = land(root, run_id, "--yes")
        check("já aterrissada: o primeiro pouso (fora do terminal) deu certo",
              p.returncode == 0, p.stdout + p.stderr)
        head = git(root, "rev-parse", "HEAD")
        code, out = land_on_hc_terminal(root, run_id)
        check("já aterrissada: sai 0 e diz `already landed`",
              code == 0 and "already landed" in out, f"{code} {out!r}")
        check("já aterrissada: silêncio", clean(out), repr(out))
        check("já aterrissada: main intacta", git(root, "rev-parse", "HEAD") == head)


def test_land_yes_piped_or_outside_herdr_lands_without_a_byte():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        env = dict(os.environ, HC_TERMINAL_ID="t7")
        env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
        p = subprocess.run(
            [sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
             "--repo", str(root), "--yes"],
            cwd=str(root), env=env, capture_output=True, text=True, timeout=120)
        check("stdout em pipe: aterrissa (sai 0)", p.returncode == 0,
              p.stdout + p.stderr)
        check("stdout em pipe: o pouso rodou (3 passos)", "[3/3]" in p.stdout,
              p.stdout)
        check("stdout em pipe: nenhum escape no stdout", "\x1b]" not in p.stdout,
              repr(p.stdout))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        code, out = land_on_hc_terminal(root, run_id, HC_TERMINAL_ID=None)
        check("pty sem HC_TERMINAL_ID: aterrissa (sai 0, 3 passos)",
              code == 0 and "[3/3]" in out, f"{code} {out!r}")
        check("pty sem HC_TERMINAL_ID: silêncio", clean(out), repr(out))


def test_close_dead_guard():
    close_dead_guard()


def test_pending_guard():
    pending_guard()


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")
             and v.__module__ == __name__]
    for t in tests:
        t()
    # The pending guard records in its own module's list, not in test_cepa_until's.
    failures = FAILURES + PENDING_FAILURES
    if failures:
        print(f"\n{len(failures)} falha(s)")
        sys.exit(1)
    print(f"\nok: {len(tests)} testes")


if __name__ == "__main__":
    main()
