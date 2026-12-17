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
import time
import datetime as dt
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


# CS-10: flags that need a deadline, or that re-arm a breaker, are refused with
# --to-the-end; --item-ceiling is refused without it.
REFUSED_WITH_TO_THE_END = [
    ("--slack", ["--slack", "30m"]),
    ("--slack", ["--folga", "30m"]),
    ("--min-reserve", ["--min-reserve", "10m"]),
    ("--min-reserve", ["--reserva-minima", "10m"]),
    ("--max-failures", ["--max-failures", "3"]),
    ("--max-failures", ["--max-falhas", "3"]),
    ("--max-blocked", ["--max-blocked", "3"]),
    ("--max-blocked", ["--max-travados", "3"]),
]


def _assert_refused_clean(label, p, calls, root, flag, other):
    err = p.stderr
    check(f"{label}: sai com 2", p.returncode == 2, f"rc={p.returncode} {err[-400:]}")
    check(f"{label}: a mensagem cita {flag}", flag in err, err[-400:])
    check(f"{label}: a mensagem cita {other}", other in err, err[-400:])
    check(f"{label}: e a mensagem especifica, nao a do argparse",
          "unrecognized arguments" not in err and "does not go with" in err,
          err[-400:])
    check(f"{label}: nao chama o claude", not calls, str(calls))
    check(f"{label}: nao cria branch until/*", not allt._branches(root),
          str(allt._branches(root)))
    ledgers = list(root.glob(".claude/queues/*/until/*.jsonl"))
    check(f"{label}: nao cria ledger", not ledgers, str(ledgers))


def test_to_the_end_refuses_deadline_and_breaker_flags():
    for flag, args in REFUSED_WITH_TO_THE_END:
        with tempfile.TemporaryDirectory() as tmp:
            root = _setup(tmp)
            p, calls = allt._run(tmp, root, ["a", "--to-the-end", *args, "--no-verify"])
            _assert_refused_clean(f"--to-the-end {args[0]}", p, calls, root,
                                  flag, "--to-the-end")


def test_to_the_end_refuses_a_flag_with_its_default_value():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--max-failures",
                                         "3", "--dry-run", "--no-verify"])
        _assert_refused_clean("--max-failures 3 (o default)", p, calls, root,
                              "--max-failures", "--to-the-end")


def test_to_the_end_refusal_holds_with_dry_run_and_all():
    for extra in (["a", "--dry-run"], ["--all", "--dry-run"], ["--all"]):
        with tempfile.TemporaryDirectory() as tmp:
            root = _setup(tmp)
            p, calls = allt._run(tmp, root, [*extra, "--to-the-end", "--slack",
                                             "30m", "--no-verify"])
            _assert_refused_clean(f"{' '.join(extra)} --to-the-end --slack", p,
                                  calls, root, "--slack", "--to-the-end")


def test_to_the_end_with_for_names_both_flags():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--for", "1h",
                                         "--no-verify"])
        check("--to-the-end --for: sai com 2", p.returncode == 2, f"rc={p.returncode}")
        check("...a mensagem cita --for e --to-the-end",
              "--for" in p.stderr and "--to-the-end" in p.stderr, p.stderr[-400:])
        check("...nao chama o claude e nao cria branch",
              not calls and not allt._branches(root), str(calls))


def test_item_ceiling_is_refused_with_a_deadline():
    for window in (["--for", "1h"], ["--until", "23:59"]):
        for dry in ([], ["--dry-run"]):
            with tempfile.TemporaryDirectory() as tmp:
                root = _setup(tmp)
                p, calls = allt._run(tmp, root, ["a", *window, "--item-ceiling",
                                                 "1h", *dry, "--no-verify"])
                _assert_refused_clean(f"{window[0]} --item-ceiling {dry}", p, calls,
                                      root, "--item-ceiling", window[0])
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["--all", "--for", "1h", "--item-ceiling",
                                         "1h", "--no-verify"])
        _assert_refused_clean("--all --for --item-ceiling", p, calls, root,
                              "--item-ceiling", "--for")


def test_the_permitted_combinations_still_work():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, calls = allt._run(tmp, root, ["a", "--for", "1h", "--slack", "30m",
                                         "--min-reserve", "10m", "--max-failures",
                                         "3", "--max-blocked", "3", "--dry-run",
                                         "--no-verify"])
        check("--for com slack/min-reserve/max-failures/max-blocked sai com 0",
              p.returncode == 0, f"rc={p.returncode} {p.stderr[-400:]}")
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--item-ceiling",
                                         "1h", "--dry-run", "--no-verify"])
        check("--to-the-end --item-ceiling 1h sai com 0", p.returncode == 0,
              f"rc={p.returncode} {p.stderr[-400:]}")
        check("...nenhuma das duas chama o claude", not calls, str(calls))


def _all_events(root):
    return allt._run_events(root)


def test_all_to_the_end_runs_every_queue_with_no_deadline():
    """CS-9: queues `a` and `b`, one ready item each, a fake `claude` that closes
    `done`: `--all --to-the-end` ends 0 with both items `done` and both commits on
    the same `until/<run>` branch; the record has no deadline."""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1")],
                                       "b": [base.item("b1")]})
        p, calls = allt._run(tmp, root, ["--all", "--to-the-end", "--no-verify",
                                         "--no-analysis"],
                             claude_body=allt.DONE_IN_ITS_QUEUE)
        out = p.stdout + p.stderr
        check("--all --to-the-end sai com 0", p.returncode == 0,
              f"rc={p.returncode} {out[-1200:]}")
        check("a1 done", allt._statuses(paths["a"]) == {"a1": "done"},
              str(allt._statuses(paths["a"])))
        check("b1 done", allt._statuses(paths["b"]) == {"b1": "done"},
              str(allt._statuses(paths["b"])))
        check("dois subprocessos do claude", len(calls) == 2, str(calls))
        branches = allt._branches(root)
        check("uma so branch until/<run>", len(branches) == 1, str(branches))
        if len(branches) == 1:
            subj = subprocess.run(["git", "log", "--format=%s", f"HEAD..{branches[0]}"],
                                  cwd=root, capture_output=True, text=True
                                  ).stdout.split()
            check("...com os dois commits", "a:a1" in subj and "b:b1" in subj,
                  str(subj))
        ev = _all_events(root)
        start = next((e for e in ev if e["evento"] == "run_start"), {})
        end = [e for e in ev if e["evento"] == "run_end"]
        check("run_start: prazo nulo e sem_prazo verdadeiro",
              "prazo" in start and start["prazo"] is None
              and start.get("sem_prazo") is True, str(start))
        check("um run_end, motivo end-of-queue",
              len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
        check("o painel final diz 'no deadline'", "no deadline" in p.stdout,
              p.stdout[-1500:])


def test_all_to_the_end_does_not_drop_a_queue_for_max_blocked():
    """CS-9 + CS-3: queue `a` blocks every item (more consecutive blocked
    items than the default `--max-blocked`): with no deadline the queue is not left
    for `--max-blocked`, all are tried, and `b1` still closes `done`. (`--for 1h`
    drops `a` after the third, see test_cepa_until_all.) The flag itself is refused
    with `--to-the-end` (CS-10)."""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(
            tmp, {"a": [base.item(f"a{n}") for n in range(1, 6)],
                  "b": [base.item("b1")]})
        p, calls = allt._run(tmp, root, ["--all", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=allt.BLOCKED_IN_A)
        out = p.stdout + p.stderr
        check("sai com 0", p.returncode == 0, f"rc={p.returncode} {out[-1200:]}")
        check("a1..a5 blocked (nenhum ficou pending)",
              set(allt._statuses(paths["a"]).values()) == {"blocked"},
              str(allt._statuses(paths["a"])))
        check("b1 done", allt._statuses(paths["b"]) == {"b1": "done"},
              str(allt._statuses(paths["b"])))
        end = [e for e in _all_events(root) if e["evento"] == "run_end"]
        check("run_end end-of-queue",
              len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))


def test_all_for_window_still_runs_with_a_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1")],
                                       "b": [base.item("b1")]})
        p, _ = allt._run(tmp, root, ["--all", "--for", "1h", "--no-verify",
                                     "--no-analysis"],
                         claude_body=allt.DONE_IN_ITS_QUEUE)
        check("--all --for 1h sai com 0", p.returncode == 0,
              (p.stdout + p.stderr)[-800:])
        start = next((e for e in _all_events(root) if e["evento"] == "run_start"), {})
        check("...prazo nao nulo e sem a chave sem_prazo",
              bool(start.get("prazo")) and "sem_prazo" not in start, str(start))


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


