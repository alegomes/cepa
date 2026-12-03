#!/usr/bin/env python3
"""`cepa run --to-the-end` (spec `run-ate-esgotar-a-fila`).

CS-1: `cepa run <queue> --to-the-end --dry-run` prints the plan of a run with no
deadline and exits 0; launching with none of the three window flags
(`--for`, `--until`, `--to-the-end`) stays refused. Before the flag existed the
first call exited 2: the argument did not exist.

Against the real CLI (`cepa run`, through the launcher), in a temporary git repo
with queue `a` (one ready item) and a fake `claude` that records any call (none
may happen).

Run with `python3 tests/test_cepa_run_to_the_end.py`.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
import test_cepa_until_all as allt  # noqa: E402

check = base.check
FAILURES = base.FAILURES


def _setup(tmp):
    root, _ = allt._repo(tmp, {"a": [base.item("a1")]})
    return root


def _calls(tmp):
    f = Path(tmp) / "chamadas.jsonl"
    return f.read_text().splitlines() if f.exists() else []


def test_to_the_end_dry_run_prints_plan_with_no_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--dry-run", "--no-verify"])
        check("--to-the-end --dry-run sai com 0", p.returncode == 0,
              f"rc={p.returncode} err={p.stderr[-400:]}")
        check("...diz 'no deadline'", "no deadline" in p.stdout, p.stdout[-600:])
        check("...traz o marcador do dry-run", "--dry-run: nothing was executed"
              in p.stdout, p.stdout[-600:])
        check("...não chama o claude", not calls, str(calls))
        check("...não cria branch until/*", not allt._branches(root),
              str(allt._branches(root)))
        ledgers = list(root.glob(".claude/queues/*/until/*.jsonl"))
        check("...não cria ledger", not ledgers, str(ledgers))


def test_none_of_the_three_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, _ = allt._run(tmp, root, ["a", "--dry-run", "--no-verify"])
        check("sem nenhuma das três flags sai com 2", p.returncode == 2,
              f"rc={p.returncode}")


def test_help_lists_the_flag():
    p = subprocess.run([str(allt.CEPA), "run", "--help"], capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    check("`cepa run --help` lista --to-the-end",
          "--to-the-end" in p.stdout + p.stderr, (p.stdout + p.stderr)[-400:])


def test_mutually_exclusive_with_for():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, _ = allt._run(tmp, root, ["a", "--to-the-end", "--for", "1h",
                                     "--dry-run", "--no-verify"])
        check("--to-the-end com --for sai com 2", p.returncode == 2,
              f"rc={p.returncode}")


def test_to_the_end_without_dry_run_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--no-verify"])
        check("--to-the-end sem --dry-run sai com 2", p.returncode == 2,
              f"rc={p.returncode}")
        check("...stderr cita --to-the-end", "--to-the-end" in p.stderr,
              p.stderr[-400:])
        check("...não chama o claude", not calls, str(calls))
        check("...não cria branch until/*", not allt._branches(root))


def test_all_dry_run_with_no_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["--all", "--to-the-end", "--dry-run"])
        check("--all --to-the-end --dry-run sai com 0", p.returncode == 0,
              f"rc={p.returncode} err={p.stderr[-400:]}")
        check("...diz 'no deadline'", "no deadline" in p.stdout, p.stdout[-600:])
        check("...não chama o claude", not calls, str(calls))


def test_for_window_unchanged():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, _ = allt._run(tmp, root, ["a", "--for", "1h", "--dry-run", "--no-verify"])
        check("--for 1h --dry-run segue saindo com 0", p.returncode == 0,
              f"rc={p.returncode} err={p.stderr[-400:]}")
        check("...e NÃO diz 'no deadline'", "no deadline" not in p.stdout,
              p.stdout[-600:])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
