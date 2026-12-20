#!/usr/bin/env python3
"""decide-da-run-pergunta-sobras: `cepa run decide <queue>/<run>` asks the leftover
tasks (`human_pending`) of the items THAT run delivered.

Origin (fb-20261126-1): the final report of a run counted 8 items "for you"; the
`decide` of the same run asked the merge and 2 blocked items and left out the
proposed waivers and owner tasks of delivered (`done`) items, because
`owner_deferred` only joined `delivered_leftovers` when it got no run id.

Scope: with a run id, only the delivered items the run itself carries (its
`itens` state); a `done` item of an older run stays for `cepa run decide <queue>`.
An `all/<run>` run names them `queue/id`. A route the owner already answered "no"
is dropped by `split_answered_no`, as for every other item of a run's decide.

Run with `python3 tests/test_cepa_decide_run_asks_delivered_leftovers.py`.
"""
import contextlib
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
import test_cepa_until_decide as dec  # noqa: E402
import test_cepa_until_all as al  # noqa: E402
import test_cepa_until_clean_tree as ct  # noqa: E402

check = dec.check
FAILURES = dec.FAILURES
RUN = "2026-12-20-1019"
STATE = {"itens": [{"id": "d1"}, {"id": "d3"}]}


def fixture(tmp):
    delivered = base.item("d1", status="done", human_pending="crie o papel no cofre")
    other_run = base.item("d2", status="done", human_pending="valide a mao")
    said_no = base.item("d3", status="done", human_pending="ligue a flag")
    said_no["evidence"] = "Resposta do dono em 2026-12-01: NAO: depois"
    return base.build_repo(tmp, [delivered, other_run, said_no])


def test_run_decide_asks_the_leftover_of_a_delivered_item():
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        report = {}
        with contextlib.redirect_stdout(io.StringIO()):
            m.close_with_owner(root, "fila", RUN, STATE, interactive=False,
                               report=report)
    ids = sorted(str(ad.get("id")) for ad in report.get("deferred") or [])
    check("the run's decide asks the task of the item the run delivered (d1), "
          "not the one of another run (d2), not the one answered no (d3)",
          ids == ["d1"], str(ids))


def test_decide_of_the_queue_still_goes_over_every_delivered_item():
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        got = m.owner_deferred(root, "fila", None, quiet=True)
    ids = sorted(str(ad.get("id")) for ad in got)
    check("decide <queue> keeps the whole queue", ids == ["d1", "d2", "d3"], str(ids))


def test_all_run_names_the_leftover_queue_slash_id():
    m = dec.load_module()
    state = {"itens": [{"id": "fila/d1"}]}
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        report = {}
        with contextlib.redirect_stdout(io.StringIO()):
            m.close_with_owner(root, "all", RUN, state, interactive=False,
                               report=report)
    ids = sorted(str(ad.get("id")) for ad in report.get("deferred") or [])
    check("an all/<run> run asks `queue/id` of the delivered item",
          ids == ["fila/d1"], str(ids))


# --- the real command, in a subprocess, off a terminal -----------------------------

WAIVER_ROUTE = "Aceitar ou recusar a dispensa de teste-cego"
WAIVER_Q = "Aceito a dispensa de teste-cego?"
TASK_ROUTE = "crie o papel no cofre"
OTHER_ROUTE = "valide a mao no outro run"
NO_ROUTE = "ligue a flag"


def _owner_done(ident, route, question, kind):
    it = base.item(ident, status="done", human_pending=route)
    it["route_kind"] = kind
    it["owner_question"] = question
    return it


def _cli_items():
    waiver = _owner_done("w1", WAIVER_ROUTE, WAIVER_Q, "open-question")
    task = _owner_done("t1", TASK_ROUTE, "Criei o papel no cofre?", "owner-task")
    other = _owner_done("o1", OTHER_ROUTE, "Validei a mao?", "owner-task")
    said_no = _owner_done("n1", NO_ROUTE, "Liguei a flag?", "owner-task")
    said_no["evidence"] = dec._answered("2026-12-01", "n\u00e3o: Liguei a flag?")
    return [waiver, task, other, said_no]


def _cli_repo(tmp, state_ids, queue="fila"):
    """A real repo with queue `fila`, a proposed waiver of `w1` and the run state
    where `cepa run` writes it (`<queue>/until/<run>.estado.json`), committed."""
    root, _ = al._repo(tmp, {queue: _cli_items()})
    ct._proposed_waiver(root, queue=queue, item="w1")
    m = dec.load_module()
    folder = m.until_dir(root, queue)
    folder.mkdir(parents=True, exist_ok=True)
    state = {"run": RUN, "fila": queue, "estado": "concluido",
             "itens": [{"id": i, "status": "done"} for i in state_ids]}
    (folder / f"{RUN}.estado.json").write_text(json.dumps(state), encoding="utf-8")
    al._git(root, "add", "-A", "-f")
    al._git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "run")
    return root


def _decide(root, target):
    p = subprocess.run([sys.executable, str(al.CEPA_UNTIL), "decide", target,
                        "--repo", str(root)], capture_output=True, text=True,
                       stdin=subprocess.DEVNULL, timeout=120)
    return p.returncode, p.stdout + p.stderr


