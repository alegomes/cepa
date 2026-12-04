#!/usr/bin/env python3
"""CS-9 of docs/spec/filas-fechadas-saem-da-vista.md: the Epic keeps seeing the
closed cycle after the cycle's queue is archived.

Red test declared in the spec: `docs/epics/x.md` has two cycles and the closed
queue `x-c1` sits in `.claude/queues/_archive/x-c1/queue.yaml`; `cepa-queue
epics` shows cycle 1 as closed with the item count (it used to say "sem fila").

Also covered: `--json` (state `fechado`, counts, `arquivada: true`), `--brief`,
cycle 2 still "sem fila" with the next-cycle hint naming cycle 2, a live queue
of the same name wins over the archived one, and an unreadable archived file
gets the stderr warning a live one gets.

Run: python3 tests/test_epic_where_archived.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _isolated_telemetry import isolate  # noqa: E402

isolate()

CEPA_PLAN = Path(__file__).resolve().parent.parent / "common" / "bin" / "cepa-queue"
FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        FAILURES.append(name)


class TmpRepo:
    def __enter__(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "repo"
        self.path.mkdir()
        subprocess.run(["git", "init", "-q", "."], cwd=self.path, check=True)
        return self

    def __exit__(self, *a):
        self.tmp.cleanup()

    def epic(self, name, text):
        d = self.path / "docs" / "epics"
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.md").write_text(text, encoding="utf-8")


def item(ident, status):
    return {"id": ident, "title": f"peça {ident}", "why": "x", "status": status,
            "blocked_by": [], "human_pending": None}


def epics(repo_path, *args):
    return subprocess.run([sys.executable, str(CEPA_PLAN), "epics", "--repo",
                           str(repo_path), *args],
                          capture_output=True, text=True, timeout=60)

EPIC_X = """# Epic: Exemplo X

**Status:** ready · **Aberto em:** 2026-10-01

## Value ladder

