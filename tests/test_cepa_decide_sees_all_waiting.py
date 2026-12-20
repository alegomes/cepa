#!/usr/bin/env python3
"""decide-ve-tudo-que-espera: `cepa run decide <queue>` and the end-of-run closing
list every question the queue holds for the owner, and `cepa queue waiting` says
which command answers them.

Origin (fb-20261101-1 and fb-20261209-4): `cepa queue waiting` listed two questions
recorded straight into a queue, `cepa run decide <queue>` said "nothing is waiting
on you in this run". `query_queue` asked `cepa-queue batch --max 1`, and the batch
only lists as deferred the items it walks BEFORE the cap: with two runnable pending
items at the top, whatever sits after the second one never came out.

Run with `python3 tests/test_cepa_decide_sees_all_waiting.py`, exit 1 on any failure.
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

check = dec.check
FAILURES = dec.FAILURES
CEPA_UNTIL = base.CEPA_UNTIL
CEPA_PLAN = dec.CEPA_PLAN
RUN = "2026-12-20-1019"


def asked(ident, text, status="pending"):
    it = base.item(ident, status=status, human_pending=text)
    it["owner_question"] = f"{text}? Recomendo sim"
    return it


def fixture(tmp):
    """Two runnable pending items at the top, the questions after them."""
    blocked = base.item("b1", status="blocked")
    blocked["evidence"] = "falta a credencial"
    blocked["owner_question"] = "Rodo a credencial à mão? Recomendo sim"
    return base.build_repo(tmp, [base.item("p1"), base.item("p2"),
                                 asked("h1", "Valido o login real"), blocked])


def test_decide_queue_lists_questions_after_two_pending_items():
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        p = subprocess.run([sys.executable, str(CEPA_UNTIL), "decide", "fila",
                            "--repo", str(root)], capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, timeout=60)
    out = p.stdout
    check("decide <fila> does not say nothing is waiting",
          "nothing is waiting" not in out, out + p.stderr)
    check("decide <fila> lists the route and the blocked item",
          "h1" in out and "b1" in out and "Valido o login real" in out, out)


def test_closing_of_a_run_hands_back_the_questions():
    m = dec.load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        report = {}
        with contextlib.redirect_stdout(io.StringIO()):
            m.close_with_owner(root, "fila", RUN, {}, interactive=False,
                               report=report)
    ids = sorted(str(ad.get("id")) for ad in report.get("deferred") or [])
    check("the closing sees both items that wait for the owner",
          ids == ["b1", "h1"], str(ids))


def test_waiting_names_the_command_that_answers():
    with tempfile.TemporaryDirectory() as tmp:
        root = fixture(tmp)
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "waiting",
                            "--repo", str(root)], capture_output=True, text=True)
        j = subprocess.run([sys.executable, str(CEPA_PLAN), "waiting", "--json",
                            "--repo", str(root)], capture_output=True, text=True)
    out = p.stdout
    check("waiting lists the two items", "h1" in out and "b1" in out, out)
    check("waiting says to answer with `cepa run decide fila`",
          "cepa run decide fila" in out, out)
    check("waiting names `cepa queue answer`", "cepa queue answer" in out, out)
    check("waiting never cites the hyphenated commands",
          "cepa-run" not in out and "cepa-queue" not in out, out)
    try:
        data = json.loads(j.stdout)
    except ValueError:
        data = {}
    check("waiting --json carries the command per queue",
          all(q.get("responder") == "cepa run decide fila"
              for q in data.get("filas") or [{}]), j.stdout)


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
