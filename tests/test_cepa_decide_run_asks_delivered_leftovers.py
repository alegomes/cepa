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
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_cepa_until as base  # noqa: E402
import test_cepa_until_decide as dec  # noqa: E402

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