SLOW_DONE = "time.sleep(3)\n" + allt.DONE_IN_ITS_QUEUE


def _real_run(args, color, claude_body=SLOW_DONE):
    """A real run of queue `a` (one item) with the screen forced on (`always`) or
    off (`never`); returns (process, root, ledger events)."""
    before = os.environ.get("CEPA_RUN_COLOR")
    os.environ["CEPA_RUN_COLOR"] = color
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = allt._repo(tmp, {"a": [base.item("a1")]})
            p, _ = allt._run(tmp, root, ["a"] + args + ["--no-verify", "--no-analysis"],
                             claude_body=claude_body)
            return p, _events(root)
    finally:
        if before is None:
            os.environ.pop("CEPA_RUN_COLOR", None)
        else:
            os.environ["CEPA_RUN_COLOR"] = before


def _item_line(out):
    # Screen on: "[HH:MM] a1   item 1   <window part>"; off: "[HH:MM] a1 \u2014 <title> (...)".
    return next((l for l in out.splitlines()
                 if "   item 1   " in l or (l.startswith("[") and "] a1 \u2014" in l)), "")


def test_no_deadline_item_runs_past_one_second_and_is_not_killed():
    """The per-item limit of a run with no deadline is no limit: a `claude` that
    takes ~3s must end `done`, with no timeout/kill in `item_end`. (An item limit
    of 1s would kill it.)"""
    p, ev = _real_run(["--to-the-end"], "never")
    end = next((e for e in ev if e["evento"] == "item_end"), {})
    check("sem prazo, claude de 3s: sai com 0", p.returncode == 0,
          (p.stdout + p.stderr)[-800:])
    check("...o item_end é done", end.get("status") == "done", str(end))
    check("...sem timeout no item_end", end.get("timeout") is False, str(end))
    check("...motivo_fim ok, não kill/timeout", end.get("motivo_fim") == "ok", str(end))
    check("...e a execução durou o que o claude levou",
          (end.get("segundos") or 0) >= 3, str(end))


def test_item_start_restante_seg_null_without_deadline_number_with_for():
    _, ev = _real_run(["--to-the-end"], "never", claude_body=allt.DONE_IN_ITS_QUEUE)
    start = next((e for e in ev if e["evento"] == "item_start"), {})
    check("sem prazo: item_start tem restante_seg nulo",
          "restante_seg" in start and start["restante_seg"] is None, str(start))
    _, ev = _real_run(["--for", "1h"], "never", claude_body=allt.DONE_IN_ITS_QUEUE)
    start = next((e for e in ev if e["evento"] == "item_start"), {})
    rest = start.get("restante_seg")
    check("com --for 1h: restante_seg é um número perto de 3600",
          isinstance(rest, int) and 3000 < rest <= 3600, str(start))


def test_item_line_and_end_panel_with_the_screen_on_and_off():
    """No deadline: the item line and the end panel say "elapsed" and draw no window
    bar and no "left"; with `--for 1h` they keep the bar / "left" and the
    `window` row, and never say "elapsed"."""
    nd = {}
    for color in ("always", "never"):
        p, _ = _real_run(["--to-the-end"], color, claude_body=allt.DONE_IN_ITS_QUEUE)
        nd[color] = p.stdout
        check(f"sem prazo, tela {color}: sai com 0", p.returncode == 0,
              (p.stdout + p.stderr)[-600:])
    for color, out in nd.items():
        line = _item_line(out)
        tag = f"sem prazo, tela {color}"
        check(f"{tag}: a linha do item diz 'elapsed'", "elapsed" in line, repr(line))
        check(f"...sem 'left' nem barra na linha do item",
              " left" not in line and "\u25b1" not in line and "\u25b0" not in line,
              repr(line))
        panel = [l for l in out.splitlines() if "elapsed" in l and "no deadline" in l]
        check(f"{tag}: o painel final diz 'elapsed ... no deadline'", len(panel) == 1,
              out[-1800:])
        check("...e não tem a linha 'window'",
              not any("window " in l and "\u2192" in l for l in out.splitlines()),
              out[-1800:])
    check("tela desligada: texto exato '(0min elapsed)' na linha do item",
          "min elapsed)" in _item_line(nd["never"]), repr(_item_line(nd["never"])))
    check("tela ligada: a linha do item traz 'min elapsed'",
          "min elapsed" in _item_line(nd["always"]), repr(_item_line(nd["always"])))

    for color in ("always", "never"):
        p, _ = _real_run(["--for", "1h"], color, claude_body=allt.DONE_IN_ITS_QUEUE)
        out = p.stdout
        line = _item_line(out)
        tag = f"--for 1h, tela {color}"
        check(f"{tag}: a linha do item diz 'left' e não 'elapsed'",
              "min left" in line and "elapsed" not in line, repr(line))
        check("...o painel final tem a linha 'window' e nenhum 'elapsed'",
              any("window " in l and "\u2192" in l for l in out.splitlines())
              and "elapsed" not in out, out[-1800:])
        if color == "always":
            check("...com a barra na linha do item", "\u25b1" in line or "\u25b0" in line,
                  repr(line))


def test_no_deadline_run_with_the_build_on_does_not_cut_a_slow_green_build():
    """The build is on (no `--no-verify`) and takes >= 3s: with no deadline there
    is no per-item limit on the build either, so the item stays `done` (its commit
    stays on the run branch), the ledger's `verify` event is green with no timeout
    reason and `segundos` >= 3, and the run ends `end-of-queue`. (A build limit of
    1s would kill it and send the item back.)"""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--verify",
                                         "sleep 3; test ! -f quebra.txt",
                                         "--no-analysis"],
                             claude_body=allt.DONE_IN_ITS_QUEUE)
        out = p.stdout + p.stderr
        check("com build lento e sem prazo: sai com 0", p.returncode == 0,
              f"rc={p.returncode} {out[-1200:]}")
        check("...o item continua done",
              allt._statuses(paths["a"]) == {"a1": "done"},
              str(allt._statuses(paths["a"])))
        check("...o claude foi chamado uma vez so", len(calls) == 1, str(calls))
        ev = _events(root)
        built = [e for e in ev if e["evento"] == "verify"]
        check("...um evento verify no ledger", len(built) >= 1, str(ev))
        v = built[0] if built else {}
        check("...verify verde", v.get("verde") is True, str(v))
        check("...verify levou >= 3s", (v.get("segundos") or 0) >= 3, str(v))
        check("...sem motivo de timeout no verify",
              not v.get("timeout") and "timeout" not in str(v.get("motivo", "")).lower()
              and "timeout" not in str(v.get("motivo_fim", "")).lower(), str(v))
        end = [e for e in ev if e["evento"] == "run_end"]
        check("...run_end com motivo end-of-queue",
              len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
        branches = allt._branches(root)
        subj = []
        for b in branches:
            subj += subprocess.run(["git", "log", "--format=%s", b], cwd=root,
                                   capture_output=True, text=True).stdout.splitlines()
        check("...o commit do item fica na branch da run", "a:a1" in subj, str(subj))


# CS-3: the breakers (3 failures in a row, 3 `blocked` in a row) are off in a run
# with no deadline and stay on with `--for`.
FAIL_THREE_THEN_DONE = allt.ATTEMPT_COUNTER + (
    "if ident in ('a1', 'a2', 'a3'):\n"
    "    sys.exit(0)\n"
    "subprocess.run(cp + ['start', queue, ident] + repo, check=True,"
    " capture_output=True)\n"
    "commit('1')\n"
    "subprocess.run(cp + ['finish', queue, ident, '--status', 'done',"
    " '--evidence', 'ok'] + repo, check=True)\n")

BLOCKED_THREE_THEN_DONE = allt._blocked_when("ident in ('a1', 'a2', 'a3')")


def _four(args, body):
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item(f"a{n}") for n in range(1, 5)]})
        p, calls = allt._run(tmp, root, ["a"] + args + ["--no-verify", "--no-analysis"],
                             claude_body=body)
        ledger = next((root / ".claude" / "queues" / "a" / "until").glob("*.jsonl"))
        return p, calls, allt._statuses(paths["a"]), _events(root), ledger.read_text()


