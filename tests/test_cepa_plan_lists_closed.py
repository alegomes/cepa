#!/usr/bin/env python3
"""CS-4 of docs/spec/filas-fechadas-saem-da-vista.md: the lists separate the
open queues, the closed ones waiting for the archive, and the archived ones.

Red test declared in the spec: queues `aberta-1` and `aberta-2` (`pending`
items), `recente` (closed, last commit 6 days ago) and `velha` (already in
`_archive`). `cepa-queue status` with no name lists `aberta-1` and `aberta-2`,
then one line "fechadas, aguardando arquivo: recente", and never cites `velha`.
`cepa-queue ready` prints the blocks of `aberta-1` and `aberta-2`, the same
single line, and no block "fila fechada: tudo concluído ou descartado".

Also covered: with one open queue `status` with no name opens it (the spec's
"Decided without asking"); a closed queue that still has a task waiting on the
owner is NOT in the single line (it stays an actionable block); `--json` keeps
every queue under `filas` and only adds fields.

Run: python3 tests/test_cepa_plan_lists_closed.py
"""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_plan_archive as base  # fixture helpers: git, cli, write_queue

check = base.check
FAILURES = base.FAILURES


def build(tmp, opens=("aberta-1", "aberta-2")):
    root = base.new_repo(tmp)
    for n in opens:
        base.write_queue(root, n, ["pending"])
        base.commit(root, n, base.days_ago(1), f".claude/queues/{n}")
    base.write_queue(root, "recente", ["done", "dropped"])
    base.commit(root, "recente", base.days_ago(6), ".claude/queues/recente")
    base.write_queue(root, "velha", ["done"])
    base.commit(root, "velha", base.days_ago(20), ".claude/queues/velha")
    base.cli(root, "archive")
    assert (base.archived(root, "velha") / "queue.yaml").is_file()
    return root


def test_declared_red_test():
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp)
        p = base.cli(root, "status")
        text = p.stdout + p.stderr
        check("status: aberta-1 and aberta-2 listed",
              "aberta-1" in text and "aberta-2" in text, text)
        check("status: the single closed line",
              "fechadas, aguardando arquivo: recente" in text, text)
        check("status: velha is not cited", "velha" not in text, text)
        lines = text.splitlines()
        check("status: closed line comes after the open names",
              any(l.startswith("fechadas, aguardando arquivo") for l in lines)
              and max(i for i, l in enumerate(lines) if "aberta-" in l)
              < next(i for i, l in enumerate(lines)
                     if l.startswith("fechadas, aguardando arquivo")), text)
        check("status: recente is not mixed in the open names",
              "recente" not in text.replace(
                  "fechadas, aguardando arquivo: recente", ""), text)

        p = base.cli(root, "ready")
        check("ready exits 0", p.returncode == 0, p.stderr)
        out = p.stdout
        check("ready: blocks of aberta-1 and aberta-2",
              "fila aberta-1 " in out and "fila aberta-2 " in out, out)
        check("ready: the same single line",
              out.count("fechadas, aguardando arquivo: recente") == 1, out)
        check("ready: no block for recente", "fila recente " not in out, out)
        check("ready: no 'tudo concluído ou descartado'",
              "tudo concluído ou descartado" not in out, out)
        check("ready: velha is not cited", "velha" not in out, out)
        check("ready: header counts the open queues only",
              "· 2 filas ·" in out.splitlines()[0], out)

        p = base.cli(root, "ready", "--json")
        data = json.loads(p.stdout)
        check("ready --json: filas still has every listed queue",
              {q["queue"] for q in data["filas"]}
              == {"aberta-1", "aberta-2", "recente"}, p.stdout)
        check("ready --json: new field names the closed ones",
              data.get("fechadas_aguardando_arquivo") == ["recente"], p.stdout)


def test_single_open_queue_opens_directly():
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp, opens=("so-uma",))
        p = base.cli(root, "status")
        check("one open queue: status exits 0", p.returncode == 0,
              p.stdout + p.stderr)
        check("one open queue: shows its items", "so-uma-0" in p.stdout,
              p.stdout)
        check("one open queue: not the closed one",
              "recente-0" not in p.stdout, p.stdout)


def test_closed_with_task_for_the_owner_stays_a_block():
    with tempfile.TemporaryDirectory() as tmp:
        root = build(tmp)
        base.write_queue(root, "sobra", ["done"])
        qf = base.queue_dir(root, "sobra") / "queue.yaml"
        import yaml
        plan = yaml.safe_load(qf.read_text(encoding="utf-8"))
        plan["items"][0]["human_pending"] = "Rotacionar o segredo"
        qf.write_text(yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
        p = base.cli(root, "ready")
        check("owner task: block kept",
              "fila sobra " in p.stdout and "fila fechada, 1 tarefa espera você"
              in p.stdout, p.stdout)
        check("owner task: not in the closed line",
              "fechadas, aguardando arquivo: recente\n" in p.stdout + "\n"
              and "fila sobra " in p.stdout, p.stdout)
        p = base.cli(root, "status")
        check("owner task: status counts it among the open",
              "sobra" in p.stderr.split("fechadas, aguardando")[0], p.stderr)


def main():
    for t in (test_declared_red_test, test_single_open_queue_opens_directly,
              test_closed_with_task_for_the_owner_stays_a_block):
        print(t.__name__)
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} failed: {FAILURES}")
        return 1
    print("\nall ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
