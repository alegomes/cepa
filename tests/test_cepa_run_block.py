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
BLOCKS_ABC = BLOCKS + [{"id": "C", "name": "terceiro", "objective": "fazer o C"}]

# Like allt.DONE_IN_ITS_QUEUE, but the fake asks `cepa-queue batch` for the
# items of block A only: it closes what the queue hands it, never B by accident.
DONE_IN_BLOCK_A = allt.DONE_IN_ITS_QUEUE.replace(
    "'--max', '1', '--json']", "'--max', '1', '--json', '--block', 'A']")


def _repo(tmp, layout, blocks=None):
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
    blocks = BLOCKS if blocks is None else blocks
    if blocks:
        plan["blocks"] = blocks
    path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "blocks", "--allow-empty"], cwd=root, check=True)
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
        check("o painel diz 'block A is complete'", "block A is complete" in out,
              out[-800:])
        events = []
        for led in root.glob(".claude/queues/*/until/*.jsonl"):
            events += [json.loads(l) for l in led.read_text().splitlines()
                       if l.strip()]
        fim = [e for e in events if e.get("evento") == "bloco_no_fim"]
        check("o ledger guarda bloco_no_fim com fechados/total",
              len(fim) == 1 and fim[0].get("bloco") == "A"
              and fim[0].get("fechados") == 2 and fim[0].get("total") == 2
              and fim[0].get("abertos") == [], str(fim))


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


def _stuck_repo(tmp):
    """A: a1 ready, a2 blocked_by b1 (an open item of block B, which A does not run)."""
    root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("b1", "B")])
    plan = yaml.safe_load(path.read_text())
    for it in plan["items"]:
        if it["id"] == "a2":
            it["blocked_by"] = ["b1"]
    path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "a2 waits b1"], cwd=root, check=True)
    return root, path


def test_batch_block_report_names_the_stuck_item_and_its_dependency():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = _stuck_repo(tmp)
        p, data = _batch(root, "--block", "A")
        check("batch --block A sai 0", p.returncode == 0, p.stderr[-400:])
        rep = (data or {}).get("block_report") or {}
        check("block_report traz id, done e total",
              rep.get("id") == "A" and rep.get("done") == 0 and rep.get("total") == 2,
              str(rep))
        opn = {o["id"]: o for o in rep.get("open", [])}
        check("a2 esta aberto e a razao cita b1",
              "a2" in opn and "b1" in str(opn["a2"].get("holds")), str(rep))
        p, data = _batch(root)
        check("sem --block nao ha block_report", "block_report" not in (data or {}),
              str(data))


def test_run_block_ends_naming_the_stuck_item_and_its_dependency():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _stuck_repo(tmp)
        p, calls = allt._run(tmp, root, ["fila", "--block", "A", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        out = p.stdout + p.stderr
        st = allt._statuses(path)
        check("run sai com 0", p.returncode == 0, f"rc={p.returncode} {out[-800:]}")
        check("a1 done, a2 e b1 pending", st == {"a1": "done", "a2": "pending",
                                                 "b1": "pending"}, str(st))
        i = out.find("Block A")
        panel = out[i:] if i >= 0 else ""
        check("o relatorio tem o painel 'Block A' com 1/2", "Block A" in out
              and "1/2" in panel.split("\n")[0], out[-800:])
        check("o painel nomeia a2 e a dependencia b1",
              "a2" in panel and "b1" in panel, panel[:600])


def test_batch_block_report_dependency_inside_the_batch_still_counts_as_open():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A")])
        plan = yaml.safe_load(path.read_text())
        plan["items"][1]["blocked_by"] = ["a1"]
        path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
        p, data = _batch(root, "--block", "A")
        check("batch --block A sai 0", p.returncode == 0, p.stderr[-400:])
        opn = {o["id"]: o for o in ((data or {}).get("block_report") or {})
               .get("open", [])}
        check("a2 diz 'depends on a1' mesmo com a1 no lote",
              "depends on a1" in str((opn.get("a2") or {}).get("holds")), str(opn))


def _edit_plan(root, path, fn):
    plan = yaml.safe_load(path.read_text())
    fn({str(i["id"]): i for i in plan["items"]})
    path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "edit"], cwd=root, check=True)


