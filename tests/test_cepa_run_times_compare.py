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


def _exact_line(out, prefix):
    return next((l for l in out.splitlines() if l.startswith(prefix)), "")


def test_last_below_one_is_refused_and_zero_is_all_in_the_function():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, three())
        for bad in ("0", "-1"):
            p = compare(root, "--last", bad)
            check(f"--last {bad} sai 2 e explica", p.returncode == 2
                  and "--last must be 1 or more" in p.stderr and p.stdout == "",
                  p.stdout + p.stderr)
    rt = _rt()
    runs = [("q/a", RUN_A), ("q/b", RUN_B), ("q/c", RUN_C)]
    check("compare(last=0) devolve todos os runs",
          [r["target"] for r in rt.compare(runs, last=0)["runs"]] == ["q/a", "q/b", "q/c"])
    check("compare(last=1) devolve só o mais novo",
          [r["target"] for r in rt.compare(runs, last=1)["runs"]] == ["q/c"])


def test_all_unfinished_says_there_is_nothing_to_average():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, {"2026-12-12-0800": RUN_C})
        p = compare(root)
        check("sem run finalizado: linha dedicada, sem média nem etapas",
              p.returncode == 0 and "average: no finished run to average" in p.stdout
              and "where the time went" not in p.stdout, p.stdout + p.stderr)
        data = json.loads(compare(root, "--json").stdout)
        check("JSON: averages é null", data["averages"] is None, str(data))


def test_stage_lines_count_alignment_and_header():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, three())
        out = compare(root).stdout
        # A: 3 item_end + 2 verify; B: 2 item_end + 2 verify + 1 largada
        check("contagem de eventos somada entre os runs (x5, x4, x1)",
              re.search(r"item sessions .* x5$", _exact_line(out, "  item sessions"))
              and re.search(r" x4$", _exact_line(out, "  build"))
              and re.search(r" x1$", _exact_line(out, "  launch")), out)
        launch = _exact_line(out, "  launch")
        check("etapa alinhada: nome em 22 colunas, segundos à direita em 8",
              launch.startswith(f"  {'launch':<22} {'30':>8} s  "), repr(launch))
        out2 = compare(root, "--last", "2").stdout
        check("o cabeçalho conta os runs mostrados (2), não os lidos (3)",
              "the 2 latest run(s) of this repo" in out2, out2)
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, {"2026-12-10-1000": RUN_A,
                                   "2026-12-11-0900-with-a-long-name": RUN_B})
        out = compare(root).stdout
        short = _exact_line(out, "  q/2026-12-10-1000")
        long_ = _exact_line(out, "  q/2026-12-11-0900-with-a-long-name")
        width = len("q/2026-12-11-0900-with-a-long-name")
        check("alvo curto é preenchido até a largura do mais longo",
              short.startswith("  " + "q/2026-12-10-1000".ljust(width) + "  10:00")
              and long_.startswith("  q/2026-12-11-0900-with-a-long-name  "),
              repr(short) + repr(long_))


def test_stage_seconds_never_in_e_notation():
    big = [ev("10T10:00:00", "run_start"),
           ev("10T10:00:00", "item_start", id="x", fila="q"),
           ev("10T10:10:00", "item_end", id="x", status="done", segundos=600),
           ev("10T10:20:00", "verify", id="x", verde=True, segundos=1234567.5),
           ev("10T11:00:00", "run_end", entregues=1)]
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, {"2026-12-10-1000": big})
        out = compare(root).stdout
        check("segundos da etapa em notação fixa (1234567.5 s)",
              re.search(r"build\s+1234567\.5 s", out) is not None
              and "e+" not in out, out)
    with tempfile.TemporaryDirectory() as tmp:
        big[3]["segundos"] = 2000000
        root, _ = temp_repo(tmp, {"2026-12-10-1000": big})
        out = compare(root).stdout
        check("2000000 s sem expoente", re.search(r"build\s+2000000 s", out) is not None, out)