def test_no_deadline_failures_in_a_row_do_not_end_the_run():
    """CS-3: three items burn every attempt, the fourth closes `done`: with no
    deadline the run goes on (no `disjuntor`); with `--for 1h` it still ends in
    `disjuntor` before the fourth item."""
    p, calls, st, ev, raw = _four(["--to-the-end"], FAIL_THREE_THEN_DONE)
    check("sem prazo: sai com 0", p.returncode == 0,
          f"rc={p.returncode} {(p.stdout + p.stderr)[-1200:]}")
    check("...a1..a3 blocked, a4 done",
          st == {"a1": "blocked", "a2": "blocked", "a3": "blocked", "a4": "done"},
          str(st))
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...run_end end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
    check("...nem disjuntor nem fila-travada no registro",
          "disjuntor" not in raw and "fila-travada" not in raw, raw[-1500:])
    check("...o claude foi chamado para o a4", len(calls) == 7, str(len(calls)))
    check("...a tela nao mostra a fracao N/max_failures",
          "NO PROGRESS" in p.stdout and "/3" not in
          "".join(l for l in p.stdout.splitlines() if "NO PROGRESS" in l),
          p.stdout[-1500:])

    p, calls, st, ev, raw = _four(["--for", "1h"], FAIL_THREE_THEN_DONE)
    end = [e for e in ev if e["evento"] == "run_end"]
    check("controle --for 1h: termina em disjuntor",
          len(end) == 1 and end[0].get("motivo") == "disjuntor", str(end))
    check("...e o a4 nao rodou", st.get("a4") == "pending", str(st))
    check("...a tela com --for mostra a fracao 1/3",
          any("NO PROGRESS" in l and "/3" in l for l in p.stdout.splitlines()),
          p.stdout[-1500:])


def test_no_deadline_blocked_in_a_row_does_not_end_the_run_as_stuck_queue():
    """CS-3: three items close `blocked` through progress, the fourth `done`:
    no deadline ends `end-of-queue`; `--for 1h` ends `fila-travada`."""
    p, calls, st, ev, raw = _four(["--to-the-end"], BLOCKED_THREE_THEN_DONE)
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo: sai com 0", p.returncode == 0,
          f"rc={p.returncode} {(p.stdout + p.stderr)[-1200:]}")
    check("...a1..a3 blocked, a4 done",
          st == {"a1": "blocked", "a2": "blocked", "a3": "blocked", "a4": "done"},
          str(st))
    check("...run_end end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
    check("...sem fila-travada nem disjuntor no registro",
          "fila-travada" not in raw and "disjuntor" not in raw, raw[-1500:])

    p, calls, st, ev, raw = _four(["--for", "1h"], BLOCKED_THREE_THEN_DONE)
    end = [e for e in ev if e["evento"] == "run_end"]
    check("controle --for 1h: termina em fila-travada",
          len(end) == 1 and end[0].get("motivo") == "fila-travada", str(end))
    check("...e o a4 nao rodou", st.get("a4") == "pending", str(st))


# CS-3, red-build return path: the items close `done`, the supervisor's build
# (`test ! -f quebra.txt`) goes red for a1..a4 and green for a5. Each red item
# comes back once (`pending`, counts as a failure) and, on the second red, is
# marked `blocked` (counts as a failure and as a `blocked` in a row).
BREAKS_BUILD_UNTIL_A5 = allt.DONE_IN_ITS_QUEUE.replace(
    "open(queue + '-' + ident + '.txt', 'w').write('feito')\n",
    "open(queue + '-' + ident + '.txt', 'w').write('feito')\n"
    "if ident != 'a5':\n"
    "    open('quebra.txt', 'w').write('x')\n", 1)


def _red_five(args):
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item(f"a{n}") for n in range(1, 6)]})
        p, calls = allt._run(tmp, root, ["a"] + args + ["--verify",
                             "test ! -f quebra.txt", "--no-analysis"],
                             claude_body=BREAKS_BUILD_UNTIL_A5)
        return p, allt._statuses(paths["a"]), _events(root), _raw(root)


def _raw(root):
    ledger = next((root / ".claude" / "queues" / "a" / "until").glob("*.jsonl"))
    return ledger.read_text()


