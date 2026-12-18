#!/usr/bin/env python3
"""CS-6 of docs/spec/tempos-do-run.md: `cepa run times` with no target compares the
latest runs of the repo. Over a temporary repo with three records (two finished
with known numbers, the third without `run_end`) it prints one line per run with
duration, work, build and time per delivered item, marks the third `not finished`
and leaves it out of the averages; `--json` returns the same numbers.

Run with `python3 tests/test_cepa_run_times_compare.py`.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, CEPA_UNTIL  # noqa: E402


def ev(at, evento, **kw):
    return dict(quando=f"2026-12-{at}", evento=evento, **kw)


# A: 3600 s, work 1200+600+600 = 2400, build 600 + 300 (one pair build, counted
# once) = 900, three delivered -> 1200 s per item.
RUN_A = [
    ev("10T10:00:00", "run_start"),
    ev("10T10:00:00", "item_start", id="x", fila="q"),
    ev("10T10:20:00", "item_end", id="x", status="done", segundos=1200),
    ev("10T10:30:00", "verify", id="x", verde=True, segundos=600),
    ev("10T10:30:00", "item_start", id="y", fila="q"),
    ev("10T10:30:00", "item_start", id="z", fila="q"),
    ev("10T10:40:00", "item_end", id="y", status="done", segundos=600),
    ev("10T10:50:00", "item_end", id="z", status="done", segundos=600),
    ev("10T10:55:00", "verify", id="y", par="z", verde=True, segundos=300),
    ev("10T11:00:00", "run_end", entregues=3),
]
# B: 1800 s, work 600+300 = 900, build 300+100 = 400, launch 30; q is red, so one
# delivered -> 1800 s per item.
RUN_B = [
    ev("11T09:00:00", "run_start"),
    ev("11T09:00:00", "largada", segundos=30),
    ev("11T09:00:30", "item_start", id="p", fila="q"),
    ev("11T09:10:00", "item_end", id="p", status="done", segundos=600),
    ev("11T09:15:00", "verify", id="p", verde=True, segundos=300),
    ev("11T09:15:00", "item_start", id="q", fila="q"),
    ev("11T09:20:00", "item_end", id="q", status="done", segundos=300),
    ev("11T09:25:00", "verify", id="q", verde=False, segundos=100),
    ev("11T09:30:00", "run_end", entregues=1),
]
# C: no run_end; ends at its last event (600 s), nothing delivered.
RUN_C = [
    ev("12T08:00:00", "run_start"),
    ev("12T08:00:00", "item_start", id="r", fila="q"),
    ev("12T08:05:00", "item_end", id="r", status="failed", segundos=120),
    ev("12T08:10:00", "item_start", id="s", fila="q"),
]


def write(path, events):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")


def temp_repo(tmp, runs):
    root = Path(tmp) / "repo"
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    paths = {}
    for name, events in runs.items():
        paths[name] = root / ".claude" / "queues" / "q" / "until" / f"{name}.jsonl"
        write(paths[name], events)
    return root, paths


def compare(root, *extra):
    cfg = Path(root).parent / "claude-config"
    cfg.mkdir(exist_ok=True)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg))
    return subprocess.run([sys.executable, str(CEPA_UNTIL), "times",
                           "--repo", str(root), *extra], cwd=str(root),
                          capture_output=True, text=True, timeout=120, env=env)


def digest(paths):
    return {n: hashlib.sha256(p.read_bytes()).hexdigest() for n, p in paths.items()}


def line_of(out, target):
    return next((l for l in out.splitlines() if l.strip().startswith(target)), "")


def three():
    return {"2026-12-10-1000": RUN_A, "2026-12-11-0900": RUN_B, "2026-12-12-0800": RUN_C}


def test_one_line_per_run_with_the_exact_numbers_and_the_unfinished_apart():
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = temp_repo(tmp, three())
        before = digest(paths)
        p = compare(root)
        out = p.stdout
        check("sai 0", p.returncode == 0, p.stdout + p.stderr)
        a, b, c = (line_of(out, f"q/2026-12-1{d}") for d in "012")
        check("A: 1h00 total, work 40m, build 15m, 3 entregues, 20m por item",
              "(1h00)" in a and "work 40m" in a and "build 15m" in a
              and "delivered 3" in a and "per item 20m" in a, a)
        check("B: 30m total, work 15m, build 6m, 1 entregue, 30m por item",
              "(30m)" in b and "work 15m" in b and "build 6m" in b
              and "delivered 1" in b and "per item 30m" in b, b)
        check("C: termina no último evento (10m), marcado not finished",
              "(10m)" in c and "work 2m" in c and "build —" in c
              and "not finished" in c, c)
        check("C: nenhum entregue mostra — por item", "delivered 0" in c
              and "per item —" in c, c)
        check("só C é marcado not finished", out.count("not finished") >= 2
              and "not finished" not in a + b, out)
        avg = next((l for l in out.splitlines() if l.startswith("average")), "")
        # per item = (3600 + 1800) s / (3 + 1) delivered = 1350 s
        check("média só dos 2 finalizados: 45m, work 27m, build 10m, item 22m",
              "2 finished" in avg and "total 45m" in avg and "work 27m" in avg
              and "build 10m" in avg and "per item 22m" in avg, avg)
        names = re.findall(r"^  ([a-z][a-z -]*?)\s+[\d.]+ s ",
                           out.split("where the time went")[1], re.M)
        check("etapas do mais pesado ao mais leve",
              names == ["item sessions", "build", "launch"], str(names))
        check("item sessions 3300 s (61%), build 1300 s (24%)",
              re.search(r"item sessions\s+3300 s .*61%", out) is not None
              and re.search(r"build\s+1300 s .*24%", out) is not None, out)
        check("os registros ficam byte a byte iguais", digest(paths) == before)


def test_json_has_the_same_numbers():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, three())
        out = compare(root).stdout
        data = json.loads(compare(root, "--json").stdout)
        runs = {r["target"]: r for r in data["runs"]}
        check("três runs, do mais antigo ao mais novo",
              [r["target"] for r in data["runs"]] ==
              ["q/2026-12-10-1000", "q/2026-12-11-0900", "q/2026-12-12-0800"],
              str(list(runs)))
        got = [(r["seconds"], r["work"], r["build"], r["delivered"], r["per_item"],
                r["finished"]) for r in data["runs"]]
        check("números exatos",
              got == [(3600, 2400, 900, 3, 1200, True), (1800, 900, 400, 1, 1800, True),
                      (600, 120, None, 0, None, False)], str(got))
        av = data["averages"]
        check("médias exatas dos finalizados",
              (av["runs"], av["seconds"], av["work"], av["build"], av["per_item"])
              == (2, 2700, 1650, 650, 1350), str(av))
        check("etapas somadas, maior primeiro",
              [(s["stage"], s["seconds"]) for s in data["stages"]] ==
              [("item sessions", 3300), ("build", 1300), ("launch", 30)],
              str(data["stages"]))
        # the printed numbers are the JSON ones, humanised
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "rt", str(Path(CEPA_UNTIL).parent / "_run_times.py"))
        rt = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rt)
        for r in data["runs"]:
            line = line_of(out, r["target"])
            want = (f"work {rt.human_duration(r['work'])}  build "
                    f"{rt.human_duration(r['build'])}  delivered {r['delivered']}  "
                    f"per item {rt.human_duration(r['per_item'])}")
            check(f"a linha de {r['target']} imprime os números do JSON", want in line, line)


def test_last_keeps_the_latest_runs():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, three())
        data = json.loads(compare(root, "--last", "2", "--json").stdout)
        check("--last 2 fica com B e C",
              [r["target"] for r in data["runs"]] ==
              ["q/2026-12-11-0900", "q/2026-12-12-0800"], str(data["runs"]))
        check("a média passa a ser só de B", data["averages"]["runs"] == 1
              and data["averages"]["seconds"] == 1800, str(data["averages"]))
        out = compare(root, "--last", "2").stdout
        check("A não aparece", "2026-12-10-1000" not in out, out)


def test_order_is_by_run_start_not_by_file_name():
    with tempfile.TemporaryDirectory() as tmp:
        runs = {"z-late-name": RUN_A, "a-early-name": RUN_B}
        root, _ = temp_repo(tmp, runs)
        data = json.loads(compare(root, "--last", "1", "--json").stdout)
        check("o mais recente por run_start é B, não o último nome",
              [r["target"] for r in data["runs"]] == ["q/a-early-name"],
              str(data["runs"]))


def test_no_ledger_and_unreadable_ledger():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        p = compare(root)
        check("sem registro: sai 0 e diz", p.returncode == 0
              and "no runs recorded in this repo" in p.stdout, p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = temp_repo(tmp, {"ok-run": RUN_A})
        bad = paths["ok-run"].with_name("bad-run.jsonl")
        bad.write_bytes(b"\xff\xfe\x00bad\n")
        p = compare(root)
        check("ledger ilegível é pulado com aviso, sem Traceback",
              p.returncode == 0 and "skipped" in p.stderr and "Traceback" not in p.stderr
              and "q/ok-run" in p.stdout, p.stdout + p.stderr)


def _rt():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "rt", str(Path(CEPA_UNTIL).parent / "_run_times.py"))
    rt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rt)
    return rt


def test_delivered_counts_the_last_attempt_and_the_last_build():
    rt = _rt()
    st = lambda i: {"evento": "item_start", "id": i, "fila": "q"}  # noqa: E731
    end = lambda i, s: {"evento": "item_end", "id": i, "status": s}  # noqa: E731
    ver = lambda i, v, par=None: {"evento": "verify", "id": i, "verde": v,  # noqa: E731
                                  **({"par": par} if par else {})}
    check("done sem build conta como entregue",
          rt.delivered_items([st("A"), end("A", "done")]) == 1)
    check("build vermelho e depois verde: vale o último",
          rt.delivered_items([st("A"), end("A", "done"), ver("A", False),
                              st("A"), end("A", "done"), ver("A", True)]) == 1)
    check("build verde e depois vermelho: não entregue",
          rt.delivered_items([st("A"), end("A", "done"), ver("A", True),
                              ver("A", False)]) == 0)
    check("done e depois failed na última tentativa: não entregue",
          rt.delivered_items([st("A"), end("A", "done"), st("A"),
                              end("A", "failed")]) == 0)
    check("build de par verde entrega os dois",
          rt.delivered_items([st("A"), end("A", "done"), st("B"), end("B", "done"),
                              ver("B", True, par="A")]) == 2)
    check("build de par vermelho derruba os dois",
          rt.delivered_items([st("A"), end("A", "done"), st("B"), end("B", "done"),
                              ver("B", False, par="A")]) == 0)


def test_order_mixes_stamps_with_and_without_offset():
    rt = _rt()
    naive = [{"evento": "run_start", "quando": "2026-12-10T10:00:00"}]
    aware = [{"evento": "run_start", "quando": "2026-12-11T10:00:00+00:00"}]
    try:
        out = rt.compare([("q/b", aware), ("q/a", naive)])
        check("um horário com fuso não derruba a ordenação",
              [r["target"] for r in out["runs"]] == ["q/a", "q/b"], str(out["runs"]))
    except TypeError as e:
        check("um horário com fuso não derruba a ordenação", False, repr(e))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
