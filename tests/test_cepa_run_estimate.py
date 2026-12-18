#!/usr/bin/env python3
"""CS-7 of docs/spec/tempos-do-run.md: during the run, the `Time` panel shows the
completion estimate of the item in progress and of the whole run.

  - item: the range between the percentiles 20 and 80 of the duration (work plus
    builds) of the 30 latest delivered items of the repo, added to the launch;
  - run: the mean of those same items times the items left, added to the launch;
  - fewer than 10 delivered items in the history: `no estimate yet`;
  - a deadline before the predicted end: the panel says the queue does not finish
    before it;
  - the final panel has no forecast, and the estimate made at each launch is
    recorded in the ledger (`estimativa` event).

The arithmetic lives in common/bin/_run_times.py (pure unit tests below); the
end-to-end tests run `cepa run` with a fake `claude` over a temporary repo whose
history holds delivered items of known durations.

Run with `python3 tests/test_cepa_run_estimate.py`.
"""

import re
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "common" / "bin"))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
import _run_times as t  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*m")


def ev(kind, at, **kw):
    return {"evento": kind, "quando": at, **kw}


def delivered_history(durations, start=datetime(2026, 1, 5, 8, 0), prefix="h"):
    """The events of one finished run that delivered one item per duration: each
    item's seconds split half in work, half in build, back to back."""
    events = [ev("run_start", start.isoformat())]
    at = start
    for i, secs in enumerate(durations, 1):
        ident = f"{prefix}{i}"
        events.append(ev("item_start", at.isoformat(), id=ident))
        at += timedelta(seconds=secs / 2)
        events.append(ev("item_end", at.isoformat(), id=ident, status="done",
                         segundos=secs / 2))
        at += timedelta(seconds=secs / 2)
        events.append(ev("verify", at.isoformat(), id=ident, verde=True,
                         segundos=secs / 2))
    events.append(ev("run_end", at.isoformat()))
    return events


def quantile(values, pct):
    """An independent linear-interpolation percentile, for the expected values."""
    v = sorted(values)
    pos = (len(v) - 1) * pct / 100
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


TEN = [600 * i for i in range(1, 11)]  # 600 .. 6000 s; p20 = 1680, p80 = 4920, mean 3300


def test_the_percentile_interpolates_between_the_neighbours():
    check("p20 of 1..5 is 1.8", abs(t.percentile([1, 2, 3, 4, 5], 20) - 1.8) < 1e-9,
          str(t.percentile([1, 2, 3, 4, 5], 20)))
    check("p80 of 1..5 is 4.2", abs(t.percentile([5, 4, 3, 2, 1], 80) - 4.2) < 1e-9)
    check("one value is every percentile", t.percentile([7], 20) == 7 == t.percentile([7], 80))
    check("p20 of the ten known durations is 1680", t.percentile(TEN, 20) == 1680,
          str(t.percentile(TEN, 20)))
    check("p80 of the ten known durations is 4920", t.percentile(TEN, 80) == 4920,
          str(t.percentile(TEN, 80)))


def test_the_history_keeps_only_delivered_items_the_30_latest_and_counts_work_plus_build():
    events = delivered_history(TEN)
    check("ten delivered items, each work + build",
          sorted(t.history_durations([events])) == TEN, str(t.history_durations([events])))
    red = [
        ev("run_start", "2026-01-06T08:00:00"),
        ev("item_start", "2026-01-06T08:00:00", id="r1"),
        ev("item_end", "2026-01-06T08:10:00", id="r1", status="done", segundos=600),
        ev("verify", "2026-01-06T08:20:00", id="r1", verde=False, segundos=600),
        ev("item_start", "2026-01-06T08:30:00", id="r2"),
        ev("item_end", "2026-01-06T08:40:00", id="r2", status="blocked", segundos=600),
        ev("item_start", "2026-01-06T08:50:00", id="r3"),  # still open
    ]
    check("a red build, a blocked item and an open one are not delivered",
          t.history_durations([red]) == [], str(t.history_durations([red])))
    old = delivered_history([99999] * 8, start=datetime(2025, 6, 1), prefix="o")
    new = delivered_history([100] * 30, start=datetime(2026, 1, 5), prefix="n")
    got = t.history_durations([new, old])  # order of the ledgers does not matter
    check("30 latest by the end of the item: the 8 old ones fall out",
          got == [100] * 30, str(got))


