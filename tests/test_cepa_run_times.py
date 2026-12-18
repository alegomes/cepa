#!/usr/bin/env python3
"""CS-5 of docs/spec/tempos-do-run.md: `cepa run times <queue>/<run>` details where
the time of a run went, from its ledger alone (so it reads old runs too). Over a
copy of the tracked record of run-termina-em-done-no-herdr/2026-12-14-1050 it
prints the 15h07 run (54426 s), 31309 s of build (58%), 23049 s of item sessions
(42%), the stages largest first, and the record stays byte-identical.

Run with `python3 tests/test_cepa_run_times.py`.
"""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, CEPA_UNTIL, REPO  # noqa: E402

QUEUE, RUN = "run-termina-em-done-no-herdr", "2026-12-14-1050"
TRACKED = REPO / ".claude" / "queues" / QUEUE / "until" / f"{RUN}.jsonl"


def temp_repo(tmp, lines=None, queue=QUEUE, run=RUN):
    """A git repo with the record (a copy of the tracked one, or `lines`)."""
    root = Path(tmp) / "repo"
    d = root / ".claude" / "queues" / queue / "until"
    d.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    path = d / f"{run}.jsonl"
    if lines is None:
        shutil.copyfile(TRACKED, path)
    else:
        path.write_text("".join(json.dumps(l) + "\n" for l in lines), encoding="utf-8")
    return root, path


def times(root, target, *extra, cmd="times", cfg=None):
    if cfg is None:
        cfg = Path(root).parent / "claude-config"
        cfg.mkdir(exist_ok=True)  # empty: no transcript, agents read as missing
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg))
    return subprocess.run([sys.executable, str(CEPA_UNTIL), cmd, target,
                           "--repo", str(root), *extra],
                          cwd=str(root), capture_output=True, text=True,
                          timeout=120, env=env)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def test_old_run_breakdown_has_the_run_build_and_item_sessions_largest_first():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = temp_repo(tmp)
        before = sha(path)
        p = times(root, f"{QUEUE}/{RUN}")
        out = p.stdout
        check("sai 0", p.returncode == 0, p.stdout + p.stderr)
        check("o run de 15h07 e 54426 s", "15h07" in out and "54426 s" in out, out)
        check("build: 31309 s, 58%",
              re.search(r"build\s+31309 s .*58%", out) is not None, out)
        check("item sessions: 23049 s, 42%",
              re.search(r"item sessions\s+23049 s .*42%", out) is not None, out)
        check("a linha de build vem antes da de item sessions",
              0 <= out.find("\n  build ") < out.find("\n  item sessions"), out)
        secs = [float(m) for m in re.findall(r"^  [a-z][a-z -]*?\s+([\d.]+) s ",
                                             out.split("items:")[0], re.M)]
        check("as etapas estão em ordem decrescente de segundos",
              len(secs) >= 5 and secs == sorted(secs, reverse=True), str(secs))
        for stage, val in (("launch", "118.3"), ("hooks reinstall", "54"),
                           ("pre-read", "14.7")):
            check(f"etapa {stage} com {val} s", f"{stage}" in out and f"{val} s" in out, out)
        check("o pouso (depois do run_end) fica fora das etapas",
              "landing install" in out.split("after the run")[1]
              and "landing install" not in out.split("after the run")[0], out)
        check("etapa ausente não é impressa", "quota wait" not in out
              and "network wait" not in out, out)
        check("sem transcrição, agentes ausentes", "agents: —" in out, out)
        check("o registro continua idêntico byte a byte", sha(path) == before)