def _report(root):
    p, data = _batch(root, "--block", "A")
    check("batch --block A sai 0", p.returncode == 0, p.stderr[-400:])
    rep = (data or {}).get("block_report") or {}
    return rep, {o["id"]: o for o in rep.get("open", [])}


def test_block_report_total_excludes_dropped_items():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("a3", "A")])
        _edit_plan(root, path, lambda it: it["a3"].update(status="dropped"))
        rep, opn = _report(root)
        check("total = 2 (o dropped nao conta)", rep.get("total") == 2, str(rep))
        check("o dropped nao esta em open", "a3" not in opn, str(opn))


def test_block_report_resolved_dependency_is_not_shown_as_pending():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("b1", "B")])

        def edit(it):
            it["b1"]["status"] = "done"
            it["a2"]["blocked_by"] = ["b1"]
        _edit_plan(root, path, edit)
        rep, opn = _report(root)
        check("a2 aberto, sem dizer que depende de b1 (ja done)",
              "a2" in opn and "depends" not in str(opn["a2"]["holds"]), str(opn))
        check("done conta 0 no bloco A", rep.get("done") == 0, str(rep))


def test_block_report_deferred_item_holds_is_the_deferral_detail():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A"), ("a3", "A")])

        def edit(it):
            it["a2"]["human_pending"] = "escolher o fornecedor"
            it["a3"]["status"] = "blocked"
            it["a3"]["evidence"] = "API fora do ar"
        _edit_plan(root, path, edit)
        rep, opn = _report(root)
        check("a2 holds traz a rota do human_pending",
              "escolher o fornecedor" in str((opn.get("a2") or {}).get("holds")),
              str(opn))
        check("a3 holds traz o motivo do blocked anterior",
              "API fora do ar" in str((opn.get("a3") or {}).get("holds")), str(opn))


def test_block_report_item_after_the_stuck_one_says_it_comes_after():
    with tempfile.TemporaryDirectory() as tmp:
        # b1 sits EARLIER and outside the cut: that still stops. (A dependency
        # that sits LATER only defers the item, see test_cepa_finish_wait_for.)
        root, path = _repo(tmp, [("b1", "B"), ("a1", "A"), ("a2", "A")])
        _edit_plan(root, path, lambda it: it["a1"].update(blocked_by=["b1"]))
        rep, opn = _report(root)
        check("a1 depende de b1", "depends on b1" in str((opn.get("a1") or {})
                                                         .get("holds")), str(opn))
        check("a2 diz 'comes after a1'",
              "comes after a1" in str((opn.get("a2") or {}).get("holds")), str(opn))


# Closes its item, then leaves the REAL repo's queue unreadable for `cepa-queue`
# (an item whose `block:` is not declared in `blocks:`): the run works in a
# worktree, but its own queries (and the block panel's) read the main checkout.
DONE_THEN_BREAK_QUEUE = DONE_IN_BLOCK_A + (
    "main = os.path.dirname(os.path.abspath(subprocess.run(\n"
    "    ['git', 'rev-parse', '--git-common-dir'], capture_output=True,\n"
    "    text=True).stdout.strip()))\n"
    "qp = os.path.join(main, '.claude', 'queues', queue, 'queue.yaml')\n"
    "open(qp, 'a').write('- {id: zz, title: zz, why: zz, status: pending, "
    "block: Z, blocked_by: [], human_pending: null, evidence: null}\\n')\n")


def test_run_block_panel_says_when_the_block_state_cannot_be_read():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("a2", "A")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "A", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_THEN_BREAK_QUEUE)
        out = p.stdout + p.stderr
        check("o run nao quebra no fechamento (sem traceback)",
              "Traceback" not in out, out[-800:])
        check("o relatorio diz que o estado do bloco nao pode ser lido",
              "its state could not be read" in out, out[-1200:])
        # only the fallback line itself: the next panel repeats the same reason
        tail = out[out.find("Block A: its state could not be read"):].split("\n── ")[0]
        check("...e a linha traz o motivo real devolvido pelo cepa-queue",
              "lacuna(s)" in tail and "bloco 3 (zz)" in tail, tail[:600])


# CS-4: `--block A,B` runs both blocks, in queue order, and stops when both are
# spent. The fake asks `cepa-queue batch` with the same list the run was given.
DONE_IN_BLOCKS_AB = DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'A,B'")