def test_the_estimate_is_the_range_p20_p80_and_the_mean_times_the_items_left():
    now = datetime(2026, 12, 18, 10, 0)
    est = t.estimate(TEN, now, items_left=3)
    check("available with 10 items", est["available"], str(est))
    check("the item ends between now + p20 and now + p80",
          est["item_from"] == now + timedelta(seconds=1680)
          and est["item_to"] == now + timedelta(seconds=4920), str(est))
    check("the run ends at now + mean (3300) x 3 items left",
          est["run_end"] == now + timedelta(seconds=9900), str(est))
    check("no deadline: it does not miss one", est["misses_deadline"] is False, str(est))
    check("a deadline after the predicted end is met",
          t.estimate(TEN, now, 3, deadline=now + timedelta(hours=3))["misses_deadline"]
          is False)
    check("a deadline before the predicted end is missed",
          t.estimate(TEN, now, 3, deadline=now + timedelta(hours=2))["misses_deadline"]
          is True)
    check("nine items: no estimate", t.estimate(TEN[:9], now, 3)["available"] is False)
    check("the last item left counts at least one",
          t.estimate(TEN, now, 0)["run_end"] == now + timedelta(seconds=3300))


def test_the_estimate_lines_say_the_range_the_run_end_and_the_deadline():
    now = datetime(2026, 12, 18, 10, 0)
    lines = t.estimate_lines(t.estimate(TEN, now, 3), "a1", now)
    check("the item line carries the range",
          lines[0] == "estimate  a1 ends between 10:28 and 11:22", str(lines))
    check("the run line carries the end and the items left",
          lines[1] == "estimate  run ends about 12:45 (3 items left)", str(lines))
    check("no deadline line when it is met", len(lines) == 2, str(lines))
    late = t.estimate_lines(
        t.estimate(TEN, now, 3, deadline=now + timedelta(hours=2)), "a1", now)
    check("a missed deadline gets its own line",
          late[2] == "estimate  the queue does not finish before the deadline 12:00",
          str(late))
    one = t.estimate_lines(t.estimate(TEN, now, 1), "a1", now)
    check("one item left reads in the singular", "(1 item left)" in one[1], str(one))
    nine = t.estimate_lines(t.estimate(TEN[:9], now, 3), "a1", now)
    check("nine items: the panel says no estimate yet",
          len(nine) == 1 and nine[0].startswith("estimate  no estimate yet"), str(nine))


def _seed(root, durations):
    d = Path(root) / ".claude" / "programs" / "fila" / "until"
    d.mkdir(parents=True, exist_ok=True)
    import json
    (d / "2026-01-05-0800.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in delivered_history(durations)))
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "history"], cwd=root, check=True)


def _run(tmp, history, args):
    root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
    _seed(root, history)
    binv = fake_claude(tmp, WORKS)
    p, _ = run_until(root, binv, plan_of(root),
                     args + ["--verify", "true", "--no-analysis"],
                     extra_env={"COLUMNS": "100"})
    d = root / ".claude" / "programs" / "fila" / "until"
    ledger = sorted(d.glob("*.jsonl"))[-1]
    events = t.read_events(ledger)
    return p, ANSI.sub("", p.stdout + p.stderr), events


def _launch_blocks(out):
    during = out[:out.find("ended at")]
    lines = during.splitlines()
    idx = [i for i, l in enumerate(lines) if re.match(r"^\[\d\d:\d\d\] a\d ", l)]
    return ["\n".join(lines[a:b]) for a, b in zip(idx, idx[1:] + [len(lines)])]


def _at(text):
    return datetime.fromisoformat(text)