def test_json_has_the_same_numbers():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = temp_repo(tmp)
        p = times(root, f"{QUEUE}/{RUN}", "--json")
        try:
            data = json.loads(p.stdout)
        except ValueError:
            data = {}
        check("--json é JSON válido", bool(data), p.stdout + p.stderr)
        by = {r["stage"]: r for r in data.get("stages", [])}
        check("run: 54426 s, terminado",
              data.get("run", {}).get("seconds") == 54426
              and data["run"]["finished"] is True, str(data.get("run")))
        check("build 31309 (58%)", by.get("build", {}).get("seconds") == 31309
              and by["build"]["percent"] == 58, str(by.get("build")))
        check("item sessions 23049 (42%)",
              by.get("item sessions", {}).get("seconds") == 23049
              and by["item sessions"]["percent"] == 42, str(by.get("item sessions")))
        order = [r["seconds"] for r in data.get("stages", [])]
        check("etapas em ordem decrescente", order == sorted(order, reverse=True), str(order))
        check("pouso em after_run", [r["stage"] for r in data.get("after_run", [])]
              == ["landing install"], str(data.get("after_run")))


def test_run_without_run_end_is_marked_not_finished():
    lines = [
        {"evento": "run_start", "fila": "q", "quando": "2026-12-14T10:00:00"},
        {"evento": "item_start", "fila": "q", "id": "A", "quando": "2026-12-14T10:00:01"},
        {"evento": "item_end", "id": "A", "segundos": 600, "quando": "2026-12-14T10:10:00"},
        {"evento": "verify", "id": "A", "segundos": 300, "quando": "2026-12-14T10:15:00"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, lines, queue="q", run="r1")
        p = times(root, "q/r1")
        check("sai 0", p.returncode == 0, p.stdout + p.stderr)
        check("marcado not finished, terminando no último evento",
              "not finished" in p.stdout and "(15m)" in p.stdout, p.stdout)
        data = json.loads(times(root, "q/r1", "--json").stdout)
        check("--json: finished false, 900 s", data["run"]["finished"] is False
              and data["run"]["seconds"] == 900, str(data["run"]))


def test_waits_are_their_own_stage():
    lines = [
        {"evento": "run_start", "fila": "q", "quando": "2026-12-14T10:00:00"},
        {"evento": "pausa_de_cota", "quando": "2026-12-14T10:00:10",
         "acorda": "2026-12-14T10:30:10"},
        {"evento": "rede_voltou", "id": "A", "segundos": 120, "quando": "2026-12-14T10:32:00"},
        {"evento": "run_end", "quando": "2026-12-14T11:00:00"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, lines, queue="q", run="r2")
        data = json.loads(times(root, "q/r2", "--json").stdout)
        by = {r["stage"]: r["seconds"] for r in data["stages"]}
        check("quota wait = acorda - quando", by.get("quota wait") == 1800, str(by))
        check("network wait = segundos", by.get("network wait") == 120, str(by))
        check("o resto aparece como unmeasured", data["unmeasured"] == 3600 - 1920,
              str(data["unmeasured"]))


def test_item_end_with_agentes_shows_them():
    lines = [
        {"evento": "run_start", "fila": "q", "quando": "2026-12-14T10:00:00"},
        {"evento": "item_start", "fila": "q", "id": "A", "quando": "2026-12-14T10:00:01"},
        {"evento": "item_end", "id": "A", "segundos": 600, "quando": "2026-12-14T10:10:00",
         "agentes": [{"nome": "main", "inicio": "a", "fim": "b", "segundos": 600},
                     {"nome": "qa", "inicio": "a", "fim": "b", "segundos": 240}],
         "agentes_seg": 600},
        {"evento": "run_end", "quando": "2026-12-14T10:20:00"},
    ]
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, lines, queue="q", run="r3")
        out = times(root, "q/r3").stdout
        check("os agentes do item_end aparecem", "main 10m" in out and "qa 4m" in out
              and "union 10m" in out, out)


def test_bad_target_and_unknown_run_exit_2():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp)
        p = times(root, "sem-barra")
        check("alvo que não é fila/run sai 2", p.returncode == 2, p.stdout + p.stderr)
        p = times(root, f"{QUEUE}/1999-01-01-0000")
        check("run inexistente sai 2 e diz que não existe",
              p.returncode == 2 and "there is no run" in p.stderr, p.stderr)
        p = subprocess.run([sys.executable, str(CEPA_UNTIL), "times", "--repo", str(root)],
                           capture_output=True, text=True, timeout=60)
        check("sem alvo sai 2", p.returncode == 2 and "<queue>/<run>" in p.stderr, p.stderr)