def test_no_deadline_red_returns_do_not_end_the_run_with_the_build_on():
    """CS-3: a1..a4 close `done` and the build goes red (two red returns each,
    the second marks them `blocked`): 8 failures and 4 `blocked` in a row with no
    deadline end neither `disjuntor` nor `fila-travada`; a5 runs and is `done`.
    With `--for 1h` the red-return path still ends `disjuntor` (default flags)
    and `fila-travada` (`--max-failures 99`), before a5."""
    p, st, ev, raw = _red_five(["--to-the-end"])
    check("red sem prazo: sai com 0", p.returncode == 0,
          f"rc={p.returncode} {(p.stdout + p.stderr)[-1200:]}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...run_end end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))
    check("...nem disjuntor nem fila-travada no registro",
          "disjuntor" not in raw and "fila-travada" not in raw, raw[-1500:])
    check("...a1..a4 blocked pela volta vermelha, a5 done",
          st == {"a1": "blocked", "a2": "blocked", "a3": "blocked",
                 "a4": "blocked", "a5": "done"}, str(st))
    voltas = [(e["id"], e["volta"], e["status"]) for e in ev
              if e["evento"] == "volta_vermelha"]
    check("...duas voltas vermelhas por item, a segunda blocked",
          voltas == [(f"a{n}", v, s) for n in range(1, 5)
                     for v, s in ((1, "pending"), (2, "blocked"))], str(voltas))

    p, st, ev, raw = _red_five(["--for", "1h"])
    end = [e for e in ev if e["evento"] == "run_end"]
    check("controle --for 1h: a volta vermelha termina em disjuntor",
          len(end) == 1 and end[0].get("motivo") == "disjuntor", str(end))
    check("...e o a5 nao rodou", st.get("a5") == "pending", str(st))

    p, st, ev, raw = _red_five(["--for", "1h", "--max-failures", "99"])
    end = [e for e in ev if e["evento"] == "run_end"]
    check("controle --for 1h --max-failures 99: termina em fila-travada",
          len(end) == 1 and end[0].get("motivo") == "fila-travada", str(end))
    check("...com a1..a3 blocked e a5 sem rodar",
          st.get("a3") == "blocked" and st.get("a5") == "pending", str(st))


def _clock_in(minutes):
    """The reset text as `claude` prints it ("3:20am"), `minutes` from now."""
    import datetime as dt
    t = dt.datetime.now() + dt.timedelta(minutes=minutes)
    return f"{t.hour % 12 or 12}:{t.minute:02d}{'am' if t.hour < 12 else 'pm'}"


# The 5h cut as the structured event `claude` emits: `usage_limit()` reads a
# rejected `rate_limit_event` before any text, and `resetsAt` is an epoch, so the
# reset can be a few seconds ahead. The clock-minute text ("resets 3:20am") can
# not: its reset is truncated to the minute, so every wait lasts up to 60 s. Only
# ONE end-to-end test keeps the text form and its real wait
# (`test_no_deadline_run_waits_for_the_5h_reset_and_resumes_the_same_item`: text
# parsing, then waiting); the tests that count and stop use this one.
_STRUCTURED_CUT_SEC = 8   # margin so a loaded machine still reads the cut before the reset
_STRUCTURED_CUT = (
    "import json, time\n"
    "def _cut():\n"
    f"    r = int(time.time()) + {_STRUCTURED_CUT_SEC}\n"
    "    print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {\n"
    "        'status': 'rejected', 'resetsAt': r, 'rateLimitType': 'five_hour',\n"
    "        'isUsingOverage': False}}), flush=True)\n"
    "    sys.exit(1)\n"
    "import pathlib\n"
    "n = len(pathlib.Path(os.environ['FAKE_CHAMADAS']).read_text().splitlines())\n")


def _cut_once_then_done(reset=None):
    """A fake `claude` that cuts on its first call and closes the item `done` on
    the second. `reset` is the clock text ("3:20am") printed as the cut; None
    prints the structured `rejected` event, with the reset a few seconds ahead."""
    if reset is None:
        return _STRUCTURED_CUT + "if n == 1:\n    _cut()\n" + allt.DONE_IN_ITS_QUEUE
    return ("import pathlib\n"
            "n = len(pathlib.Path(os.environ['FAKE_CHAMADAS']).read_text()"
            ".splitlines())\n"
            "if n == 1:\n"
            f"    print({('limit reached \u00b7 resets ' + reset)!r})\n"
            "    sys.exit(1)\n"
            + allt.DONE_IN_ITS_QUEUE)


def _cut_run(args, text=False):
    """Runs one 5h cut and the retry (margin 0). `text` announces the reset as the
    clock minute (a real wait of up to 60 s); the default is the structured
    event, a few seconds ahead."""
    before = os.environ.get("CEPA_UNTIL_MARGEM_RESET")
    os.environ["CEPA_UNTIL_MARGEM_RESET"] = "0"
    try:
        if text and dt.datetime.now().second >= 30:
            # Late in a minute the truncated reset is already past when read.
            time.sleep(61 - dt.datetime.now().second)
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
            p, calls = allt._run(tmp, root, ["a"] + args + ["--no-verify",
                                                           "--no-analysis"],
                                 claude_body=_cut_once_then_done(
                                     _clock_in(1) if text else None))
            return p, calls, allt._statuses(paths["a"]), _events(root)
    finally:
        if before is None:
            os.environ.pop("CEPA_UNTIL_MARGEM_RESET", None)
        else:
            os.environ["CEPA_UNTIL_MARGEM_RESET"] = before


def test_no_deadline_run_waits_for_the_5h_reset_and_resumes_the_same_item():
    """CS-4: the 5h cut waits for the reset (margin 0) and resumes the same item,
    which closes `done` on the second attempt; the cut is not counted against it.
    The ONE end-to-end test on the text form: the reset is announced as a clock
    minute ("resets 3:20am"), parsed from the output, and really waited for."""
    p, calls, st, ev = _cut_run(["--to-the-end"], text=True)
    out = p.stdout + p.stderr
    check("sem prazo, corte de 5h: sai com 0", p.returncode == 0,
          f"rc={p.returncode} {out[-800:]}")
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("o registro tem um limite_de_uso com espera verdadeira",
          len(cut) == 1 and cut[0].get("espera") is True, str(cut))
    check("...o claude foi chamado duas vezes, o mesmo item", len(calls) == 2,
          str(calls))
    check("...e o item termina done", st == {"a1": "done"}, str(st))
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...a run termina em end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))


def _cut_always_run(args, body, items=("a1",)):
    """Runs with a fake `claude` whose `_cut()` prints the structured 5h cut with
    the reset a few seconds after EACH call (margin 0): the counting tests wait
    seconds, not clock minutes."""
    before = os.environ.get("CEPA_UNTIL_MARGEM_RESET")
    os.environ["CEPA_UNTIL_MARGEM_RESET"] = "0"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item(i) for i in items]})
            p, calls = allt._run(tmp, root, ["a"] + args + ["--no-verify",
                                                           "--no-analysis"],
                                 claude_body=_STRUCTURED_CUT + body)
            return p, calls, allt._statuses(paths["a"]), _events(root)
    finally:
        if before is None:
            os.environ.pop("CEPA_UNTIL_MARGEM_RESET", None)
        else:
            os.environ["CEPA_UNTIL_MARGEM_RESET"] = before


_ALWAYS_CUT = "_cut()\n"


def test_no_deadline_three_5h_cuts_in_a_row_end_the_run_with_limite_de_uso():
    """CS-6: the reset never lifts the cap; the third cut with no item advancing
    between them ends the run (the first two waited)."""
    p, calls, st, ev = _cut_always_run(["--to-the-end"], _ALWAYS_CUT)
    out = p.stdout + p.stderr
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("sem prazo, tres cortes de 5h seguidos: tres limite_de_uso",
          len(cut) == 3, f"{len(cut)} {out[-600:]}")
    check("...as duas primeiras esperaram, a terceira nao",
          [c.get("espera") for c in cut] == [True, True, False],
          str([c.get("espera") for c in cut]))
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...o run_end traz limite-de-uso",
          len(end) == 1 and end[0].get("motivo") == "limite-de-uso"
          and "is not lifting" in (end[0].get("detalhe") or "")
          and "never said when it resets" not in (end[0].get("detalhe") or ""),
          str(end))
    check("...tres chamadas e o item segue pending",
          len(calls) == 3 and st == {"a1": "pending"}, f"{len(calls)} {st}")


# Calls 1, 2, 4, 5 are cut by the 5h cap; call 3 closes the first pending item;
# any later call closes the next one.
_CUT_CUT_DONE_CUT_CUT = ("if n in (1, 2, 4, 5):\n    _cut()\n"
                         + allt.DONE_IN_ITS_QUEUE)


def test_no_deadline_an_item_closing_between_cuts_resets_the_count():
    """CS-6: cut, cut, a1 closes, cut, cut does not end the run (the 4th cut
    overall is only the 1st in a row); a2 then closes on the 6th call."""
    p, calls, st, ev = _cut_always_run(["--to-the-end"], _CUT_CUT_DONE_CUT_CUT,
                                       items=("a1", "a2"))
    out = p.stdout + p.stderr
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, cortes interrompidos por um item fechado: end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue",
          f"{end} {out[-600:]}")
    check("...seis chamadas e os dois itens done",
          len(calls) == 6 and st == {"a1": "done", "a2": "done"},
          f"{len(calls)} {st}")


def test_for_window_keeps_waiting_for_the_5h_reset():
    p, calls, st, ev = _cut_run(["--for", "2h"])
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("controle --for 2h: espera o reset e o item termina done",
          len(cut) == 1 and cut[0].get("espera") is True and st == {"a1": "done"},
          f"{cut} {st} {(p.stdout + p.stderr)[-500:]}")


def _cap_body(text, exit_code=1):
    """A fake `claude` that prints the cap `text` on every call and closes nothing."""
    return f"print({text!r})\nsys.exit({exit_code})\n"


