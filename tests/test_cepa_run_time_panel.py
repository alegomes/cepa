#!/usr/bin/env python3
"""CS-1 of docs/spec/tempos-do-run.md: the final screen of `cepa run` has a `Time`
panel, right after `Items`, with start, end, duration, work and build of each item
and the whole run on the last line. The arithmetic lives in common/bin/_run_times.py.

Run with `python3 tests/test_cepa_run_time_panel.py`.
"""

import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common" / "bin"))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
import _run_times  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def ev(kind, at, **kw):
    return {"evento": kind, "quando": at, **kw}


def test_the_arithmetic_adds_attempts_ends_at_the_build_and_counts_a_shared_build_once():
    import _run_times as t
    events = [
        ev("run_start", "2026-12-17T23:50:00"),
        ev("item_start", "2026-12-17T23:51:00", id="a1", tentativa=1),
        ev("item_end", "2026-12-17T23:55:00", id="a1", segundos=240, tentativa=1),
        ev("verify", "2026-12-17T23:58:00", id="a1", verde=False, segundos=180),
        ev("item_start", "2026-12-17T23:58:30", id="a1", tentativa=2),
        ev("item_end", "2026-12-18T00:02:30", id="a1", segundos=240, tentativa=2),
        ev("verify", "2026-12-18T00:05:30", id="a1", verde=True, segundos=180),
        ev("item_start", "2026-12-18T00:06:00", id="a2", tentativa=1),
        ev("item_end", "2026-12-18T00:07:00", id="a2", segundos=60, tentativa=1),
        ev("verify", "2026-12-18T00:09:00", id="a2", verde=True, segundos=120, par="a3"),
        ev("run_end", "2026-12-18T00:10:00", motivo="fila-vazia"),
    ]
    items, run = t.measure(events)
    a1, a2 = items
    check("a1: o trabalho soma as duas tentativas", a1["work"] == 480, str(a1))
    check("a1: o build soma os dois builds", a1["build"] == 360, str(a1))
    check("a1: o fim é o fim do último build",
          a1["end"].isoformat() == "2026-12-18T00:05:30", str(a1))
    check("a1: o início é o da primeira largada",
          a1["start"].isoformat() == "2026-12-17T23:51:00", str(a1))
    check("a2: o build é marcado como compartilhado", a2["shared"] is True, str(a2))
    check("o run: início e fim vêm de run_start e run_end",
          run["start"].isoformat() == "2026-12-17T23:50:00"
          and run["end"].isoformat() == "2026-12-18T00:10:00" and run["finished"], str(run))
    check("o run: trabalho = 240 + 240 + 60", run["work"] == 540, str(run))
    check("o run: o build compartilhado conta uma vez (180 + 180 + 120)",
          run["build"] == 480, str(run))
    rows = t.time_rows(events)
    check("uma linha por item e o run na última", [r[0] for r in rows] == ["a1", "a2", "run"],
          str(rows))
    check("a1 no mesmo dia do run: sem data na largada, com dd/mm no fim",
          rows[0][1] == "23:51 → 18/12 00:05 (14m)", rows[0][1])
    check("a2 mostra a marca shared", rows[1][3] == "build 2m shared", str(rows[1]))
    check("o run mostra início, fim e duração",
          rows[2][1] == "23:50 → 18/12 00:10 (20m)", rows[2][1])
    open_run = t.time_rows(events[:-1])
    check("sem run_end: o fim é o último evento e vem a marca not finished",
          open_run[-1][1] == "23:50 → 18/12 00:09 (19m) not finished", open_run[-1][1])



def test_a_new_attempt_without_a_build_ends_at_its_session_not_at_the_old_build():
    import _run_times as t
    events = [
        ev("run_start", "2026-12-18T10:00:00"),
        ev("item_start", "2026-12-18T10:01:00", id="a1", tentativa=1),
        ev("item_end", "2026-12-18T10:05:00", id="a1", segundos=240, tentativa=1),
        ev("verify", "2026-12-18T10:08:00", id="a1", verde=False, segundos=180),
        ev("item_start", "2026-12-18T10:09:00", id="a1", tentativa=2),
        ev("item_end", "2026-12-18T10:20:00", id="a1", segundos=660, tentativa=2,
           status="blocked"),
        ev("run_end", "2026-12-18T10:21:00"),
    ]
    a1 = t.measure(events)[0][0]
    check("a segunda tentativa travou sem build: o fim é o fim da sessão dela",
          a1["end"].isoformat() == "2026-12-18T10:20:00", str(a1))
    check("...e o build da primeira tentativa continua somado", a1["build"] == 180, str(a1))


def test_a_shared_build_ends_and_marks_both_items_and_counts_once():
    import _run_times as t
    events = [
        ev("run_start", "2026-12-18T10:00:00"),
        ev("item_start", "2026-12-18T10:01:00", id="a2", tentativa=1),
        ev("item_end", "2026-12-18T10:05:00", id="a2", segundos=240, tentativa=1),
        ev("verify_adiado", "2026-12-18T10:05:01", id="a2"),
        ev("item_start", "2026-12-18T10:06:00", id="a3", tentativa=1),
        ev("item_end", "2026-12-18T10:10:00", id="a3", segundos=240, tentativa=1),
        # The real ledger: the build of a3 checks a2 too (`par`), then the
        # pair's green event, with no seconds, names a2 with `par` a3.
        ev("verify", "2026-12-18T10:14:00", id="a3", verde=True, segundos=240, par="a2"),
        ev("verify", "2026-12-18T10:14:00", id="a2", verde=True, par="a3"),
        ev("run_end", "2026-12-18T10:15:00"),
    ]
    (a2, a3), run = t.measure(events)
    for r in (a2, a3):
        check(f"{r['name']}: termina no fim do build compartilhado",
              r["end"].isoformat() == "2026-12-18T10:14:00", str(r))
        check(f"{r['name']}: o build compartilhado entra na linha dele", r["build"] == 240, str(r))
        check(f"{r['name']}: marcado como shared", r["shared"] is True, str(r))
    check("no total do run o build compartilhado conta uma vez", run["build"] == 240, str(run))
    rows = t.time_rows(events)
    check("as duas linhas mostram build 4m shared",
          [r[3] for r in rows[:2]] == ["build 4m shared"] * 2, str(rows))

