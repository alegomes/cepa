#!/usr/bin/env python3
"""The end of a run without a terminal prints only the three-line panel and the
command `cepa run close` (CS-2 of docs/spec/fechamento-do-run-por-sessao.md).

A run with 2 items delivered and 1 stuck, with no terminal (a pipe, as under
nohup): the last lines of the output are the count of delivered items, the count
of stuck items and `cepa run close <queue>/<run>`, which opens the closing
session later. The old "Next" panel and the closing block (`What happened`,
`side branch:`, `Pending for you`, `Run now`) are gone: the session resolves what
they listed.
"""

import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, build_repo, ledger_of, run_until)
from test_cepa_until_run_branch import WORKS, VERIFY, plan_of  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def _run(tmp):
    """a1 and a3 deliver a commit; a2 commits too and ends `blocked`."""
    root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
    body = WORKS.replace(
        "marca(ident, status='done', evidence='ok')\n",
        "if ident == 'a2':\n"
        "    marca(ident, status='blocked', evidence='a API de fora caiu')\n"
        "else:\n"
        "    marca(ident, status='done', evidence='ok')\n")
    binv = fake_claude(tmp, body)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", VERIFY, "--no-analysis"])
    start = [e for e in ledger_of(root) if e.get("evento") == "run_start"]
    run_id = (start[0].get("run") if start else None) or sorted(
        (root / ".claude" / "programs" / "fila" / "until").glob("*.jsonl"))[-1].stem
    return p, ANSI.sub("", p.stdout + p.stderr), run_id


def test_run_without_a_terminal_ends_in_three_lines_and_the_close_command():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, run_id = _run(tmp)
        check("CS-2: o run sai 0", p.returncode == 0, out[-1500:])
        lines = [l.strip() for l in out.splitlines() if l.strip()]
        last = lines[-3:]
        check("CS-2: penúltimas linhas: 2 entregues",
              len(last) == 3 and re.search(r"\b2\b", last[0])
              and "delivered" in last[0].lower(), "\n".join(lines[-8:]))
        check("CS-2: ...1 travado",
              len(last) == 3 and re.search(r"\b1\b", last[1])
              and "stuck" in last[1].lower(), "\n".join(lines[-8:]))
        check("CS-2: a última linha é o comando cepa run close <fila>/<run>",
              bool(last) and last[-1].endswith(f"cepa run close fila/{run_id}"),
              f"{run_id}\n" + "\n".join(lines[-8:]))
        for gone in ("Next", "side branch", "Pending for you"):
            check(f"CS-2: a saída não contém {gone!r}", gone not in out,
                  out[max(out.find(gone) - 300, 0):out.find(gone) + 300])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