def _weekly_run(args, text, extra_env=None):
    before = {k: os.environ.get(k) for k in (extra_env or {})}
    os.environ.update(extra_env or {})
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
            t0 = time.time()
            p, calls = allt._run(tmp, root, ["a"] + args + ["--no-verify"],
                                 claude_body=_cap_body(text))
            took = time.time() - t0
            return p, calls, allt._statuses(paths["a"]), _events(root), took
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


WEEKLY_TEXT = "You've hit your weekly limit \u00b7 resets Nov 30, 4pm"


def test_no_deadline_weekly_cap_ends_the_run_with_limite_semanal():
    """CS-5: no sleep, no retry; the item stays pending; the ledger tells the weekly
    cap apart; the final analysis is not run."""
    p, calls, st, ev, took = _weekly_run(["--to-the-end"], WEEKLY_TEXT)
    out = p.stdout + p.stderr
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, teto semanal: o run_end traz limite-semanal",
          len(end) == 1 and end[0].get("motivo") == "limite-semanal",
          f"{end} {out[-600:]}")
    check("...o item continua pending", st == {"a1": "pending"}, str(st))
    check("...o claude foi chamado uma vez so", len(calls) == 1, str(calls))
    check("...o detalhe cita o texto do reset",
          len(end) == 1 and "Nov 30, 4pm" in (end[0].get("detalhe") or "")
          and "weekly" in (end[0].get("detalhe") or ""), str(end))
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("...o limite_de_uso marca semanal e nao espera",
          len(cut) == 1 and cut[0].get("semanal") is True
          and cut[0].get("espera") is False, str(cut))
    check("...a analise final nao roda",
          not any(e["evento"] == "analise" and e.get("feita") for e in ev)
          and "analysis: running" not in out, out[-600:])
    check("...termina rapido", took < 60, f"{took:.1f}s")


def test_for_window_weekly_cap_keeps_limite_de_uso():
    p, calls, st, ev, _ = _weekly_run(["--for", "1h"], WEEKLY_TEXT)
    end = [e for e in ev if e["evento"] == "run_end"]
    check("--for 1h, teto semanal: o motivo continua limite-de-uso",
          len(end) == 1 and end[0].get("motivo") == "limite-de-uso",
          f"{end} {(p.stdout + p.stderr)[-500:]}")
    check("...o item continua pending", st == {"a1": "pending"}, str(st))


def test_no_deadline_dated_reset_without_the_word_weekly_is_weekly():
    p, calls, st, ev, _ = _weekly_run(
        ["--to-the-end"], "limit reached \u00b7 resets Nov 30, 4pm")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, reset com data: limite-semanal",
          len(end) == 1 and end[0].get("motivo") == "limite-semanal"
          and len(calls) == 1, f"{end} {calls} {(p.stdout + p.stderr)[-500:]}")


NO_HOUR_TEXT = "You've hit your usage limit"
_BLIND_ENV = {"CEPA_RUN_UNKNOWN_RESET_WAIT": "1"}


def test_no_deadline_cap_without_reset_hour_waits_and_ends_on_the_third_cut():
    """CS-13: with no reset time there is nothing to wait for, so the run with no
    deadline waits a fixed time (30 min; 1s here) and retries the same item. The
    third cut in a row ends it with `limite-de-uso`, which is also what stops a
    weekly cap whose text was not recognized."""
    p, calls, st, ev, took = _weekly_run(["--to-the-end"], NO_HOUR_TEXT, _BLIND_ENV)
    out = p.stdout + p.stderr
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("sem prazo, teto sem hora de reset: tres limite_de_uso",
          len(cut) == 3, f"{len(cut)} {out[-600:]}")
    check("...as duas primeiras esperaram, a terceira nao",
          [c.get("espera") for c in cut] == [True, True, False],
          str([c.get("espera") for c in cut]))
    check("...cada evento diz sem_hora_de_reset e nenhum diz semanal",
          all(c.get("sem_hora_de_reset") is True and not c.get("semanal")
              for c in cut), str(cut))
    check("...tres chamadas e o item segue pending",
          len(calls) == 3 and st == {"a1": "pending"}, f"{len(calls)} {st}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...o run_end traz limite-de-uso dizendo que nunca houve hora",
          len(end) == 1 and end[0].get("motivo") == "limite-de-uso"
          and "never said when it resets" in (end[0].get("detalhe") or ""),
          str(end))
    check("...a espera anunciada e a fixa", "did not say when it resets: waiting"
          in out, out[-600:])


def test_cap_without_reset_hour_waits_30_minutes_by_default():
    """CS-13: the fixed wait the spec promises is 30 min when the env is unset."""
    import importlib.machinery
    import importlib.util
    before = os.environ.pop("CEPA_RUN_UNKNOWN_RESET_WAIT", None)
    try:
        path = Path(__file__).resolve().parents[1] / "common" / "bin" / "cepa-run"
        loader = importlib.machinery.SourceFileLoader("cepa_run_cs13", str(path))
        mod = importlib.util.module_from_spec(
            importlib.util.spec_from_loader("cepa_run_cs13", loader))
        loader.exec_module(mod)
    finally:
        if before is not None:
            os.environ["CEPA_RUN_UNKNOWN_RESET_WAIT"] = before
    check("sem a variavel, a espera sem hora de reset e 1800s (30 min)",
          mod.UNKNOWN_RESET_WAIT == 1800, str(mod.UNKNOWN_RESET_WAIT))


def test_no_deadline_cap_without_reset_hour_resumes_the_same_item():
    """CS-13: one cut with no reset time, then the same item closes `done`."""
    before = {k: os.environ.get(k) for k in _BLIND_ENV}
    os.environ.update(_BLIND_ENV)
    body = ("import pathlib\n"
            "n = len(pathlib.Path(os.environ['FAKE_CHAMADAS']).read_text()"
            ".splitlines())\n"
            "if n == 1:\n"
            f"    print({NO_HOUR_TEXT!r})\n"
            "    sys.exit(1)\n" + allt.DONE_IN_ITS_QUEUE)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
            p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--no-verify",
                                             "--no-analysis"], claude_body=body)
            st, ev = allt._statuses(paths["a"]), _events(root)
    finally:
        for k, v in before.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("sem prazo, um corte sem hora: espera e retoma",
          len(cut) == 1 and cut[0].get("espera") is True
          and cut[0].get("sem_hora_de_reset") is True,
          f"{cut} {(p.stdout + p.stderr)[-500:]}")
    check("...duas chamadas e o item termina done",
          len(calls) == 2 and st == {"a1": "done"}, f"{len(calls)} {st}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...a run termina em end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))


def test_for_window_cap_without_reset_hour_still_ends_unslept():
    """CS-13 control: a run with a deadline keeps ending at once, unslept."""
    p, calls, st, ev, took = _weekly_run(["--for", "1h"], NO_HOUR_TEXT, _BLIND_ENV)
    end = [e for e in ev if e["evento"] == "run_end"]
    check("--for 1h, teto sem hora de reset: termina com limite-de-uso sem esperar",
          len(end) == 1 and end[0].get("motivo") == "limite-de-uso"
          and "did not say when it resets" in (end[0].get("detalhe") or "")
          and len(calls) == 1 and took < 60,
          f"{end} {calls} {took:.1f}s {(p.stdout + p.stderr)[-500:]}")
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("...o evento nao espera nem marca sem_hora_de_reset",
          len(cut) == 1 and cut[0].get("espera") is False
          and "sem_hora_de_reset" not in cut[0], str(cut))


STRUCTURED_WEEKLY = (
    "import json, time\n"
    "r = int(time.time()) + 20\n"
    "print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {\n"
    "    'status': 'rejected', 'resetsAt': r, 'rateLimitType': 'seven_day',\n"
    "    'isUsingOverage': False}}), flush=True)\n"
    "sys.exit(1)\n")


def test_no_deadline_structured_seven_day_rejection_is_weekly():
    """The `rateLimitType` of the rejected event names the seven-day window; the
    reset is 20s away, so without the weekly stop the run would sleep and retry."""
    before = os.environ.get("CEPA_UNTIL_MARGEM_RESET")
    os.environ["CEPA_UNTIL_MARGEM_RESET"] = "0"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
            p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--no-verify",
                                             "--no-analysis"],
                                 claude_body=STRUCTURED_WEEKLY)
            ev = _events(root)
    finally:
        if before is None:
            os.environ.pop("CEPA_UNTIL_MARGEM_RESET", None)
        else:
            os.environ["CEPA_UNTIL_MARGEM_RESET"] = before
    end = [e for e in ev if e["evento"] == "run_end"]
    check("evento estruturado seven_day: limite-semanal sem retentar",
          len(end) == 1 and end[0].get("motivo") == "limite-semanal"
          and len(calls) == 1, f"{end} {calls} {(p.stdout + p.stderr)[-500:]}")