def test_unreadable_ledger_and_path_escaping_targets_exit_2_without_traceback():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = temp_repo(tmp)
        path.write_bytes(b"\xff\xfe\n")
        p = times(root, f"{QUEUE}/{RUN}")
        check("ledger com bytes inválidos sai 2", p.returncode == 2, p.stdout + p.stderr)
        check("...dizendo could not read, sem traceback",
              "could not read" in p.stderr and "Traceback" not in p.stderr, p.stderr)
        for bad in (f"../{RUN}", f"{QUEUE}/..", f"{QUEUE}/../x", "/x", f"{QUEUE}/",
                    f"{QUEUE}/a/b"):
            p = times(root, bad)
            check(f"alvo {bad!r} sai 2", p.returncode == 2
                  and "<queue>/<run>" in p.stderr, p.stdout + p.stderr)


def one_item_lines(item_end_extra=None):
    end = {"evento": "item_end", "id": "A", "segundos": 600,
           "quando": "2026-12-14T10:10:00"}
    end.update(item_end_extra or {})
    return [
        {"evento": "run_start", "fila": "q", "quando": "2026-12-14T10:00:00"},
        {"evento": "item_start", "fila": "q", "id": "A", "quando": "2026-12-14T10:00:01"},
        end,
        {"evento": "verify", "id": "A", "segundos": 300, "quando": "2026-12-14T10:15:00"},
        {"evento": "run_end", "quando": "2026-12-14T10:20:00"},
    ]


def test_item_line_keeps_work_and_build_apart():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp, one_item_lines(), queue="q", run="r4")
        out = times(root, "q/r4").stdout
        check("na tela: work 10m e build 5m",
              re.search(r"q/A .*work 10m\s+build 5m", out) is not None, out)
        item = json.loads(times(root, "q/r4", "--json").stdout)["items"][0]
        check("no --json: work 600 e build 300",
              item["work"] == 600 and item["build"] == 300, str(item))


def test_tempos_alias_prints_the_same_output():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = temp_repo(tmp)
        a = times(root, f"{QUEUE}/{RUN}")
        b = times(root, f"{QUEUE}/{RUN}", cmd="tempos")
        check("tempos sai 0 com a mesma saída",
              b.returncode == 0 and b.stdout == a.stdout and "54426 s" in b.stdout,
              b.stdout + b.stderr)


def test_agents_come_from_the_transcript_when_item_end_has_only_session_id():
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Path(tmp) / "cfg"
        proj = cfg / "projects" / "-slug"
        sub = proj / "sid-9" / "subagents"
        sub.mkdir(parents=True)
        (proj / "sid-9.jsonl").write_text("".join(
            json.dumps({"timestamp": t}) + "\n" for t in
            ("2026-12-14T13:00:00.000Z", "2026-12-14T13:05:00.000Z")), encoding="utf-8")
        (sub / "agent-a.jsonl").write_text("".join(
            json.dumps({"timestamp": t}) + "\n" for t in
            ("2026-12-14T13:01:00.000Z", "2026-12-14T13:03:00.000Z")), encoding="utf-8")
        (sub / "agent-a.meta.json").write_text(json.dumps({"agentType": "qa"}),
                                               encoding="utf-8")
        root, _ = temp_repo(tmp, one_item_lines({"session_id": "sid-9"}),
                            queue="q", run="r5")
        out = times(root, "q/r5", cfg=cfg).stdout
        check("main 5m e qa 2m vêm da transcrição",
              "main 5m" in out and "qa 2m" in out and "union 5m" in out, out)


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