def _subjects(root):
    """Commit subjects of the run's until/* branch, oldest first."""
    branches = allt._branches(root)
    if len(branches) != 1:
        return []
    return subprocess.run(
        ["git", "log", "--reverse", "--format=%s", f"HEAD..{branches[0]}"],
        cwd=root, capture_output=True, text=True).stdout.split()


def test_run_two_blocks_runs_a_then_b_and_not_c():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B"), ("c1", "C")],
                           BLOCKS_ABC)
        p, calls = allt._run(tmp, root, ["fila", "--block", "A,B", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCKS_AB)
        out = p.stdout + p.stderr
        st = allt._statuses(path)
        check("--block A,B --to-the-end sai com 0", p.returncode == 0,
              f"rc={p.returncode} {out[-800:]}")
        check("a1 e b1 done, c1 intocado", st == {"a1": "done", "b1": "done",
                                                  "c1": "pending"}, str(st))
        check("exatamente 2 chamadas ao claude", len(calls) == 2, str(calls))
        check("o item do A sobe antes do item do B",
              _subjects(root) == ["fila:a1", "fila:b1"], str(_subjects(root)))
        check("o run diz que os blocos acabaram", "end-of-block" in out, out[-800:])
        check("um painel por bloco: A e B completos, nenhum do C",
              "block A is complete" in out and "block B is complete" in out
              and "Block C" not in out, out[-1200:])
        events = []
        for led in root.glob(".claude/queues/*/until/*.jsonl"):
            events += [json.loads(l) for l in led.read_text().splitlines()
                       if l.strip()]
        fim = [(e.get("bloco"), e.get("fechados"), e.get("total"))
               for e in events if e.get("evento") == "bloco_no_fim"]
        check("o ledger guarda bloco_no_fim de A e de B", fim == [("A", 1, 1),
                                                                  ("B", 1, 1)],
              str(fim))


def test_batch_two_blocks_follows_queue_order_not_argument_order():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = _repo(tmp, [("a1", "A"), ("b1", "B"), ("c1", "C")],
                           BLOCKS_ABC)
        for arg in ("A,B", "B,A", "A, B"):
            p, data = _batch(root, "--block", arg)
            check(f"batch --block '{arg}' sai 0", p.returncode == 0, p.stderr[-400:])
            check(f"...lote = a1, b1 (ordem da fila), sem c1",
                  [i["id"] for i in (data or {}).get("batch", [])] == ["a1", "b1"],
                  str(data))
            check(f"...parada end-of-block",
                  ((data or {}).get("stop") or {}).get("reason") == "end-of-block",
                  str((data or {}).get("stop")))
            check(f"...o detalhe da parada nomeia os dois blocos, no plural",
                  ((data or {}).get("stop") or {}).get("detail")
                  == f"blocks {', '.join(x.strip() for x in arg.split(','))} "
                     "have no runnable item left",
                  str((data or {}).get("stop")))
            reps = (data or {}).get("block_reports") or []
            check(f"...block_reports traz A e B, na ordem da fila",
                  [r.get("id") for r in reps] == ["A", "B"]
                  and [r.get("total") for r in reps] == [1, 1], str(reps))
            check(f"...sem block_report singular com dois blocos",
                  "block_report" not in (data or {}), str(data))
        p, data = _batch(root, "--block", "B")
        check("com um bloco so, block_report e block_reports concordam",
              (data or {}).get("block_report") == ((data or {}).get("block_reports")
                                                   or [None])[0],
              str(data))


def test_batch_two_blocks_reports_a_declared_block_with_no_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = _repo(tmp, [("a1", "A"), ("b1", "B")], BLOCKS_ABC)
        p, data = _batch(root, "--block", "A,C")
        check("batch --block A,C sai 0", p.returncode == 0, p.stderr[-400:])
        reps = (data or {}).get("block_reports") or []
        check("C, declarado e sem item, tem relatorio 0/0 depois do A",
              [(r.get("id"), r.get("done"), r.get("total")) for r in reps]
              == [("A", 0, 1), ("C", 0, 0)], str(reps))


# CS-5: a `--block` naming a block the queue does not declare is refused before
# anything runs, and the refusal lists the blocks the queue does declare. Before
# CS-5 `--block Z` ran as an empty block: exit 0, "block Z has no runnable item".
def _no_trace_of_a_run(root, path, calls, label):
    check(f"{label}: nenhuma chamada ao claude", not calls, str(calls))
    check(f"{label}: nenhum item reservado",
          set(allt._statuses(path).values()) == {"pending"},
          str(allt._statuses(path)))
    check(f"{label}: sem branch until/*", not allt._branches(root),
          str(allt._branches(root)))
    ledgers = list(root.glob(".claude/queues/*/until/*.jsonl"))
    check(f"{label}: sem ledger", not ledgers, str(ledgers))


def test_batch_undeclared_block_is_refused_listing_declared_blocks():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, _ = _batch(root, "--block", "Z")
        check("batch --block Z sai 2", p.returncode == 2,
              f"rc={p.returncode} {p.stdout[-300:]}")
        check("...stderr nomeia o Z e lista A e B",
              "Z" in p.stderr and "A (primeiro)" in p.stderr
              and "B (segundo)" in p.stderr, p.stderr[-400:])
        check("...stdout vazio (nenhum lote)", not p.stdout.strip(), p.stdout[-300:])
        p, _ = _batch(root, "--block", "A,Z")
        check("batch --block A,Z tambem sai 2 (sem rodar o A pela metade)",
              p.returncode == 2 and "Z" in p.stderr and "A (primeiro)" in p.stderr,
              f"rc={p.returncode} {p.stderr[-400:]}")
        # a value with no id at all ("," splits into nothing) is refused too,
        # quoting what was passed instead of an empty name
        p, _ = _batch(root, "--block", ",")
        check("batch --block , sai 2 citando o valor passado",
              p.returncode == 2 and "does not declare block ','" in p.stderr
              and "A (primeiro)" in p.stderr,
              f"rc={p.returncode} {p.stderr[-400:]}")


def test_run_undeclared_block_is_refused_before_anything_runs():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "Z", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        err = p.stderr
        check("cepa run fila --block Z sai 2 (uso invalido)", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + err)[-600:]}")
        check("...a recusa lista os blocos declarados",
              "A (primeiro)" in err and "B (segundo)" in err and "Z" in err,
              err[-600:])
        check("...e nao chama a fila de 'not executable'",
              "not executable" not in err, err[-600:])
        _no_trace_of_a_run(root, path, calls, "--block Z")


