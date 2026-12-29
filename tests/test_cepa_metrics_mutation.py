#!/usr/bin/env python3
"""`cepa mutate` records a `proof_mutation` event and `cepa metrics` shows what
the machine killed, per repo (CS-13 of
docs/spec/mechanical-mutation-before-the-agent.md).

Every ledger is a throwaway directory (CEPA_TELEMETRY_DIR); the expected values
were counted by hand over it.

Run: tests/run-all.sh --quick test_cepa_metrics_mutation
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from _isolated_telemetry import isolate

isolate()

from test_cepa_metrics_proof_bounces import run as metrics, section, write_ledger  # noqa: E402
from test_cepa_mutate import (BIN, X_REPO, commit, fake_common, git, make_repo,  # noqa: E402
                              result, script)

TITLE = "mutação mecânica"
FAILURES = []


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def events_of(tele):
    return [json.loads(line) for f in sorted(Path(tele).glob("events-*.jsonl"))
            for line in f.read_text(encoding="utf-8").splitlines()]


def mutate(tree, tele, *args, command=None):
    return subprocess.run(
        [*(command or [sys.executable, str(BIN)]), "IT-1", "--repo", str(tree), *args],
        capture_output=True, text=True, timeout=300,
        env={**os.environ, "CEPA_TELEMETRY_DIR": str(tele)})


# The test calls `f` alone, so the breaks of `g` and `h` survive. The text file
# is not Python: its five lines get no break.
X_BASE = "".join(f"def {n}(a):\n    return a\n\n\n" for n in "fgh")
X_HEAD = X_BASE.replace("return a", "return a + 1")
Y_HEAD = "one\ntwo\nthree\nfour\nfive\n"
SLEEP = 0.4
X_TEST = script(f"import time\nfrom x import f\ntime.sleep({SLEEP})\nassert f(1) == 2")


def test_event_of_a_run(tmp):
    """Run from a linked worktree whose folder is not the repo's name."""
    tree = tmp / "until-42"
    repo, _, head = make_repo(
        tmp, {"lib/x.py": X_BASE},
        {"lib/x.py": X_HEAD, "lib/y.txt": Y_HEAD, "tests/test_x.py": X_TEST},
        claimed={"cwd": str(tree)})
    git(repo, "worktree", "add", "-q", "--detach", str(tree), head)
    started = time.monotonic()
    r = mutate(tree, tmp / "tele")
    wall = time.monotonic() - started
    doc = result(tree)
    check("the run records a result", r.returncode == 0 and doc, r.stderr)
    if not doc:
        return
    s = doc["summary"]
    check("the fixture tells the counts apart",
          (s["total"], s["killed"], s["survived"], s["timeout"], s["not_mutated"])
          == (6, 2, 4, 0, 5), s)
    events = events_of(tmp / "tele")
    check("one event, in the caller's ledger", len(events) == 1, events)
    if len(events) != 1:
        return
    e = events[0]
    check("the event has the item, the counts of the result file and the real repo",
          {k: v for k, v in e.items() if k not in ("ts", "seconds")}
          == {"event": "proof_mutation", "repo": "proj", "card": "IT-1", **s}, e)
    runs = 1 + s["total"] + s["killed"]  # baseline, breaks, green re-runs
    check("seconds is the time of the whole command, not of the breaks alone",
          sum(m["seconds"] for m in doc["mutants"]) + SLEEP * s["killed"]
          < e["seconds"] < wall and e["seconds"] > SLEEP * runs, (e, wall))


DRIVER = """
import importlib.machinery, importlib.util, sys, time, types
loader = importlib.machinery.SourceFileLoader("m", sys.argv[1])
mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("m", loader))
loader.exec_module(mod)
clock = [1000.0]
mod.time = types.SimpleNamespace(monotonic=lambda: clock[0], sleep=time.sleep)
inner = mod.mutate
def late(*a):
    out = inner(*a)
    clock[0] = 1012.3456
    return out
mod.mutate = late
first = mod.forget_git_location
def early():  # the first step of the command: its time counts too
    first()
    clock[0] = 1000.5
mod.forget_git_location = early
mod.MIN_LIMIT = 2
sys.exit(mod.main(sys.argv[2:]))
"""


