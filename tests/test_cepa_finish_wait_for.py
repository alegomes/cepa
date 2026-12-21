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


def batch_json(root, *extra):
    p = subprocess.run([sys.executable, str(CEPA_PLAN), "batch", "fila", "--json",
                        "--repo", str(root), *extra], capture_output=True, text=True)
    return json.loads(p.stdout)


def batch_ids(root):
    return [str(x.get("id")) for x in batch_json(root).get("batch") or []]


def mark_done(root, ident):
    plan = yaml.safe_load(plan_of(root).read_text())
    for it in plan["items"]:
        if it["id"] == ident:
            it["status"] = "done"
    plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))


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
        check("the output no longer warns that the batch stops at the waiter",
              "o lote para" not in p.stdout, p.stdout)
        plan = yaml.safe_load(plan_of(root).read_text())
        for it in plan["items"]:
            if it["id"] == "b1":
                it["status"] = "done"
        plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))
        check("once b1 is done the batch returns the waiting item",
              "espera-x" in batch_ids(root), batch_ids(root))


def deferred_of(out):
    return {d["id"]: d for d in out.get("deferred") or []}


def test_waiter_before_the_waited_item_is_deferred_and_the_batch_goes_on():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a"), item("b"), item("c")])
        p = finish(root, "a", "--wait-for", "b")
        check("finish exits 0", p.returncode == 0, p.stderr)
        out = batch_json(root, "--max", "3")
        ids = [x["id"] for x in out["batch"]]
        check("B and C run, A does not", ids == ["b", "c"], out)
        d = deferred_of(out).get("a") or {}
        check("A is deferred as waits-for-later", d.get("reason") == "waits-for-later", out)
        check("pt alias carried", d.get("reason_pt") == "espera-item-posterior", d)
        check("detail names b and says it comes back by itself",
              "b" in (d.get("detail") or "") and "próximo lote" in (d.get("detail") or ""), d)
        check("the stop is not blocked", out["stop"]["reason"] != "blocked", out["stop"])
        mark_done(root, "b")
        check("once b is done the next batch returns A first",
              batch_ids(root)[:1] == ["a"], batch_ids(root))


def test_dependents_of_the_deferred_waiter_cascade():
    with tempfile.TemporaryDirectory() as tmp:
        d_item = item("d")
        d_item["blocked_by"] = ["a"]
        root = build_repo(tmp, [item("a"), d_item, item("b"), item("c")])
        finish(root, "a", "--wait-for", "b")
        out = batch_json(root, "--max", "5")
        check("rest still runs", [x["id"] for x in out["batch"]] == ["b", "c"], out)
        dd = deferred_of(out)
        check("A waits-for-later", (dd.get("a") or {}).get("reason") == "waits-for-later", dd)
        check("D is depends-on-deferred",
              (dd.get("d") or {}).get("reason") == "depends-on-deferred", dd)


def test_earlier_unresolved_dependency_outside_the_batch_still_stops():
    with tempfile.TemporaryDirectory() as tmp:
        a, b = item("a"), item("b")
        a["block"], b["block"] = "X", "Y"
        b["blocked_by"] = ["a"]
        root = build_repo(tmp, [a, b, item("c")])
        plan = yaml.safe_load(plan_of(root).read_text())
        plan["blocks"] = [{"id": "X", "name": "x", "objective": "x"},
                          {"id": "Y", "name": "y", "objective": "y"}]
        plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))
        out = batch_json(root, "--block", "Y")
        check("stop is blocked at b", out["stop"]["reason"] == "blocked"
              and out["stop"]["item"] == "b", out["stop"])
        check("nothing deferred as waits-for-later",
              "waits-for-later" not in [d["reason"] for d in out.get("deferred") or []], out)


def test_keeps_existing_blocked_by_and_dedupes():
    with tempfile.TemporaryDirectory() as tmp:
        a1 = item("a1")
        a1["blocked_by"] = ["b1"]
        root = build_repo(tmp, [a1, item("b1"), item("c1")])
        p = finish(root, "a1", "--wait-for", "b1,c1")
        check("exits 0", p.returncode == 0, p.stderr)
        check("existing kept, new appended, no duplicate",
              items_of(root)["a1"]["blocked_by"] == ["b1", "c1"], items_of(root)["a1"])


def test_keeps_an_existing_blocked_by_that_is_not_in_wait_for():
    with tempfile.TemporaryDirectory() as tmp:
        a1 = item("a1")
        a1["blocked_by"] = ["x"]
        root = build_repo(tmp, [a1, item("b1"), item("x", status="done")])
        p = finish(root, "a1", "--wait-for", "b1")
        check("exits 0", p.returncode == 0, p.stderr)
        check("the entry outside --wait-for stays, the waited one is appended",
              items_of(root)["a1"]["blocked_by"] == ["x", "b1"], items_of(root)["a1"])


