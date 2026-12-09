#!/usr/bin/env python3
"""CS-2 of docs/spec/blocos-de-fila.md: `cepa run <queue> --block A` runs only the
items of block A, in queue order, and stops when A has no runnable item.

Against the real CLI (`cepa run` through the launcher and `cepa-queue batch`), in
a temporary git repo with a queue of blocks A (2 ready items) and B (1 ready
item) and a fake `claude` that closes the first runnable item of block A in its
queue (so the fake does not decide what the run does: the run's own choice of
item is what is measured).

Before `--block` existed the run exited 2: unknown argument.

Run with `python3 tests/test_cepa_run_block.py`.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
import test_cepa_until_all as allt  # noqa: E402

check = base.check
FAILURES = base.FAILURES

BLOCKS = [{"id": "A", "name": "primeiro", "objective": "fazer o A"},
          {"id": "B", "name": "segundo", "objective": "fazer o B"}]

# Like allt.DONE_IN_ITS_QUEUE, but the fake asks `cepa-queue batch` for the
# items of block A only: it closes what the queue hands it, never B by accident.
DONE_IN_BLOCK_A = allt.DONE_IN_ITS_QUEUE.replace(
    "'--max', '1', '--json']", "'--max', '1', '--json', '--block', 'A']")


def _repo(tmp, layout):
    """`layout`: list of (item id, block or None), in queue order."""
    items = []
    for ident, block in layout:
        it = base.item(ident)
        if block:
            it["block"] = block
        items.append(it)
    root, paths = allt._repo(tmp, {"fila": items})
    path = paths["fila"]
    plan = yaml.safe_load(path.read_text())
    plan["blocks"] = BLOCKS
    path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "blocks"], cwd=root, check=True)
    return root, path


def _batch(root, *extra):
    p = subprocess.run(
        [sys.executable, str(allt.REPO / "common" / "bin" / "cepa-queue"),
         "batch", "fila", "--repo", str(root), "--json", *extra],
        capture_output=True, text=True, timeout=60)
    return p, (json.loads(p.stdout) if p.returncode == 0 else None)


def test_run_block_a_runs_only_a_items():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "A", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        out = p.stdout + p.stderr
        st = allt._statuses(path)
        check("--block A --to-the-end sai com 0", p.returncode == 0,
              f"rc={p.returncode} {out[-800:]}")
        check("a1 e a2 ficam done", st["a1"] == "done" and st["a2"] == "done",
              str(st))
        check("b1 fica intocado (pending)", st["b1"] == "pending", str(st))
        check("exatamente 2 chamadas ao claude", len(calls) == 2, str(calls))
        check("o run diz que o bloco acabou", "end-of-block" in out, out[-800:])


def test_run_block_in_second_position_skips_items_before_it():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B"), ("b2", "B")])
        body = DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'B'")
        p, calls = allt._run(tmp, root, ["fila", "--block", "B", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=body)
        st = allt._statuses(path)
        check("--block B sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("b1 e b2 done, a1 pending", st == {"a1": "pending", "b1": "done",
                                                 "b2": "done"}, str(st))
        check("2 chamadas", len(calls) == 2, str(calls))


def test_batch_block_lists_only_block_items_and_ends_of_block():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = _repo(tmp, [("a1", "A"), ("b1", "B"), ("b2", "B")])
        p, data = _batch(root, "--block", "B")
        check("batch --block B sai 0", p.returncode == 0, p.stderr[-400:])
        if data:
            check("lote = b1, b2",
                  [i["id"] for i in data["batch"]] == ["b1", "b2"], str(data["batch"]))
            check("parada end-of-block (com reason_pt)",
                  data["stop"]["reason"] == "end-of-block"
                  and data["stop"].get("reason_pt"), str(data["stop"]))
        p, data = _batch(root)
        check("sem --block o lote inclui a1",
              bool(data) and data["batch"][0]["id"] == "a1", str(data))


def test_block_with_all_is_refused_before_anything_runs():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["--all", "--block", "A", "--to-the-end",
                                         "--dry-run", "--no-verify"])
        check("--all --block sai com 2", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-400:]}")
        check("...stderr diz que bloco e de uma fila so",
              "belongs to one queue" in p.stderr, p.stderr[-400:])
        check("...nenhuma chamada ao claude", not calls, str(calls))
        check("...sem branch until/*", not allt._branches(root),
              str(allt._branches(root)))
        ledgers = list(root.glob(".claude/queues/*/until/*.jsonl"))
        check("...sem ledger", not ledgers, str(ledgers))
        check("...fila intocada", allt._statuses(path)
              == {"a1": "pending", "b1": "pending"}, str(allt._statuses(path)))


def test_block_combines_with_for_window():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "A", "--for", "1h",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        st = allt._statuses(path)
        check("--block A --for 1h sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("a1 e a2 done, b1 intocado", st == {"a1": "done", "a2": "done",
                                                  "b1": "pending"}, str(st))
        check("2 chamadas ao claude", len(calls) == 2, str(calls))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