def test_span_origin_falls_back_to_the_first_item_start():
    rt = _rt()
    nostart = [ev("10T23:00:00", "item_start", id="x", fila="q"),
               ev("11T01:00:00", "item_end", id="x", status="done", segundos=60)]
    row = rt.compare([("q/n", nostart)])["runs"][0]
    check("sem run_start, o dia do fim aparece em relação ao início do item",
          "11/12 01:00" in row["span"], row["span"])


def test_ledger_layouts_legacy_all_label_and_first_wins():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        write(root / ".claude" / "programs" / "old" / "until" / "2026-12-10-1000.jsonl", RUN_A)
        write(root / ".claude" / "queues" / "_all" / "until" / "2026-12-11-0900.jsonl", RUN_B)
        # same <queue>/<run> in both layouts: the legacy one wins
        write(root / ".claude" / "programs" / "dup" / "until" / "2026-12-12-0800.jsonl", RUN_A)
        write(root / ".claude" / "queues" / "dup" / "until" / "2026-12-12-0800.jsonl", RUN_B)
        data = json.loads(compare(root, "--json").stdout)
        by = {r["target"]: r for r in data["runs"]}
        check("legado lido, _all rotulado all/<run>, duplicata resolvida pelo legado",
              sorted(by) == ["all/2026-12-11-0900", "dup/2026-12-12-0800",
                             "old/2026-12-10-1000"], str(sorted(by)))
        check("duplicata: vale o primeiro (legado, 3600 s), não o último",
              by.get("dup/2026-12-12-0800", {}).get("seconds") == 3600, str(by))


def test_reads_the_main_repo_from_a_linked_worktree():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, three())
        g = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]
        subprocess.run(g + ["-C", str(root), "commit", "-q", "--allow-empty", "-m", "i"],
                       check=True, capture_output=True)
        wt = Path(tmp) / "wt"
        subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", str(wt)],
                       check=True, capture_output=True)
        p = compare(wt)
        check("do worktree vinculado enxerga os runs do repo principal",
              p.returncode == 0 and "q/2026-12-10-1000" in p.stdout
              and "no runs recorded" not in p.stdout, p.stdout + p.stderr)


def test_run_order_key_fallbacks():
    rt = _rt()
    names = lambda runs: [r["target"] for r in rt.compare(runs, last=0)["runs"]]  # noqa: E731
    rs = lambda d: {"evento": "run_start", "quando": f"2026-12-{d}"}  # noqa: E731
    other = lambda d: {"evento": "largada", "quando": f"2026-12-{d}"}  # noqa: E731
    # O1: run_start wins over an earlier first event
    x = [other("01T00:00:00"), rs("20T00:00:00")]
    y = [rs("10T00:00:00")]
    check("run_start vale mais que o primeiro evento", names([("q/x", x), ("q/y", y)])
          == ["q/y", "q/x"], str(names([("q/x", x), ("q/y", y)])))
    # O2: no run_start, the first event with a time is used
    p, q, r = [other("05T00:00:00")], [rs("03T00:00:00")], [rs("07T00:00:00")]
    got = names([("q/p", p), ("q/q", q), ("q/r", r)])
    check("sem run_start usa o primeiro evento datado", got == ["q/q", "q/p", "q/r"], str(got))
    # O4: no time at all sorts before every dated run
    got = names([("q/dated", [rs("01T00:00:00")]), ("q/z-undated", [])])
    check("run sem horário vem antes dos datados", got == ["q/z-undated", "q/dated"], str(got))
    # O5: the name breaks ties
    got = names([("q/b", []), ("q/a", [])])
    check("empate desfeito pelo nome", got == ["q/a", "q/b"], str(got))
    got = names([("q/b", [rs("01T00:00:00")]), ("q/a", [rs("01T00:00:00")])])
    check("mesmo horário: desempate pelo nome", got == ["q/a", "q/b"], str(got))
    key = rt.run_order_key([], "n")
    check("run_order_key sem horário: (False, datetime.min, nome)",
          key == (False, rt.datetime.min, "n"), str(key))