def test_run_block_on_a_queue_without_blocks_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", None), ("b1", None)], blocks=[])
        p, calls = allt._run(tmp, root, ["fila", "--block", "A", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        err = p.stderr
        check("fila sem blocos: --block A sai 2 (uso invalido)", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + err)[-600:]}")
        check("...e diz que a fila nao declara bloco nenhum",
              "declares no block" in err, err[-600:])
        _no_trace_of_a_run(root, path, calls, "fila sem blocos")


def test_run_block_with_all_reserves_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["--all", "--block", "A", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        check("--all --block (sem --dry-run) sai 2", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-400:]}")
        check("...dizendo que bloco e de uma fila so",
              "belongs to one queue" in p.stderr, p.stderr[-400:])
        _no_trace_of_a_run(root, path, calls, "--all --block")


# The fake that does NOT know the block: like `/common:queue-run`, it reads
# `--block` from the first line of the request it was handed (argv after `-p`)
# and gives it to `cepa-queue batch` only if it is there. It also logs that first
# line to pedidos.txt next to the plan path, so a test can read the request.
BLOCK_FROM_REQUEST = allt.DONE_IN_ITS_QUEUE.replace(
    "'--max', '1', '--json']",
    "'--max', '1', '--json']"
    " + (['--block', first[first.index('--block') + 1]]"
    " if '--block' in first else [])").replace(
    "req = ARGS[1].split()\n",
    "first = ARGS[1].split('\\n')[0].split()\n"
    "open(os.path.join(os.path.dirname(PLANO), 'pedidos.txt'), 'a')"
    ".write(' '.join(first) + '\\n')\n"
    "req = first\n")


def _requests(tmp):
    f = Path(tmp) / "pedidos.txt"
    return f.read_text().splitlines() if f.exists() else []


def test_the_request_carries_the_block_the_session_must_stay_in():
    """The session builds its own batch from the request it is handed: without
    `--block` in it, it takes the first ready item of the queue, whatever block."""
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "B", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=BLOCK_FROM_REQUEST)
        st = allt._statuses(path)
        check("--block B (a1 do A na frente) sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("b1 done, a1 pending", st == {"a1": "pending", "b1": "done"}, str(st))
        check("o pedido leva `--block B` na primeira linha",
              all(r.endswith("--block B") for r in _requests(tmp))
              and len(_requests(tmp)) == 1, str(_requests(tmp)))


def test_the_request_carries_a_multi_block_value_without_blanks():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("c1", "C"), ("a1", "A"), ("b1", "B")],
                           BLOCKS_ABC)
        p, calls = allt._run(tmp, root, ["fila", "--block", "A, B", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=BLOCK_FROM_REQUEST)
        st = allt._statuses(path)
        check("--block 'A, B' sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("a1 e b1 done, c1 (na frente) pending",
              st == {"c1": "pending", "a1": "done", "b1": "done"}, str(st))
        check("o pedido leva um token so: `--block A,B`",
              len(_requests(tmp)) == 2
              and all(r.endswith(" --block A,B") for r in _requests(tmp)),
              str(_requests(tmp)))


def test_the_request_has_no_block_when_the_run_has_none():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--to-the-end", "--no-verify",
                                         "--no-analysis"],
                             claude_body=BLOCK_FROM_REQUEST)
        check("sem --block sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("nenhum pedido leva --block",
              len(_requests(tmp)) == 2
              and not any("--block" in r for r in _requests(tmp)),
              str(_requests(tmp)))
        check("o pedido comeca como sempre (pinado pelo cut-rule)",
              all(r.startswith("/common:queue-run fila --max 1 --on-branch ")
                  for r in _requests(tmp)), str(_requests(tmp)))