def test_the_launch_of_the_first_item_prints_the_range_and_the_run_end_of_the_history():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN, ["--for", "12h"])
        est = [e for e in events if e["evento"] == "estimativa"]
        check("one estimate per launch, three launches", [e["id"] for e in est] ==
              ["a1", "a2", "a3"], str(est))
        if len(est) != 3:
            return
        first = est[0]
        now = _at(first["agora"])
        within = lambda a, b: abs((a - b).total_seconds()) <= 1  # noqa: E731
        check("recorded: the history had 10 items", first["historico"] == 10, str(first))
        check("recorded: three items left", first["itens_restantes"] == 3, str(first))
        check("recorded: item from = launch + p20 (1680 s)",
              within(_at(first["item_de"]), now + timedelta(seconds=1680)), str(first))
        check("recorded: item to = launch + p80 (4920 s)",
              within(_at(first["item_ate"]), now + timedelta(seconds=4920)), str(first))
        check("recorded: run end = launch + 3300 x 3",
              within(_at(first["run_fim"]), now + timedelta(seconds=9900)), str(first))
        blocks = _launch_blocks(out)
        check("three launches on the screen", len(blocks) == 3, out[-1500:])
        if len(blocks) != 3:
            return
        run_start = _at(next(e for e in events if e["evento"] == "run_start")["quando"])
        lo = t.human_time(_at(first["item_de"]), run_start)
        hi = t.human_time(_at(first["item_ate"]), run_start)
        end = t.human_time(_at(first["run_fim"]), run_start)
        check("the first launch has a Time panel", "── Time" in blocks[0], blocks[0])
        check("it prints the item range",
              f"estimate  a1 ends between {lo} and {hi}" in blocks[0], blocks[0])
        check("it prints the run end",
              f"estimate  run ends about {end} (3 items left)" in blocks[0], blocks[0])
        check("12h of window: no deadline warning",
              "does not finish before the deadline" not in blocks[0], blocks[0])
        check("the run ends well", p.returncode == 0, out[-800:])


def test_the_launch_of_the_second_item_recalculates_from_the_real_time_of_the_first():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN, ["--for", "12h"])
        est = [e for e in events if e["evento"] == "estimativa"]
        if len(est) != 3:
            check("three estimates", False, str(est))
            return
        items, _run_ = t.measure(events)
        a1 = next(r for r in items if r["name"] == "a1")
        real = a1["work"] + (a1["build"] or 0)
        durations = TEN + [real]
        second = est[1]
        now = _at(second["agora"])
        within = lambda a, b: abs((a - b).total_seconds()) <= 1  # noqa: E731
        check("the history now has 11 items (a1 closed)", second["historico"] == 11,
              str(second))
        check("two items left", second["itens_restantes"] == 2, str(second))
        check("item from = launch + p20 of the 11 durations",
              within(_at(second["item_de"]), now + timedelta(seconds=quantile(durations, 20))),
              f"{second} real={real}")
        check("item to = launch + p80 of the 11 durations",
              within(_at(second["item_ate"]), now + timedelta(seconds=quantile(durations, 80))),
              str(second))
        mean = sum(durations) / len(durations)
        check("run end = launch + mean of the 11 x 2 items left",
              within(_at(second["run_fim"]), now + timedelta(seconds=mean * 2)), str(second))
        check("the estimate changed with the first item's real time",
              second["item_de"] != est[0]["item_de"] or second["run_fim"] != est[0]["run_fim"])
        blocks = _launch_blocks(out)
        if len(blocks) == 3:
            check("the second launch shows the real a1 and the new estimate",
                  "a1" in blocks[1] and "estimate  a2 ends between" in blocks[1]
                  and "(2 items left)" in blocks[1], blocks[1])


def test_with_nine_items_in_the_history_the_panel_says_no_estimate_yet():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN[:9], ["--for", "12h"])
        blocks = _launch_blocks(out)
        check("the first launch says no estimate yet",
              bool(blocks) and "no estimate yet" in blocks[0], str(blocks[:1]))
        check("...and prints no range", "ends between" not in out.split("ended at")[0]
              .split("a2")[0], out[:1500])
        est = [e for e in events if e["evento"] == "estimativa"]
        check("the record says it was not available",
              bool(est) and est[0]["disponivel"] is False and est[0]["historico"] == 9,
              str(est[:1]))
        check("the run ends well", p.returncode == 0, out[-800:])


def test_a_deadline_before_the_predicted_end_says_the_queue_does_not_finish():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN, ["--for", "2h"])  # predicted 2h45 of work
        blocks = _launch_blocks(out)
        check("the first launch says the queue does not finish before the deadline",
              bool(blocks) and "does not finish before the deadline" in blocks[0],
              str(blocks[:1]))
        est = [e for e in events if e["evento"] == "estimativa"]
        check("the record carries the verdict",
              bool(est) and est[0]["perde_prazo"] is True and est[0]["prazo"],
              str(est[:1]))
        check("the run ends well", p.returncode == 0, out[-800:])


def test_the_final_panel_has_no_forecast_only_real_times():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN, ["--for", "12h"])
        end = out[out.find("ended at"):]
        check("the final screen still has the Time panel", "── Time" in end, end[-1200:])
        check("...with no estimate line", "estimate" not in end[end.find("── Time"):],
              end[end.find("── Time"):][:800])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