def test_delivered_par_only_and_same_id_in_two_queues():
    rt = _rt()
    st = lambda i, f="q": {"evento": "item_start", "id": i, "fila": f}  # noqa: E731
    end = lambda i, s="done": {"evento": "item_end", "id": i, "status": s}  # noqa: E731
    check("verify que nomeia o item só por par e vermelho derruba",
          rt.delivered_items([st("A"), end("A"), {"evento": "verify", "par": "A",
                                                    "verde": False}]) == 0)
    check("verify só com par e verde mantém",
          rt.delivered_items([st("A"), end("A"), {"evento": "verify", "par": "A",
                                                    "verde": True}]) == 1)
    check("mesmo id em duas filas conta duas vezes",
          rt.delivered_items([st("x", "q1"), end("x"), st("x", "q2"), end("x")]) == 2)
    check("build vermelho derruba só o item da fila que ele conferiu",
          rt.delivered_items([st("x", "q1"), end("x"), st("x", "q2"), end("x"),
                              {"evento": "verify", "id": "x", "verde": False}]) == 1)


def test_delivered_drops_the_item_recorded_as_never_built():
    rt = _rt()
    st = lambda i: {"evento": "item_start", "id": i, "fila": "q"}  # noqa: E731
    end = lambda i: {"evento": "item_end", "id": i, "status": "done"}  # noqa: E731
    unchecked = {"evento": "verify_adiado_sem_conferir", "id": "A",
                 "motivo": "verify-vermelho"}
    events = [st("A"), end("A"), st("B"), end("B"), unchecked]
    check("item sem o build adiado não conta como entregue",
          rt.delivered_items(events) == 1, str(rt.delivered_items(events)))
    later = events + [{"evento": "verify", "id": "A", "verde": True}]
    check("um verify verde depois o entrega de novo",
          rt.delivered_items(later) == 2, str(rt.delivered_items(later)))


def test_delivered_uses_the_queue_of_the_never_built_event():
    rt = _rt()
    st = lambda i, f: {"evento": "item_start", "id": i, **({"fila": f} if f else {})}  # noqa: E731
    end = lambda i: {"evento": "item_end", "id": i, "status": "done"}  # noqa: E731
    off = lambda f: {"evento": "verify_adiado_sem_conferir", "id": "x",  # noqa: E731
                     **({"fila": f} if f else {})}
    two = [st("x", "q1"), end("x"), st("x", "q2"), end("x")]
    got = rt.delivered_items(two + [off("q1"), off("q2")])
    check("mesmo id em duas filas, os dois sem build: 0", got == 0, str(got))
    got = rt._delivered_keys(two + [off("q1")])
    check("só o da primeira fila sem build: o da outra conta",
          got == {("q2", "x")}, str(got))
    got = rt._delivered_keys(two + [off(None)])
    check("registro antigo sem fila: vale o último item_start do id",
          got == {("q1", "x")}, str(got))
    got = rt.delivered_items([st("x", None), end("x"), off(None)])
    check("run de uma fila só, sem fila em nenhum evento: 0", got == 0, str(got))


def test_clean_mean_and_pooled_edge_cases():
    rt = _rt()
    check("_clean(5.0) é o inteiro 5", type(rt._clean(5.0)) is int and rt._clean(5.0) == 5)
    check("_clean(1.23) arredonda para 1.2", rt._clean(1.23) == 1.2
          and type(rt._clean(1.23)) is float)
    check("_clean mantém int e None", rt._clean(7) == 7 and type(rt._clean(7)) is int
          and rt._clean(None) is None)
    check("_mean ignora None (não conta como zero)", rt._mean([None, 10, 20]) == 15)
    check("_mean sem valores é None", rt._mean([None]) is None and rt._mean([]) is None)
    check("_mean devolve inteiro quando exato", type(rt._mean([1.5, 2.5])) is int
          and rt._mean([1.5, 2.5]) == 2)
    rows = [{"seconds": 100, "delivered": 2}, {"seconds": None, "delivered": 5}]
    check("pooled: entregas de run sem segundos não entram no divisor",
          rt._pooled_per_item(rows) == 50, str(rt._pooled_per_item(rows)))
    check("pooled: nada entregue é None, não 0",
          rt._pooled_per_item([{"seconds": 100, "delivered": 0}]) is None
          and rt._pooled_per_item([]) is None)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