# Same fake, but it parses the first request line the way a shell would
# (shlex.split), as the session does: a value that was not quoted is cut at the blank.
BLOCK_FROM_REQUEST_SHLEX = BLOCK_FROM_REQUEST.replace(
    "first = ARGS[1].split('\\n')[0].split()\n",
    "import shlex\nfirst = shlex.split(ARGS[1].split('\\n')[0])\n")


def test_the_request_quotes_a_declared_block_id_with_a_blank():
    """`B 1` is a legal id for cepa-queue; sent bare, the session reads only `B`."""
    with tempfile.TemporaryDirectory() as tmp:
        blocks = BLOCKS + [{"id": "B 1", "name": "terceiro",
                            "objective": "fazer o B 1"}]
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B 1"), ("b2", "B")], blocks)
        p, calls = allt._run(tmp, root, ["fila", "--block", "B 1", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=BLOCK_FROM_REQUEST_SHLEX)
        st = allt._statuses(path)
        check("--block 'B 1' sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-800:]}")
        check("so o b1 (bloco `B 1`) done; a1 e b2 pending",
              st == {"a1": "pending", "b1": "done", "b2": "pending"}, str(st))
        check("o pedido tem uma chamada", len(calls) == 1, str(calls))
        p, _ = allt._run(tmp, root, ["fila", "--block", "B 1", "--to-the-end",
                                     "--dry-run", "--no-verify"])
        check("o dry-run mostra `--block 'B 1'` entre aspas",
              "--max 1 --block 'B 1'`" in p.stdout, p.stdout[-800:])


def test_block_arg_quotes_what_needs_it_and_leaves_the_rest():
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader(
        "cepa_run_mod", str(allt.REPO / "common" / "bin" / "cepa-run"))
    spec = importlib.util.spec_from_loader("cepa_run_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    for given, sent in (("A,B", "A,B"), ("A, B", "A,B"), ("B 1", "'B 1'"),
                        ("B;x", "'B;x'")):
        check(f"block_arg({given!r}) = {sent!r}", mod.block_arg(given) == sent,
              mod.block_arg(given))


def test_run_empty_block_is_refused_before_anything_runs():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        check("cepa run fila --block '' sai 2", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-600:]}")
        check("...a recusa lista os blocos declarados",
              "A (primeiro)" in p.stderr, p.stderr[-600:])
        check("...diz que a fila não declara o bloco ''",
              "does not declare block ''" in p.stderr, p.stderr[-600:])
        check("...e não a chama de \"not executable\"",
              "not executable" not in p.stderr, p.stderr[-600:])
        _no_trace_of_a_run(root, path, calls, "--block ''")


