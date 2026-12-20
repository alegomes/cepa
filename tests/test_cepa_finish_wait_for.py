#!/usr/bin/env python3
"""`cepa-queue finish --wait-for`: an item that waits for another queue item records
`blocked_by` and is NOT a question for the owner.

Origin (feedback fb-20261209-3, audit of a `cepa run decide` with 14 questions):
9 of 14 asked the owner "do I return it to the queue after X is ready?", which the
run already knew and should have written in `blocked_by`. `answer --wait-for` was
the owner's door; this is the agent's door.

What this file pins, against the real CLIs in a temp git repo:
  - `finish --status pending|blocked --wait-for X` ends the item `pending` with
    `blocked_by: [X]`, no owner question or summary, no claim, evidence naming X;
  - `cepa-until decide` has nothing to ask about it;
  - `batch` does not return it while X is open and returns it once X is `done`;
  - every refusal exits 2 and writes nothing.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo  # noqa: E402
from test_cepa_until_decide import CEPA_PLAN, CEPA_UNTIL, items_of, plan_of  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def finish(root, ident, *extra, status="pending"):
    return subprocess.run(
        [sys.executable, str(CEPA_PLAN), "finish", "fila", ident, "--status", status,
         "--evidence", "depende do item b1, que entrega a imagem", "--repo", str(root),
         *extra], capture_output=True, text=True, stdin=subprocess.DEVNULL)


def batch_ids(root):
    p = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--json",
                        "--repo", str(root)], capture_output=True, text=True)
    return [str(x.get("id")) for x in json.loads(p.stdout).get("batch") or []]


def with_question(it):
    it["owner_question"] = "Devolvo o a1 à fila depois que o b1 ficar pronto?"
    it["owner_summary"] = {"se_sim": "volta", "se_nao": "fica"}
    return it


def test_wait_for_records_blocked_by_and_is_not_a_question():
    for status in ("pending", "blocked"):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [with_question(item("a1")), item("b1")])
            p = finish(root, "a1", "--wait-for", "b1", status=status)
            check(f"{status}: exits 0", p.returncode == 0, p.stderr)
            a1 = items_of(root)["a1"]
            check(f"{status}: ends pending with blocked_by [b1]",
                  a1["status"] == "pending" and a1["blocked_by"] == ["b1"], a1)
            check(f"{status}: no owner question, summary or claim",
                  not any(k in a1 for k in ("owner_question", "owner_summary",
                                            "claimed_by")), a1)
            check(f"{status}: evidence keeps the text and names b1",
                  "depende do item b1" in a1["evidence"]
                  and "Espera por b1" in a1["evidence"], a1["evidence"])
            check(f"{status}: output says it runs by itself, without asking",
                  "pending" in p.stdout and "b1" in p.stdout
                  and "sem perguntar" in p.stdout, p.stdout)


def test_waiting_item_is_not_in_decide_and_batch_waits_for_the_other():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("espera-x"), item("b1")])
        p = finish(root, "espera-x", "--wait-for", "b1", status="blocked")
        check("finish exits 0", p.returncode == 0, p.stderr)
        d = subprocess.run([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                            "--repo", str(root)], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL)
        check("decide has nothing to ask about it", "espera-x" not in d.stdout + d.stderr,
              d.stdout + d.stderr)
        w = subprocess.run([sys.executable, str(CEPA_PLAN), "waiting", "--repo", str(root)],
                           capture_output=True, text=True)
        check("waiting (the owner's list) does not show it", "espera-x" not in w.stdout,
              w.stdout)
        ids = batch_ids(root)
        check("batch does not return the waiting item while b1 is open",
              "espera-x" not in ids, ids)
        check("the output warns that b1 sits after it in the queue order",
              "vem depois de espera-x" in p.stdout, p.stdout)
        plan = yaml.safe_load(plan_of(root).read_text())
        for it in plan["items"]:
            if it["id"] == "b1":
                it["status"] = "done"
        plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))
        check("once b1 is done the batch returns the waiting item",
              "espera-x" in batch_ids(root), batch_ids(root))


def test_keeps_existing_blocked_by_and_dedupes():
    with tempfile.TemporaryDirectory() as tmp:
        a1 = item("a1")
        a1["blocked_by"] = ["b1"]
        root = build_repo(tmp, [a1, item("b1"), item("c1")])
        p = finish(root, "a1", "--wait-for", "b1,c1")
        check("exits 0", p.returncode == 0, p.stderr)
        check("existing kept, new appended, no duplicate",
              items_of(root)["a1"]["blocked_by"] == ["b1", "c1"], items_of(root)["a1"])


def test_refusals_write_nothing():
    q = ["--question", "Devolvo à fila depois do b1? Recomendo sim."]
    b1_blocked = item("b1")
    b1_blocked["blocked_by"] = ["a1"]
    cases = [
        ("with done", dict(status="done"), ["--wait-for", "b1"], "done", [item("a1"), item("b1")]),
        ("with --question", {}, ["--wait-for", "b1", *q], "pergunta", [item("a1"), item("b1")]),
        ("with --human-pending", {}, ["--wait-for", "b1", "--human-pending", "validar"],
         "pergunta", [item("a1"), item("b1")]),
        ("unknown id", {}, ["--wait-for", "nada"], "nada", [item("a1"), item("b1")]),
        ("itself", {}, ["--wait-for", "a1"], "ele mesmo", [item("a1"), item("b1")]),
        ("done target", {}, ["--wait-for", "b1"], "`done`",
         [item("a1"), item("b1", status="done")]),
        ("dropped target", {}, ["--wait-for", "b1"], "`dropped`",
         [item("a1"), item("b1", status="dropped")]),
        ("cycle", {}, ["--wait-for", "b1"], "lacuna", [item("a1"), b1_blocked]),
    ]
    for label, kw, extra, said, items in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, items)
            before = plan_of(root).read_bytes()
            p = finish(root, "a1", *extra, **kw)
            check(f"{label}: exits 2 and says why", p.returncode == 2 and said in p.stderr,
                  f"{p.returncode} {p.stderr}")
            check(f"{label}: queue file untouched", plan_of(root).read_bytes() == before)


def main():
    print("cepa-queue finish --wait-for: dependência é gravada, não perguntada\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