def test_durations_are_human():
    import _run_times as t
    got = [t.human_duration(s) for s in (45, 720, 12480, None)]
    check("45s, 12m, 3h28 e — para ausente", got == ["45s", "12m", "3h28", "—"], str(got))
    check("minutos com zero à esquerda", t.human_duration(3600 + 5 * 60) == "1h05")
    check("os limites: 59s, 1m, 59m e 1h00",
          [t.human_duration(s) for s in (59, 60, 3599, 3600)] == ["59s", "1m", "59m", "1h00"])


def test_the_final_screen_has_a_time_panel_of_three_lines_after_items():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        # a1 needs two attempts: the build is red twice (the repeat of the first
        # attempt included), then the second attempt's build is green.
        body = WORKS
        binv = fake_claude(tmp, body)
        cont = Path(tmp) / "n-verify"
        verify = (f"n=$(cat {cont} 2>/dev/null || echo 0); "
                  f"echo $((n+1)) > {cont}; [ $n -ge 2 ]")
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", verify, "--no-analysis"],
                         extra_env={"COLUMNS": "100"})
        out = ANSI.sub("", p.stdout + p.stderr)
        end = out[out.find("ended at"):]
        check("o painel Time existe", "── Time" in end, end[-1500:])
        check("...depois de Items", end.find("── Items") < end.find("── Time"), end[-1500:])
        after = end[end.find("── Time"):].splitlines()[1:]
        panel = []
        for l in after:
            if "→" not in l:
                break
            panel.append(l.strip())
        starts = [e for e in ledger_of(root) if e["evento"] == "item_start"
                  and e["id"] == "a1"]
        check("o a1 teve duas tentativas (build vermelho e volta)", len(starts) == 2,
              str(starts))
        check("três linhas: dois itens e o run", len(panel) == 3, str(panel))
        names = [l.split()[0] for l in panel]
        check("os nomes: a1, a2 e run", names == ["a1", "a2", "run"], str(panel))
        span = re.compile(r"^\S+\s+\d\d:\d\d → \d\d:\d\d \(\d+[smh]\d*\)\s+work \S+\s+build \S+")
        check("cada linha traz início → fim (duração), work e build",
              all(span.match(l) for l in panel), str(panel))
        ev = ledger_of(root)
        a1_builds = [e for e in ev if e["evento"] == "verify"
                     and "a1" in (e.get("id"), e.get("par"))]
        check("o a1 teve um build vermelho", any(e.get("verde") is False for e in a1_builds),
              str(a1_builds))
        a1_row = next(l for l in panel if l.split()[0] == "a1")
        last_build = datetime.fromisoformat(a1_builds[-1]["quando"]).strftime("%H:%M")
        check("o fim do a1 é o fim do último build dele",
              a1_row.split()[3] == last_build, f"{a1_row} vs {last_build}")
        work = sum(e["segundos"] for e in ev if e["evento"] == "item_end" and e["id"] == "a1")
        check("o trabalho do a1 soma as duas tentativas",
              f"work {_run_times.human_duration(work)}" in a1_row, f"{a1_row} vs {work}s")
        rows, _ = _run_times.measure(ev)
        a1 = next(r for r in rows if r["name"] == "a1")
        check("a conta soma os segundos das duas sessões", a1["work"] == work, str(a1))
        check("a conta soma os builds do a1",
              a1["build"] == sum(e.get("segundos") or 0 for e in a1_builds), str(a1))
        run_row = panel[-1].split()
        hm = lambda k: datetime.fromisoformat(next(e for e in ev if e["evento"] == k)["quando"]).strftime("%H:%M")
        check("a última linha traz início e fim do run",
              run_row[1] == hm("run_start") and run_row[3] == hm("run_end"), str(run_row))
        check("cabe em 100 colunas", all(len(l) <= 100 for l in end.splitlines()), end[-800:])
        check("o run termina bem", p.returncode == 0, out[-800:])



# The fake `claude` appends to the run ledger an event the Time arithmetic cannot
# take (an `item_start` whose id is a list, not hashable): measuring fails.
BREAKS_THE_LEDGER = WORKS + (
    "import glob\n"
    "_led = sorted(glob.glob(os.path.join(os.path.dirname(PLANO), 'until', '*.jsonl')))[-1]\n"
    "open(_led, 'a').write(json.dumps({'evento': 'item_start', 'id': ['x'],"
    " 'quando': '2026-12-18T10:00:00'}) + '\\n')\n")


def test_a_failure_to_measure_skips_the_panel_and_the_run_ends_the_same():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, BREAKS_THE_LEDGER)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", "true", "--no-analysis"],
                         extra_env={"COLUMNS": "100"})
        out = ANSI.sub("", p.stdout + p.stderr)
        end = out[out.find("ended at"):]
        check("o run termina com saída 0", p.returncode == 0, out[-1500:])
        check("o painel Items continua lá", "── Items" in end, end[-1500:])
        check("o painel Time é pulado", "── Time" not in end, end[-1500:])
        check("o registro guarda o aviso de que o painel foi pulado",
              any(e.get("evento") == "aviso" and "Time panel skipped" in str(e.get("texto"))
                  for e in ledger_of(root)), str(ledger_of(root))[-1500:])

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