def test_no_deadline_model_only_cap_is_not_weekly():
    """CS-5, the `not capped` guard: the cap of ONE model with a dated reset would
    read weekly if the guard were gone. With the default fallback (`opus`) the run
    would switch model instead of reaching this branch, so the fallback is off."""
    p, calls, st, ev, _ = _weekly_run(
        ["--to-the-end", "--fallback-model", "off"],
        "You've hit your Fable limit \u00b7 resets Nov 30, 4pm")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, teto so do modelo: o motivo e limite-de-uso, nao limite-semanal",
          len(end) == 1 and end[0].get("motivo") == "limite-de-uso",
          f"{end} {(p.stdout + p.stderr)[-500:]}")
    cut = [e for e in ev if e["evento"] == "limite_de_uso"]
    check("...o limite_de_uso nao marca semanal",
          len(cut) == 1 and not cut[0].get("semanal"), str(cut))
    check("...o item continua pending", st == {"a1": "pending"}, str(st))


def _bounded_run(args, text, timeout=60):
    """Like `_weekly_run`, but the child process group is killed after `timeout`s
    (a run that wrongly sleeps for hours must fail, not hang). Returns
    (timed_out, calls, events)."""
    import signal
    before = os.environ.get("CEPA_UNTIL_MARGEM_RESET")
    os.environ["CEPA_UNTIL_MARGEM_RESET"] = "0"
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = allt._repo(tmp, {"a": [base.item("a1")]})
            binv = base.fake_claude(tmp, _cap_body(text))
            env = dict(os.environ)
            env["PATH"] = f"{binv}:{env['PATH']}"
            env["FAKE_PLANO"] = str(Path(tmp) / "nenhum.yaml")
            env["FAKE_CHAMADAS"] = str(Path(tmp) / "chamadas.jsonl")
            env["CEPA_RUN_READER"] = "off"
            env["CEPA_WORKTREE_HOME"] = str(Path(tmp) / "worktrees")
            env["FAKE_CEPA_PLAN"] = str(allt.REPO / "common" / "bin" / "cepa-queue")
            proc = subprocess.Popen(
                [str(allt.CEPA), "run", "a"] + args
                + ["--no-verify", "--no-analysis", "--repo", str(root)],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                env=env, stdin=subprocess.DEVNULL, start_new_session=True)
            timed_out = False
            try:
                proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.communicate()
            return timed_out, _calls(tmp), _events(root)
    finally:
        if before is None:
            os.environ.pop("CEPA_UNTIL_MARGEM_RESET", None)
        else:
            os.environ["CEPA_UNTIL_MARGEM_RESET"] = before


def test_no_deadline_weekly_word_alone_ends_the_run_end_to_end():
    """CS-5: `weekly` in the phrase, reset 1 to 2 min ahead (the clock minute two
    ahead, truncated, so it never falls inside the bound or in the past), no date.
    Without the word signal the run waits that long and calls `claude` again (the
    60s bound turns that into a failure)."""
    timed_out, calls, ev = _bounded_run(
        ["--to-the-end"],
        f"You've hit your weekly limit \u00b7 resets {_clock_in(2)}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, palavra weekly sozinha: limite-semanal com uma chamada",
          not timed_out and len(end) == 1 and end[0].get("motivo") == "limite-semanal"
          and len(calls) == 1, f"timeout={timed_out} {end} {calls}")


def test_no_deadline_reset_more_than_5h_ahead_ends_the_run_end_to_end():
    """CS-5: a plain-hour reset 6h ahead, no date, no weekly word. Without the
    signal the run would sleep 6h (the 60s bound turns that into a failure)."""
    timed_out, calls, ev = _bounded_run(
        ["--to-the-end"],
        f"limit reached \u00b7 resets {_clock_in(360)}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, reset 6h adiante: limite-semanal com uma chamada",
          not timed_out and len(end) == 1 and end[0].get("motivo") == "limite-semanal"
          and len(calls) == 1, f"timeout={timed_out} {end} {calls}")


# ── CS-7: no deadline, the network drop is expected with no cap ─────────────

_NETWORK_RESULT = {
    "type": "result", "subtype": "success", "is_error": True,
    "terminal_reason": "api_error", "api_error_status": None,
    "stop_reason": "stop_sequence", "num_turns": 1,
    "result": "API Error: Can't reach the API server \u2014 check your internet "
              "or DNS (ENOTFOUND)"}


def _drops_then_done(drops):
    """A fake `claude` that exits with the network error on its first `drops`
    calls and closes the item `done` on the next."""
    return ("import pathlib\n"
            "n = len(pathlib.Path(os.environ['FAKE_CHAMADAS']).read_text()"
            ".splitlines())\n"
            f"if n <= {drops}:\n"
            f"    print(json.dumps({_NETWORK_RESULT!r}), flush=True)\n"
            "    sys.exit(1)\n"
            + allt.DONE_IN_ITS_QUEUE)


def _network_run(args, drops=4, opens_in=3, interval="0.5"):
    """Probe at a local port that starts listening `opens_in`s after launch,
    probed every `interval` seconds. Returns (timed_out, calls, status, events)."""
    import test_cepa_until_network as net
    port = net.free_port()
    saved = {k: os.environ.get(k) for k in
             ("CEPA_RUN_NETWORK_PROBE", "CEPA_RUN_PROBE_INTERVAL")}
    os.environ.update(net.environment(port, interval))
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
            net.listens_after(port, opens_in)
            try:
                p, calls = allt._run(
                    tmp, root, ["a"] + args + ["--no-verify", "--no-analysis"],
                    claude_body=_drops_then_done(drops))
                timed_out = False
            except subprocess.TimeoutExpired:
                calls, timed_out = _calls(tmp), True
            return timed_out, calls, allt._statuses(paths["a"]), _events(root)
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_no_deadline_four_network_drops_in_a_row_resume_the_same_item():
    """CS-7: with no deadline the cap of three drops does not apply: the fourth
    drop also waits for the probe and the same item closes `done`."""
    timed_out, calls, status, ev = _network_run(["--to-the-end"])
    drops = [e for e in ev if e["evento"] == "queda_de_rede"]
    end = [e for e in ev if e["evento"] == "run_end"]
    check("sem prazo, 4 quedas seguidas: a1 fecha done",
          not timed_out and status == {"a1": "done"}, f"{timed_out} {status}")
    check("...e o run_end nao e sem-rede",
          len(end) == 1 and end[0].get("motivo") != "sem-rede", str(end))
    check("...nenhum evento traz sem-rede como motivo de fim",
          not any(e.get("motivo") == "sem-rede" for e in ev
                  if e["evento"] == "run_end"), str(ev))
    check("...4 quedas, todas com espera true e o mesmo id",
          len(drops) == 4 and all(d["espera"] is True for d in drops)
          and {d["id"] for d in drops} == {"a1"}, str(drops))
    check("...seguidas chega a 4",
          [d["seguidas"] for d in drops] == [1, 2, 3, 4], str(drops))
    check("...claude foi chamado 5 vezes", len(calls) == 5, str(len(calls)))
    check("...pausa_seg so nas quedas 3 e 4",
          len(drops) == 4 and not drops[0].get("pausa_seg")
          and not drops[1].get("pausa_seg")
          and all(d.get("pausa_seg") for d in drops[2:]), str(drops))
    check("...run_end.quedas_de_rede e 4",
          len(end) == 1 and end[0].get("quedas_de_rede") == 4, str(end))