def test_exact_seconds_and_timeout(tmp):
    """A frozen clock that moves at the first step and after the breaks, and a
    2 s limit."""
    loop = "def f(flag):\n    if {}:\n        return 1\n    while True:\n        pass\n"
    repo, _, _ = make_repo(
        tmp, {"lib/x.py": loop.format("flag is True")},
        {"lib/x.py": loop.format("flag"),
         "tests/test_x.py": script("from x import f\nassert f(True) == 1")})
    r = mutate(repo, tmp / "tele", "--json",
               command=[sys.executable, "-c", DRIVER, str(BIN)])
    events = events_of(tmp / "tele")
    check("--json records the event too", r.returncode == 0 and len(events) == 1,
          (r.returncode, r.stderr, events))
    if len(events) != 1:
        return
    e = events[0]
    check("seconds is end minus start, with two decimals", e["seconds"] == 12.35, e)
    check("a timeout is counted apart from killed",
          (e["total"], e["killed"], e["timeout"]) == (1, 0, 1), e)


def test_no_result_no_event(tmp):
    red = script("raise SystemExit(1)")
    repo, _, _ = make_repo(tmp, X_REPO[0], {**X_REPO[1], "tests/test_x.py": red})
    r = mutate(repo, tmp / "red")
    check("baseline-red leaves no event",
          r.returncode == 1 and "baseline-red" in r.stderr
          and events_of(tmp / "red") == [], (r.returncode, events_of(tmp / "red")))

    repo, _, _ = make_repo(tmp, *X_REPO, name="refused")
    binary = fake_common(tmp, "no-isolate", "exit 71\n")
    r = mutate(repo, tmp / "iso", command=[sys.executable, str(binary)])
    check("a refusal of `cepa isolate` leaves no event",
          r.returncode == 3 and events_of(tmp / "iso") == [],
          (r.returncode, r.stderr, events_of(tmp / "iso")))

    repo, _, _ = make_repo(tmp, *X_REPO, name="unwritable")
    commit(repo, {"docs/proof": "a file\n"}, "docs/proof is a file")
    r = mutate(repo, tmp / "write")
    check("a result that cannot be written leaves no event",
          r.returncode == 4 and events_of(tmp / "write") == [],
          (r.returncode, r.stderr, events_of(tmp / "write")))

    marker = tmp / "running"
    slow = script(f"import time\nopen({str(marker)!r}, 'w').close()\ntime.sleep(60)")
    repo, _, _ = make_repo(tmp, X_REPO[0], {**X_REPO[1], "tests/test_x.py": slow},
                           name="interrupted")
    proc = subprocess.Popen([sys.executable, str(BIN), "IT-1", "--repo", str(repo)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={**os.environ, "CEPA_TELEMETRY_DIR": str(tmp / "sig")})
    until = time.monotonic() + 60
    while not marker.exists() and time.monotonic() < until:
        time.sleep(0.05)
    proc.send_signal(signal.SIGTERM)
    code = proc.wait(timeout=60)
    check("an interrupted run leaves no event",
          marker.exists() and code == 128 + signal.SIGTERM
          and events_of(tmp / "sig") == [],
          (marker.exists(), code, events_of(tmp / "sig")))


def test_unwritable_ledger(tmp):
    repo, _, _ = make_repo(tmp, *X_REPO)
    (tmp / "tele").write_text("not a directory\n")
    r = mutate(repo, tmp / "tele")
    check("a ledger that cannot be written changes neither the exit nor the result",
          r.returncode == 0 and result(repo) and "written: " in r.stdout
          and not r.stderr, (r.returncode, r.stdout, r.stderr))


# ── cepa metrics ────────────────────────────────────────────────────────────

def event(repo, total, killed, survived, timeout, not_mutated, seconds, **extra):
    return {"event": "proof_mutation", "repo": repo, "card": "A", "total": total,
            "killed": killed, "survived": survived, "timeout": timeout,
            "not_mutated": not_mutated, "seconds": seconds, **extra}


def ledger():
    partial = event("r", 50, 50, 0, 0, 0, 1)
    del partial["killed"]
    return [event("r", 10, 8, 2, 0, 3, 10.111),
            event("r", 5, 5, 0, 0, 4, 20.222),
            event("s", 12, 3, 5, 4, 7, 2),
            event("z", 0, 0, 0, 0, 6, 1),
            event("", 2, 1, 1, 0, 0, 3),
            partial,
            {**event("r", 40, 40, 0, 0, 0, 1), "event": "session_start"},
            event("r", "50", 50, 0, 0, 0, 1),
            event("r", 50, 50, True, 0, 0, 1),
            event("r", 50, 50, 0, 0, 0, None),
            event("r", 100, 100, 0, 0, 0, 1, ts="2001-01-01T00:00:00+00:00")]


R = {"runs": 2, "total": 15, "killed": 13, "survived": 2, "timeout": 0,
     "not_mutated": 7, "seconds": 30.33}
S = {"runs": 1, "total": 12, "killed": 3, "survived": 5, "timeout": 4,
     "not_mutated": 7, "seconds": 2}


def report(events, *args):
    with tempfile.TemporaryDirectory() as tmp:
        write_ledger(tmp, events)
        r = metrics(tmp, *args)
    check(f"cepa metrics {' '.join(args)} exits 0", r.returncode == 0, r.stderr[-800:])
    return r.stdout


def test_metrics_section(tmp):
    out = report(ledger())
    check("the section has its whole title",
          "## Proof gate — mutação mecânica (quebras mortas pela máquina), por repo"
          in out.splitlines(), out)
    body = section(out, TITLE) or []
    check("one line per repo, in name order, with the arithmetic",
          body[:4] == [
              "    ?: 1 ÷ 2 = 50% de quebras mortas; 1 sobrevivente(s), 0 timeout, "
              "0 linha(s) sem quebra; 1 execução(ões), 3 s",
              "    r: 13 ÷ 15 = 87% de quebras mortas; 2 sobrevivente(s), 0 timeout, "
              "7 linha(s) sem quebra; 2 execução(ões), 30.33 s",
              "    s: 3 ÷ 12 = 25% de quebras mortas; 5 sobrevivente(s), 4 timeout, "
              "7 linha(s) sem quebra; 1 execução(ões), 2 s",
              "    z: sem dados (0 quebras); 0 sobrevivente(s), 0 timeout, "
              "6 linha(s) sem quebra; 1 execução(ões), 1 s"], "\n".join(body))
    check("the section explains the calculation",
          [ln for ln in body[4:] if ln] == [
              "    memória de cálculo: soma dos eventos proof_mutation (um por resultado",
              "      gravado pelo `cepa mutate`; rodar o item de novo soma de novo).",
              "      % = killed ÷ total × 100. `timeout` não é morta e fica no total.",
              "      Evento com campo numérico ausente ou inválido fica fora da conta."],
          "\n".join(body))
    check("proof_mutation is not listed as a custom event",
          section(out, "Eventos custom") is None, out)
    check("--repo keeps one repo",
          [ln.split(":")[0].strip() for ln in section(report(ledger(), "--repo", "s"), TITLE)
           if "execução" in ln] == ["s"])
    empty = section(report([{"event": "session_start", "repo": "r"}]), TITLE)
    check("no event, no data", [ln for ln in empty or [] if ln] == ["    (nenhum)"], empty)


def test_metrics_json(tmp):
    data = json.loads(report(ledger(), "--json")).get("proof_mutations", {})
    check("--json has the numbers of each repo",
          (sorted(data), data.get("r"), data.get("s"))
          == (["?", "r", "s", "z"], R, S), data)


def main():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        for t in (test_event_of_a_run, test_exact_seconds_and_timeout,
                  test_no_result_no_event, test_unwritable_ledger,
                  test_metrics_section, test_metrics_json):
            (root / t.__name__).mkdir()
            try:
                t(root / t.__name__)
            except Exception as e:  # noqa: BLE001
                check(f"{t.__name__} ran to the end", False, repr(e))
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