def test_run_all_with_empty_block_hits_the_all_refusal():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["--all", "--block", "", "--to-the-end",
                                         "--no-verify", "--no-analysis"],
                             claude_body=DONE_IN_BLOCK_A)
        check("--all --block '' sai 2", p.returncode == 2,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-400:]}")
        check("...pela recusa do --all", "belongs to one queue" in p.stderr,
              p.stderr[-400:])
        _no_trace_of_a_run(root, path, calls, "--all --block ''")


def test_dry_run_screen_shows_the_block_in_the_item_command():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        p, calls = allt._run(tmp, root, ["fila", "--block", "B", "--to-the-end",
                                         "--dry-run", "--no-verify"])
        check("--dry-run --block B sai com 0", p.returncode == 0,
              f"rc={p.returncode} {(p.stdout + p.stderr)[-400:]}")
        check("a linha `item` mostra o comando com o bloco",
              "/common:queue-run fila --max 1 --block B`" in p.stdout,
              p.stdout[-800:])
        p, _ = allt._run(tmp, root, ["fila", "--to-the-end", "--dry-run",
                                     "--no-verify"])
        check("sem --block a linha `item` segue igual",
              "/common:queue-run fila --max 1`" in p.stdout, p.stdout[-800:])


def test_dry_run_block_with_empty_ids_drops_them_from_the_request():
    with tempfile.TemporaryDirectory() as tmp:
        root, path = _repo(tmp, [("a1", "A"), ("b1", "B")])
        for given, sent in (("A,,B", "A,B"), ("A,", "A")):
            p, _ = allt._run(tmp, root, ["fila", "--block", given, "--to-the-end",
                                         "--dry-run", "--no-verify"])
            check(f"--dry-run --block '{given}' sai com 0", p.returncode == 0,
                  f"rc={p.returncode} {(p.stdout + p.stderr)[-400:]}")
            check(f"...o comando do item leva `--block {sent}` sem virgula sobrando",
                  f"/common:queue-run fila --max 1 --block {sent}`" in p.stdout,
                  p.stdout[-800:])


def test_queue_run_command_doc_carries_block():
    doc = (allt.REPO / "common" / "commands" / "queue-run.md").read_text()
    hint = [l for l in doc.splitlines() if l.startswith("argument-hint:")]
    check("o argument-hint do queue-run.md tem --block",
          len(hint) == 1 and "--block" in hint[0], str(hint))
    batch = [l for l in doc.splitlines() if "cepa-queue batch <nome> --max N" in l]
    check("a linha `cepa-queue batch <nome> --max N` leva --block",
          len(batch) == 1 and "--block" in batch[0], str(batch))
    # The item's session follows this text word for word, so a dropped
    # sentence must be a deliberate change: pin the whole bullet and the row.
    expected_bullet = (
        "- `--block <id>[,<id>]` \u2014 passed by `cepa run <queue> --block`. "
        "Only the items of those blocks (`blocks:` of `queue.yaml`) are "
        "candidates, and you never take an item from outside them, even when "
        "the blocks have nothing runnable (the batch is then empty and stops "
        "with `end-of-block`). Ids are separated by a comma. A quoted value is "
        "one value (`'B 1'` is the block `B 1`, not `B`): pass it on to "
        "`cepa-queue batch` quoted as it came."
    )
    expected_row = (
        "| `end-of-block` | with `--block`: no runnable item left in those "
        "blocks. Say so; do not take an item from outside them. |"
    )
    bullet = []
    for l in doc.splitlines():
        if bullet and not l.strip():
            break
        if bullet or l.startswith("- `--block <id>[,<id>]`"):
            bullet.append(l)
    text = " ".join(" ".join(bullet).split())
    check("o bullet do --block existe no queue-run.md", bool(bullet))
    check("o bullet do --block tem o texto completo esperado",
          text == expected_bullet, text)
    rows = [" ".join(l.split()) for l in doc.splitlines()
            if l.startswith("| `end-of-block` |")]
    check("a linha end-of-block da tabela de paradas tem o texto completo",
          rows == [expected_row], str(rows))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