def test_no_deadline_pause_from_the_third_drop_is_really_slept():
    """CS-7: from the third drop in a row the run sleeps one probe interval
    before probing; with the port already open, drops 1 and 2 return at once."""
    timed_out, calls, status, ev = _network_run(
        ["--to-the-end"], opens_in=0, interval="2")
    drops = [e for e in ev if e["evento"] == "queda_de_rede"]
    back = [e["segundos"] for e in ev if e["evento"] == "rede_voltou"]
    check("sem prazo, sonda aberta: as quedas 1 e 2 voltam na hora, a 3 e a 4 "
          "esperam o intervalo da sonda",
          not timed_out and status == {"a1": "done"} and len(back) == 4
          and back[0] < 2 and back[1] < 2 and back[2] >= 2 and back[3] >= 2,
          f"{timed_out} {status} {back}")
    check("...pausa_seg traz o intervalo da sonda",
          [d.get("pausa_seg") for d in drops] == [None, None, 2.0, 2.0],
          str(drops))


def test_for_window_third_network_drop_in_a_row_still_ends_sem_rede():
    """CS-7 control: with `--for 1h` the third drop in a row ends the run."""
    timed_out, calls, status, ev = _network_run(["--for", "1h"], opens_in=0)
    drops = [e for e in ev if e["evento"] == "queda_de_rede"]
    end = [e for e in ev if e["evento"] == "run_end"]
    check("com --for 1h, run_end sem-rede na terceira queda",
          not timed_out and len(end) == 1 and end[0].get("motivo") == "sem-rede"
          and len(drops) == 3 and len(calls) == 3, f"{timed_out} {end} {len(calls)}")
    check("...a1 nao fica done", status.get("a1") != "done", str(status))
    check("...nenhum pausa_seg no registro",
          not any(d.get("pausa_seg") for d in drops), str(drops))


# CS-8: the attempt that passes `--item-ceiling` is killed, counts as a failure
# of the item, and the run goes on.
HANG_FIRST_THEN_DONE = allt.ATTEMPT_COUNTER + (
    "if ident == 'a1':\n"
    "    kid = subprocess.Popen(['sleep', '60'])\n"
    "    open(os.path.join(os.path.dirname(os.environ['FAKE_CHAMADAS']),"
    " 'filho-' + str(n)), 'w').write(str(kid.pid))\n"
    "    time.sleep(60)\n"
    "    sys.exit(0)\n"
    "subprocess.run(cp + ['start', queue, ident] + repo, check=True,"
    " capture_output=True)\n"
    "commit('1')\n"
    "subprocess.run(cp + ['finish', queue, ident, '--status', 'done',"
    " '--evidence', 'ok'] + repo, check=True)\n")


def _pid_alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _ceiling_run(extra, attempts="1"):
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1"), base.item("a2")]})
        t0 = time.monotonic()
        p, calls = allt._run(tmp, root, ["a", "--to-the-end", "--item-ceiling",
                                         "0.05m", "--attempts-per-item", attempts,
                                         "--no-verify", "--no-analysis"] + extra,
                             claude_body=HANG_FIRST_THEN_DONE)
        took = time.monotonic() - t0
        kids = [int(f.read_text()) for f in sorted(Path(tmp).glob("filho-*"))]
        alive = list(kids)
        for _ in range(30):  # up to ~3s for the killed group to be gone and reaped
            alive = [k for k in kids if _pid_alive(k)]
            if not alive:
                break
            time.sleep(0.1)
        return p, calls, allt._statuses(paths["a"]), _events(root), took, kids, alive


def test_item_ceiling_kills_the_attempt_and_the_run_goes_on():
    p, calls, st, ev, took, kids, alive = _ceiling_run([])
    out = p.stdout + p.stderr
    ends = [e for e in ev if e["evento"] == "item_end"]
    first = next((e for e in ends if e.get("id") == "a1"), {})
    check("teto do item: sai com 0", p.returncode == 0, f"rc={p.returncode} {out[-1200:]}")
    check("...item_end do a1 com motivo_fim teto-do-item",
          first.get("motivo_fim") == "teto-do-item", str(first))
    check("...a1 blocked e a2 done", st == {"a1": "blocked", "a2": "done"}, str(st))
    check("...o claude foi chamado 2 vezes", len(calls) == 2, str(calls))
    check("...a run nao esperou os 60s do claude", took < 40, f"{took:.1f}s")
    check("...o grupo de processos morreu (sem sleep orfao)",
          len(kids) == 1 and not alive, f"{kids} {alive}")
    end = [e for e in ev if e["evento"] == "run_end"]
    check("...run_end end-of-queue",
          len(end) == 1 and end[0].get("motivo") == "end-of-queue", str(end))


def test_item_ceiling_kill_consumes_an_attempt():
    p, calls, st, ev, took, kids, alive = _ceiling_run([], attempts="2")
    a1 = [e for e in ev if e["evento"] == "item_end" and e.get("id") == "a1"]
    check("2 tentativas: a1 tentado duas vezes, ambas teto-do-item",
          len(a1) == 2 and all(e.get("motivo_fim") == "teto-do-item" for e in a1),
          str(a1))
    check("...a1 blocked e a2 done", st == {"a1": "blocked", "a2": "done"}, str(st))
    check("...nenhum sleep orfao", len(kids) == 2 and not alive, f"{kids} {alive}")