def test_owner_summary_flags_with_wait_for_write_no_owner_summary():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1")])
        p = finish(root, "a1", "--wait-for", "b1", "--asked", "devolvo?",
                   "--ready", "b1 pronto", "--blocker", "falta o b1",
                   "--if-yes", "volta", "--if-no", "fica")
        a1 = items_of(root)["a1"]
        check("exits 0 and the item waits", p.returncode == 0
              and a1["blocked_by"] == ["b1"], p.stdout + p.stderr)
        check("no owner_summary even with the summary flags", "owner_summary" not in a1, a1)


def test_a_comma_alone_is_refused_for_the_missing_id():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1")])
        before = plan_of(root).read_bytes()
        p = finish(root, "a1", "--wait-for", ",")
        check("exits 2 saying the id is missing", p.returncode == 2
              and "sem id" in p.stderr, f"{p.returncode} {p.stderr}")
        check("queue file untouched", plan_of(root).read_bytes() == before)


def test_the_line_about_a_waited_item_that_comes_later_is_printed_only_then():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a"), item("b")])
        p = finish(root, "a", "--wait-for", "b")
        check("waited item later: says it comes after", "b vem depois de a na fila" in p.stdout,
              p.stdout)
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a"), item("b")])
        p = finish(root, "b", "--wait-for", "a")
        check("waited item earlier: no such line", p.returncode == 0
              and "vem depois de" not in p.stdout, p.stdout + p.stderr)


def test_refusals_write_nothing():
    q = ["--question", "Devolvo à fila depois do b1? Recomendo sim."]
    b1_blocked = item("b1")
    b1_blocked["blocked_by"] = ["a1"]
    cases = [
        ("with done", dict(status="done"), ["--wait-for", "b1"], "done", [item("a1"), item("b1")]),
        ("with --question", {}, ["--wait-for", "b1", *q], "pergunta", [item("a1"), item("b1")]),
        ("with --human-pending", {}, ["--wait-for", "b1", "--human-pending", "validar"],
         "`--wait-for` recusado para a1", [item("a1"), item("b1")]),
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


def test_wait_for_on_a_non_list_blocked_by_is_a_clean_refusal():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1")])
        text = plan_of(root).read_text().replace("blocked_by: []", "blocked_by: 5", 1)
        plan_of(root).write_text(text)
        before = plan_of(root).read_bytes()
        check("fixture has the number", b"blocked_by: 5" in before)
        p = finish(root, "a1", "--wait-for", "b1")
        check("blocked_by 5: exits 2 and says it is not a list",
              p.returncode == 2 and "`--wait-for` recusado para a1" in p.stderr
              and "blocked_by" in p.stderr and "lista" in p.stderr
              and "nada foi gravado" in p.stderr, f"{p.returncode} {p.stderr}")
        check("blocked_by 5: no traceback", "Traceback" not in p.stderr, p.stderr)
        check("blocked_by 5: queue file byte-identical", plan_of(root).read_bytes() == before)
    for shape in ('"b1"', "{x: 1}"):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1"), item("b1")])
            plan_of(root).write_text(
                plan_of(root).read_text().replace("blocked_by: []", f"blocked_by: {shape}", 1))
            before = plan_of(root).read_bytes()
            p = finish(root, "a1", "--wait-for", "b1")
            check(f"blocked_by {shape}: exits 2, no traceback, file untouched",
                  p.returncode == 2 and "Traceback" not in p.stderr
                  and plan_of(root).read_bytes() == before, f"{p.returncode} {p.stderr}")
    for shape in ("0", "false", "''"):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1"), item("b1")])
            plan_of(root).write_text(
                plan_of(root).read_text().replace("blocked_by: []", f"blocked_by: {shape}", 1))
            before = plan_of(root).read_bytes()
            check(f"blocked_by {shape}: fixture has the falsy value",
                  f"blocked_by: {shape}".encode() in before)
            p = finish(root, "a1", "--wait-for", "b1")
            check(f"blocked_by {shape}: exits 2, refused as not a list, file untouched",
                  p.returncode == 2 and "`--wait-for` recusado" in p.stderr
                  and "lista" in p.stderr and "Traceback" not in p.stderr
                  and plan_of(root).read_bytes() == before, f"{p.returncode} {p.stderr}")
    with tempfile.TemporaryDirectory() as tmp:
        a1 = item("a1")
        a1["blocked_by"] = None
        root = build_repo(tmp, [a1, item("b1")])
        p = finish(root, "a1", "--wait-for", "b1")
        check("blocked_by null stays accepted",
              p.returncode == 0 and items_of(root)["a1"]["blocked_by"] == ["b1"], p.stderr)


def test_wait_for_given_twice_waits_for_both():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1"), item("c1")])
        p = finish(root, "a1", "--wait-for", "b1", "--wait-for", "c1")
        check("repeated flag: exits 0", p.returncode == 0, p.stderr)
        check("repeated flag: both ids in blocked_by",
              items_of(root)["a1"].get("blocked_by") == ["b1", "c1"], items_of(root)["a1"])
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("b1"), item("c1")])
        p = finish(root, "a1", "--wait-for", "b1,c1")
        check("comma form still waits for both",
              p.returncode == 0 and items_of(root)["a1"].get("blocked_by") == ["b1", "c1"],
              p.stderr)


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
