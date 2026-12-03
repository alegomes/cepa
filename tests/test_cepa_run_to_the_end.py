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

import json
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


def test_all_to_the_end_without_dry_run_is_still_refused():
    """`--all --to-the-end` as a real run is CS-9, not CS-2: refused, naming both."""
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["--all", "--to-the-end", "--no-verify"])
        check("--all --to-the-end sem --dry-run sai com 2", p.returncode == 2,
              f"rc={p.returncode}")
        check("...stderr cita --to-the-end e CS-9",
              "--to-the-end" in p.stderr and "CS-9" in p.stderr, p.stderr[-400:])
        check("...não chama o claude", not calls, str(calls))
        check("...não cria branch until/*", not allt._branches(root))


def _events(root, queue="a"):
    ledger = next((root / ".claude" / "queues" / queue / "until").glob("*.jsonl"))
    return [json.loads(l) for l in ledger.read_text().splitlines() if l.strip()]


def test_to_the_end_runs_every_ready_item_and_ends_at_end_of_queue():
    """CS-2: two ready items, a fake `claude` that commits and closes each one
    `done`; the run ends `end-of-queue`, with `prazo` null and `sem_prazo` true."""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1"), base.item("a2")]})
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--no-verify",
                                         "--no-analysis"],
                             claude_body=allt.DONE_IN_ITS_QUEUE)
        out = p.stdout + p.stderr
        check("--to-the-end sai com 0", p.returncode == 0,
              f"rc={p.returncode} {out[-1200:]}")
        check("os dois itens ficam done",
              allt._statuses(paths["a"]) == {"a1": "done", "a2": "done"},
              str(allt._statuses(paths["a"])))
        check("o claude foi chamado duas vezes", len(calls) == 2, str(calls))
        ev = _events(root)
        start = next(e for e in ev if e["evento"] == "run_start")
        end = [e for e in ev if e["evento"] == "run_end"]
        check("run_start: prazo nulo", "prazo" in start and start["prazo"] is None,
              str(start))
        check("run_start: sem_prazo verdadeiro", start.get("sem_prazo") is True,
              str(start))
        check("um run_end, motivo end-of-queue",
              len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
        states = list((root / ".claude" / "queues" / "a" / "until").glob("*.estado.json"))
        st = json.loads(states[0].read_text()) if states else {}
        check("estado.json: prazo nulo e sem_prazo verdadeiro",
              len(states) == 1 and "prazo" in st and st["prazo"] is None
              and st.get("sem_prazo") is True, str(st))


def test_for_window_run_start_keeps_its_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
        p, _ = allt._run(tmp, root, ["a", "--for", "1h", "--no-verify",
                                     "--no-analysis"],
                         claude_body=allt.DONE_IN_ITS_QUEUE)
        check("--for 1h sai com 0", p.returncode == 0, (p.stdout + p.stderr)[-800:])
        start = next(e for e in _events(root) if e["evento"] == "run_start")
        check("run_start com --for: prazo não nulo", bool(start.get("prazo")),
              str(start))
        check("...e sem a chave sem_prazo", "sem_prazo" not in start, str(start))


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


def test_plan_lines_of_a_run_with_no_deadline():
    """The `stops` and `time` lines of the plan: a run with no deadline has no
    circuit breaker and no reserve/slack measured against a deadline; a run with
    `--for` keeps both lines as they were."""
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, _ = allt._run(tmp, root, ["a", "--to-the-end", "--dry-run", "--no-verify"])
        check("plano sem prazo: a linha time diz quando a run termina",
              "the run ends when the queue has no executable item" in p.stdout,
              p.stdout[-800:])
        check("...não anuncia o disjuntor", "circuit breaker" not in p.stdout
              and "stuck queue" not in p.stdout, p.stdout[-800:])
        check("...não fala de reserva nem de folga",
              "no item starts with less than" not in p.stdout
              and "past the deadline" not in p.stdout, p.stdout[-800:])
        check("...mantém as tentativas por item", "attempt(s) per item" in p.stdout,
              p.stdout[-800:])
        p, _ = allt._run(tmp, root, ["a", "--for", "1h", "--dry-run", "--no-verify"])
        check("plano com --for: segue anunciando o disjuntor",
              "circuit breaker" in p.stdout, p.stdout[-800:])
        check("...e a reserva", "no item starts with less than" in p.stdout,
              p.stdout[-800:])


def test_plan_on_a_terminal_has_no_window_bar():
    """With the screen on (`CEPA_RUN_COLOR=always`, what a terminal gives), the
    `window` line with the bar is drawn for `--for` and left out with no deadline
    (there is no window to draw, and the bar would read a deadline that is None)."""
    before = os.environ.get("CEPA_RUN_COLOR")
    os.environ["CEPA_RUN_COLOR"] = "always"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = _setup(tmp)
            p, _ = allt._run(tmp, root, ["a", "--to-the-end", "--dry-run", "--no-verify"])
            check("tela ligada, sem prazo: sai com 0", p.returncode == 0,
                  f"rc={p.returncode} err={p.stderr[-400:]}")
            check("...sem a linha window", "window :" not in p.stdout, p.stdout[-800:])
            check("...diz 'no deadline'", "no deadline" in p.stdout, p.stdout[-800:])
            p, _ = allt._run(tmp, root, ["a", "--for", "1h", "--dry-run", "--no-verify"])
            check("tela ligada, com --for: a linha window continua",
                  "window :" in p.stdout, p.stdout[-800:])
    finally:
        if before is None:
            os.environ.pop("CEPA_RUN_COLOR", None)
        else:
            os.environ["CEPA_RUN_COLOR"] = before


def test_help_usage_and_example_name_the_flag():
    p = subprocess.run([str(allt.CEPA), "run", "--help"], capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    out = p.stdout + p.stderr
    usage = [l for l in out.splitlines() if "--until HH:MM |" in l]
    check("a linha de uso de uma fila e a do --all citam --to-the-end",
          len(usage) >= 2 and all("| --to-the-end)" in l for l in usage), out[:600])
    check("a ajuda traz o exemplo com --to-the-end --dry-run",
          "cepa run wego --to-the-end --dry-run" in out, out[-900:])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