| Cycle | Script | Effect on screen | Effect in backend | What it crosses |
|---|---|---|---|---|
| 1. A | o dono vê A | tela A | api A | Peça A. |
| 2. B | o dono vê B | tela B | api B | Peça B. |
"""


def put(repo, name, items, archived):
    d = repo.path / ".claude" / "queues" / (("_archive/" + name) if archived else name)
    d.mkdir(parents=True, exist_ok=True)
    plan = {"schema_version": 2, "mode": "single-track", "queue": name,
            "source": "x", "items": items}
    (d / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                  encoding="utf-8")
    return d / "queue.yaml"


def closed_items():
    return [item("A-1", "done"), item("A-2", "done"), item("A-3", "dropped")]


def test_archived_cycle_is_closed():
    with TmpRepo() as r:
        r.epic("x", EPIC_X)
        put(r, "x-c1", closed_items(), archived=True)
        p = epics(r.path)
        check("text: rc 0", p.returncode == 0, p.stderr)
        check("text: ciclo 1 fechado com contagem e marca de arquivada",
              "ciclo 1 A: fechado — fila x-c1 (arquivada), 2/3 done" in p.stdout,
              p.stdout)
        check("text: ciclo 2 sem fila",
              "ciclo 2 B: sem fila" in p.stdout, p.stdout)
        check("text: dica de próximo ciclo cita o 2, não o 1",
              "próximo ciclo sem fila: 2 B" in p.stdout, p.stdout)
        j = json.loads(epics(r.path, "--json").stdout)["epics"][0]
        cy = {c["number"]: c for c in j["cycles"]}
        check("json: ciclo 1 fechado", cy[1]["state"] == "fechado", str(cy[1]))
        q = cy[1]["queues"][0]
        check("json: fila, contagens e arquivada true",
              q["queue"] == "x-c1" and q["counts"]["done"] == 2
              and q["counts"]["dropped"] == 1 and q["arquivada"] is True, str(q))
        check("json: ciclo 2 sem fila", cy[2]["state"] == "sem-fila", str(cy[2]))
        check("json: missing só cita o ciclo 2",
              len(j["missing"]) == 1 and "ciclo 2" in j["missing"][0],
              str(j["missing"]))
        b = epics(r.path, "--brief").stdout
        check("brief: ciclo 1 fechado (2/3) e ciclo 2 sem fila",
              "ciclo 1 A fechado (2/3)" in b and "ciclo 2 sem fila" in b, b)


def test_live_wins_over_archived():
    with TmpRepo() as r:
        r.epic("x", EPIC_X)
        put(r, "x-c1", closed_items(), archived=True)
        put(r, "x-c1", [item("A-1", "done"), item("A-2", "pending")],
            archived=False)
        j = json.loads(epics(r.path, "--json").stdout)["epics"][0]
        c1 = j["cycles"][0]
        check("viva ganha: ciclo 1 em andamento, uma fila só, não arquivada",
              c1["state"] == "em-andamento" and len(c1["queues"]) == 1
              and c1["queues"][0]["arquivada"] is False, str(c1))


def test_unreadable_archived_warns():
    with TmpRepo() as r:
        r.epic("x", EPIC_X)
        f = put(r, "x-c1", closed_items(), archived=True)
        f.write_text("items: [unclosed\n  - : :", encoding="utf-8")
        p = epics(r.path)
        check("ilegível: rc 0 e aviso no stderr", p.returncode == 0
              and p.stderr.strip() != "" and "sem fila" in p.stderr, p.stderr)
        check("ilegível: ciclo 1 sem fila", "ciclo 1 A: sem fila" in p.stdout,
              p.stdout)


def test_live_closed_has_no_archived_mark():
    with TmpRepo() as r:
        r.epic("x", EPIC_X)
        put(r, "x-c1", closed_items(), archived=True)
        put(r, "x-c2", closed_items(), archived=False)
        p = epics(r.path)
        check("viva fechada: rc 0", p.returncode == 0, p.stderr)
        check("viva fechada: ciclo 2 sem a marca de arquivada",
              "ciclo 2 B: fechado — fila x-c2, 2/3 done\n" in p.stdout, p.stdout)
        check("viva fechada: ciclo 1 arquivado segue com a marca",
              "ciclo 1 A: fechado — fila x-c1 (arquivada), 2/3 done" in p.stdout,
              p.stdout)
        j = json.loads(epics(r.path, "--json").stdout)["epics"][0]
        cy = {c["number"]: c for c in j["cycles"]}
        check("viva fechada: json arquivada false no ciclo 2, true no 1",
              cy[2]["queues"][0]["arquivada"] is False
              and cy[1]["queues"][0]["arquivada"] is True, str(cy))


def test_archive_junk_is_ignored():
    with TmpRepo() as r:
        r.epic("x", EPIC_X)
        put(r, "x-c1", closed_items(), archived=True)
        clean = epics(r.path)
        clean_json = epics(r.path, "--json").stdout
        arch = r.path / ".claude" / "queues" / "_archive"
        (arch / "lixo").mkdir()
        (arch / "solto.txt").write_text("nada", encoding="utf-8")
        p = epics(r.path)
        check("lixo no _archive: rc 0 e stderr vazio",
              p.returncode == 0 and p.stderr == "", p.stderr)
        check("lixo no _archive: mesma saída de texto e json",
              p.stdout == clean.stdout and p.stdout != ""
              and epics(r.path, "--json").stdout == clean_json, p.stdout)


for fn in (test_archived_cycle_is_closed, test_live_wins_over_archived,
           test_unreadable_archived_warns, test_live_closed_has_no_archived_mark,
           test_archive_junk_is_ignored):
    print(fn.__name__)
    fn()

if FAILURES:
    print(f"\n{len(FAILURES)} falha(s): {', '.join(FAILURES)}")
    sys.exit(1)
print("\ntudo certo")