def test_cli_run_decide_lists_the_waiver_and_the_task_of_the_run_only():
    with tempfile.TemporaryDirectory() as tmp:
        root = _cli_repo(tmp, ["w1", "t1", "n1"])
        head = al._git(root, "rev-parse", "HEAD").strip()
        rc, out = _decide(root, f"fila/{RUN}")
        same_head = al._git(root, "rev-parse", "HEAD").strip() == head
    check("cli run decide: exits 0 and commits nothing off a terminal",
          rc == 0 and same_head, out[-1200:])
    check("cli run decide: lists the proposed waiver of the delivered item w1",
          "w1" in out and WAIVER_Q in out, out[-1500:])
    check("cli run decide: lists the owner task of the delivered item t1",
          "t1" in out and "Criei o papel no cofre?" in out, out[-1500:])
    check("cli run decide: leaves out the item of ANOTHER run (o1)",
          "o1" not in out and "Validei a mao?" not in out, out[-1500:])
    check("cli run decide: does not ask the route answered no (n1) and says so",
          "Liguei a flag?" not in out and NO_ROUTE not in out
          and len([l for l in out.splitlines() if "already answered" in l]) == 1
          and "1 route(s)" in out, out[-1500:])


def test_cli_queue_decide_goes_over_the_whole_queue():
    with tempfile.TemporaryDirectory() as tmp:
        root = _cli_repo(tmp, ["w1", "t1", "n1"])
        rc, out = _decide(root, "fila")
    check("cli queue decide: exits 0", rc == 0, out[-1200:])
    check("cli queue decide: lists the waiver, the task and the other run's item",
          WAIVER_Q in out and "Criei o papel no cofre?" in out
          and "Validei a mao?" in out, out[-1800:])


def test_cli_all_run_decide_names_the_leftovers_queue_slash_id():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = al._repo(tmp, {"fila": _cli_items()})
        ct._proposed_waiver(root, queue="fila", item="w1")
        m = dec.load_module()
        folder = m.until_dir(root, "all")
        folder.mkdir(parents=True, exist_ok=True)
        state = {"run": RUN, "fila": "all", "estado": "concluido",
                 "itens": [{"id": f"fila/{i}", "status": "done"}
                           for i in ("w1", "t1", "n1")]}
        (folder / f"{RUN}.estado.json").write_text(json.dumps(state),
                                                   encoding="utf-8")
        al._git(root, "add", "-A", "-f")
        al._git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit",
                "-qm", "run")
        rc, out = _decide(root, f"all/{RUN}")
    check("cli all/<run> decide: exits 0", rc == 0, out[-1200:])
    check("cli all/<run> decide: names the waiver and the task `fila/<id>`",
          "fila/w1" in out and "fila/t1" in out, out[-1800:])
    check("cli all/<run> decide: not the other run's item, not the answered no",
          "fila/o1" not in out and "Liguei a flag?" not in out, out[-1800:])


# --- proof survivors P5 / P7 / P8 -----------------------------------------------------

def test_close_pending_all_run_holds_the_delivered_leftover_of_the_run():
    m = dec.load_module()
    over = {"estado": "aterrissado", "fica_com_voce": []}
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        mine = m.close_pending(root, "all", RUN,
                               dict(over, itens=[{"id": "fila/d1"}]))
        other = m.close_pending(root, "all", RUN,
                                dict(over, itens=[{"id": "fila/zz"}]))
    check("all/<run>: the run's delivered item with a leftover keeps it open",
          mine == ["still open in the queue: fila/d1"], str(mine))
    check("all/<run>: a leftover of an item NOT in the run's state is no reason",
          other == [], str(other))


def test_run_end_hands_back_the_unanswered_leftover_interactive_and_not():
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        real = m.decide
        m.decide = lambda *a, **k: None  # the owner answers nothing
        try:
            rep_i = {}
            with contextlib.redirect_stdout(io.StringIO()):
                m.close_with_owner(root, "fila", RUN, STATE, interactive=True,
                                   ask_land=False, report=rep_i)
        finally:
            m.decide = real
        rep_n = {}
        with contextlib.redirect_stdout(io.StringIO()):
            m.close_with_owner(root, "fila", RUN, STATE, interactive=False,
                               report=rep_n)
    ids_i = sorted(str(ad.get("id")) for ad in rep_i.get("deferred") or [])
    ids_n = sorted(str(ad.get("id")) for ad in rep_n.get("deferred") or [])
    check("interactive run end: the unanswered leftover of d1 is handed back",
          ids_i == ["d1"], str(ids_i))
    check("non-interactive run end: the leftover of d1 is handed back",
          ids_n == ["d1"], str(ids_n))


def test_owner_deferred_skips_non_dict_entries_in_the_run_items():
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        got = m.owner_deferred(root, "fila", RUN, quiet=True,
                               item_states={"itens": ["x", None, {"id": "d1"}]})
    ids = sorted(str(ad.get("id")) for ad in got)
    check("non-dict entries in `itens` do not crash and d1 keeps its leftover",
          ids == ["d1"], str(ids))


def main():
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        return 1
    print("\n✓ all green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