def test_item_ceiling_default_is_3h_in_the_plan_and_the_flag_is_listed():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        p, _ = allt._run(tmp, root, ["a", "--to-the-end", "--dry-run", "--no-verify"])
        check("plano sem prazo mostra o teto de 3h por tentativa",
              "3h" in p.stdout and "item ceiling" in p.stdout, p.stdout[-800:])
        p, _ = allt._run(tmp, root, ["a", "--to-the-end", "--item-ceiling", "90m",
                                     "--dry-run", "--no-verify"])
        check("...e --item-ceiling 90m aparece como 1h30", "1h30" in p.stdout,
              p.stdout[-800:])
    h = subprocess.run([str(allt.CEPA), "run", "--help"], capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    check("`cepa run --help` lista --item-ceiling",
          "--item-ceiling" in h.stdout + h.stderr, (h.stdout + h.stderr)[-400:])


def test_for_window_refuses_item_ceiling():
    """CS-10: `--item-ceiling` is only for `--to-the-end`; with a deadline the slack is
    the attempt's ceiling (see the control right below). Covered in depth by
    test_item_ceiling_is_refused_with_a_deadline; here the original scenario."""
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = allt._repo(tmp, {"a": [base.item("a1")]})
        p, calls = allt._run(tmp, root, ["a", "--for", "1h", "--item-ceiling", "0.02m",
                                         "--no-verify", "--no-analysis"],
                             claude_body="time.sleep(4)\n" + allt.DONE_IN_ITS_QUEUE)
        check("--for com --item-ceiling sai com 2 citando a flag",
              p.returncode == 2 and "--item-ceiling" in p.stderr, p.stderr[-400:])
        check("...a1 segue pending e o claude nao foi chamado",
              allt._statuses(paths["a"]) == {"a1": "pending"} and not calls,
              f"{allt._statuses(paths['a'])} {calls}")


def test_for_run_killed_at_the_slack_still_records_folga():
    """CS-8 scope: with a deadline the attempt's limit is deadline + slack, so the kill
    is `folga`, never `teto-do-item` (that reason belongs to the run with no deadline).

    Window 0.2m (12s), reserve 0.05m, slack 0.05m (3s): the 60s claude is killed at ~15s.
    No `--item-ceiling` is passed (the default 3h is not what ends the attempt).
    """
    with tempfile.TemporaryDirectory() as tmp:
        root, _paths = allt._repo(tmp, {"a": [base.item("a1")]})
        t0 = time.monotonic()
        p, calls = allt._run(tmp, root, ["a", "--for", "0.2m", "--min-reserve", "0.05m",
                                         "--slack", "0.05m", "--no-verify",
                                         "--no-analysis"],
                             claude_body="time.sleep(60)\n")
        took = time.monotonic() - t0
        ends = [e for e in _events(root)
                if e["evento"] == "item_end" and e.get("id") == "a1"]
        check("--for: o claude foi chamado uma vez", len(calls) == 1, str(calls))
        check("...item_end do a1 com motivo_fim folga (nao teto-do-item)",
              len(ends) == 1 and ends[0].get("motivo_fim") == "folga",
              f"{ends} {(p.stdout + p.stderr)[-600:]}")
        check("...o kill foi pela folga, nao pelos 60s do claude", took < 45,
              f"{took:.1f}s")


# ---- CS-11: the readers of the run record accept a run with no deadline ----

import socket  # noqa: E402


def _live_record(root, queue, pid, deadline):
    """A `rodando` run of `queue` as the supervisor leaves it, with `deadline`
    (None = a `--to-the-end` run: `prazo` null and `sem_prazo` true)."""
    d = Path(root) / ".claude" / "queues" / queue / "until"
    d.mkdir(parents=True, exist_ok=True)
    run = "2026-12-03-0900"
    extra = {"sem_prazo": True} if deadline is None else {}
    state = {"run": run, "fila": queue, "estado": "rodando", "branch": "until/x",
             "registro": f"{run}.jsonl", "pid": pid, "host": socket.gethostname(),
             "prazo": deadline, **extra}
    (d / f"{run}.estado.json").write_text(json.dumps(state), encoding="utf-8")
    evs = [{"evento": "run_start", "fila": queue, "prazo": deadline, "pid": pid,
            "quando": "2026-12-03T09:00:00", "branch": "until/x", **extra},
           {"evento": "run_end", "quando": "2026-12-03T10:00:00", "motivo": "fila-esgotada"}]
    (d / f"{run}.jsonl").write_text("\n".join(json.dumps(e) for e in evs) + "\n",
                                    encoding="utf-8")
    return d / f"{run}.jsonl"


def _cepa(tmp, root, args):
    p, calls = allt._run(tmp, root, args, via_launcher=True)
    return p, calls


def test_readers_accept_a_run_with_no_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        alive = base._cepa_until_process()
        try:
            ledger = _live_record(root, "a", alive.pid, None)
            p, calls = _cepa(tmp, root, ["a", "--for", "1h"])
            check("sem prazo: `cepa run a --for 1h` sai com 2 e cita a run viva",
                  p.returncode == 2 and not calls
                  and "already in progress" in p.stderr
                  and f"pid {alive.pid}" in p.stderr, f"{p.returncode} {p.stderr[:300]}")
            check("...e diz em palavras que a run nao tem prazo",
                  "no deadline" in p.stderr and "deadline ?" not in p.stderr,
                  p.stderr[:300])
            env = dict(os.environ, CEPA_RUN_READER="off")
            q = subprocess.run([str(allt.CEPA), "run", "pending", "--repo", str(root)],
                               capture_output=True, text=True, env=env, timeout=60)
            check("sem prazo: `cepa run pending` sai com 0", q.returncode == 0,
                  f"{q.returncode} {(q.stdout + q.stderr)[-300:]}")
            check("...sem traceback nem 'None'",
                  "Traceback" not in q.stderr and "None" not in q.stdout, q.stderr[-300:])
            g = subprocess.run([str(allt.CEPA), "run", "digest", str(ledger)],
                               capture_output=True, text=True, env=env, timeout=60)
            check("sem prazo: `cepa run digest` imprime 'prazo: sem prazo'",
                  g.returncode == 0 and "prazo: sem prazo" in g.stdout
                  and "prazo: None" not in g.stdout,
                  f"{g.returncode} {g.stdout[:600]} {g.stderr[-300:]}")
        finally:
            alive.kill()
            alive.wait()


def test_readers_still_show_the_deadline_of_a_run_with_one():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        alive = base._cepa_until_process()
        try:
            iso = "2026-12-03T23:45:00"
            ledger = _live_record(root, "a", alive.pid, iso)
            p, calls = _cepa(tmp, root, ["a", "--for", "1h"])
            check("com prazo: recusa 2 com a data no formato de sempre",
                  p.returncode == 2 and "deadline 03/12 23:45" in p.stderr
                  and "no deadline" not in p.stderr, f"{p.returncode} {p.stderr[:300]}")
            env = dict(os.environ, CEPA_RUN_READER="off")
            g = subprocess.run([str(allt.CEPA), "run", "digest", str(ledger)],
                               capture_output=True, text=True, env=env, timeout=60)
            check("com prazo: o digest imprime a data ISO",
                  f"prazo: {iso}" in g.stdout and "sem prazo" not in g.stdout,
                  g.stdout[:600])
        finally:
            alive.kill()
            alive.wait()


def test_all_refusal_names_a_live_all_run_with_no_deadline():
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        alive = base._cepa_until_process()
        try:
            _live_record(root, "_all", alive.pid, None)
            p, calls = _cepa(tmp, root, ["a", "--for", "1h"])
            check("run --all viva sem prazo: recusa 2 dizendo 'no deadline'",
                  p.returncode == 2 and not calls and "`--all` run is in progress" in p.stderr
                  and "no deadline" in p.stderr and "deadline ?" not in p.stderr,
                  f"{p.returncode} {p.stderr[:300]}")
        finally:
            alive.kill()
            alive.wait()


def _refusal(queue, deadline):
    """stderr and exit code of `cepa run a --for 1h` next to a live run of `queue`
    recorded with `deadline`, plus the live pid."""
    with tempfile.TemporaryDirectory() as tmp:
        root = _setup(tmp)
        alive = base._cepa_until_process()
        try:
            _live_record(root, queue, alive.pid, deadline)
            p, calls = _cepa(tmp, root, ["a", "--for", "1h"])
            return p, calls, alive.pid
        finally:
            alive.kill()
            alive.wait()


def test_refusals_name_the_deadline_exactly_once():
    iso = "2026-12-03T23:45:00"
    # (queue of the live run, recorded deadline, the exact words after the pid)
    cases = [("a", None, "no deadline). "), ("a", iso, "deadline 03/12 23:45). "),
             ("a", "not-a-date", "deadline ?). "),
             ("_all", None, "no deadline); "), ("_all", iso, "deadline 03/12 23:45); "),
             ("_all", "not-a-date", "deadline ?); ")]
    for queue, deadline, words in cases:
        p, calls, pid = _refusal(queue, deadline)
        check(f"recusa com run viva de `{queue}` e prazo {deadline!r}: sai 2 com "
              f"'pid N, {words.strip()}'",
              p.returncode == 2 and not calls and f"pid {pid}, {words}" in p.stderr
              and "Traceback" not in p.stderr, f"{p.returncode} {p.stderr[:300]}")


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
