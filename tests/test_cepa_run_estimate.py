#!/usr/bin/env python3
"""CS-7 of docs/spec/tempos-do-run.md: during the run, the `Time` panel shows the
completion estimate of the item in progress and of the whole run.

  - item: the median of the duration (work plus builds) of the 30 latest delivered
    items of the repo, added to the launch, with the typical error beside it;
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


TEN = [600 * i for i in range(1, 11)]  # 600 .. 6000 s; median 3300, typical error 1500, p20 = 1680, p80 = 4920, mean 3300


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


def test_the_estimate_is_the_median_with_its_error_and_the_mean_times_the_items_left():
    now = datetime(2026, 12, 18, 10, 0)
    est = t.estimate(TEN, now, items_left=3)
    check("available with 10 items", est["available"], str(est))
    check("the item ends at now + median (3300), typical error 1500 s",
          est["item_at"] == now + timedelta(seconds=3300)
          and est["typical_error"] == 1500, str(est))
    check("the old p20/p80 range is gone",
          "item_from" not in est and "item_to" not in est, str(est))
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


def test_the_estimate_computes_the_median_and_the_typical_error_of_the_history():
    """CS-5 of docs/spec/estimativa-do-run-por-bloco.md: `_run_times.estimate`
    holds the arithmetic: `item_at` is now plus the median of the history and
    `typical_error` is the median of |duration - median|, in seconds.

    The history is lopsided and unsorted so near-misses fail. Worked by hand,
    sorted: 300 420 480 900 1500 1620 2400 3000 5400 24360 (ten values).
      median = (1500 + 1620) / 2 = 1560 (the mean, 4038, is far above it)
      |v - 1560| sorted: 60 60 660 840 1080 1140 1260 1440 3840 22800
      typical error = (1080 + 1140) / 2 = 1110
      the median of |v - mean| is (2538 + 3138) / 2 = 2838, not 1110; the mean
      absolute deviation and the p80 - p20 spread differ from it too.
    """
    now = datetime(2026, 12, 18, 10, 0)
    history = [2400, 300, 24360, 1620, 900, 5400, 480, 3000, 1500, 420]
    mean = sum(history) / len(history)
    est = t.estimate(history, now, 3)
    check("the history is the ten known values, mean 4038 (not the median)",
          len(history) == 10 and mean == 4038 and est["mean"] == 4038, str(est))
    check("the item ends at now + the median (1560 s)",
          est["item_at"] == now + timedelta(seconds=1560), str(est["item_at"]))
    check("the item does not end at now + the mean",
          est["item_at"] != now + timedelta(seconds=mean))
    check("the typical error is the median of |v - median|: 1110 s",
          est["typical_error"] == 1110, str(est["typical_error"]))
    check("the typical error is a number of seconds, not a timedelta",
          isinstance(est["typical_error"], (int, float))
          and not isinstance(est["typical_error"], timedelta))
    around_mean = quantile([abs(v - mean) for v in history], 50)
    check("it is not the median of |v - mean| (2838 s)",
          around_mean == 2838 and est["typical_error"] != around_mean)
    mad = sum(abs(v - mean) for v in history) / len(history)
    check("it is not the mean absolute deviation",
          est["typical_error"] != mad, str(mad))
    check("it is not the p80 - p20 spread",
          est["typical_error"] != quantile(history, 80) - quantile(history, 20))
    check("the history order does not change it",
          t.estimate(sorted(history), now, 3)["typical_error"] == 1110
          and t.estimate(sorted(history), now, 3)["item_at"] == est["item_at"])
    sym = t.estimate(TEN, now, 3)
    check("symmetric ten: the item ends at now + 3300 s",
          sym["item_at"] == now + timedelta(seconds=3300), str(sym["item_at"]))
    check("symmetric ten: the typical error is 1500 s",
          sym["typical_error"] == 1500, str(sym["typical_error"]))


def test_the_estimate_lines_say_the_range_the_run_end_and_the_deadline():
    now = datetime(2026, 12, 18, 10, 0)
    lines = t.estimate_lines(t.estimate(TEN, now, 3), "a1", now)
    check("the item line carries the median time and the typical error",
          lines[0] == "estimate  a1 ends about 10:55 (typical error 25min, last 10 items)",
          str(lines))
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
        check("a single-queue run records no `fila` in any estimate",
              all("fila" not in e for e in est), str(est))
        check("recorded: three items left", first["itens_restantes"] == 3, str(first))
        check("recorded: item predicted = launch + median (3300 s)",
              within(_at(first["item_previsto"]), now + timedelta(seconds=3300)), str(first))
        check("recorded: typical error = 1500 s",
              first["erro_tipico_seg"] == 1500, str(first))
        check("recorded: run end = launch + 3300 x 3",
              within(_at(first["run_fim"]), now + timedelta(seconds=9900)), str(first))
        blocks = _launch_blocks(out)
        check("three launches on the screen", len(blocks) == 3, out[-1500:])
        if len(blocks) != 3:
            return
        run_start = _at(next(e for e in events if e["evento"] == "run_start")["quando"])
        at = t.human_time(now + timedelta(seconds=3300), run_start)
        end = t.human_time(_at(first["run_fim"]), run_start)
        check("the first launch has a Time panel", "── Time" in blocks[0], blocks[0])
        check("it prints the item time and the typical error",
              f"estimate  a1 ends about {at} (typical error 25min, last 10 items)"
              in blocks[0], blocks[0])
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
        median = quantile(durations, 50)
        error = quantile([abs(v - median) for v in durations], 50)
        check("item predicted = launch + median of the 11 durations",
              within(_at(second["item_previsto"]), now + timedelta(seconds=median)),
              f"{second} real={real}")
        check("typical error = median of |duration - median| of the 11 durations",
              abs(second["erro_tipico_seg"] - error) <= 0.05, f"{second} want {error}")
        mean = sum(durations) / len(durations)
        check("run end = launch + mean of the 11 x 2 items left",
              within(_at(second["run_fim"]), now + timedelta(seconds=mean * 2)), str(second))
        check("the estimate changed with the first item's real time",
              second["erro_tipico_seg"] != est[0]["erro_tipico_seg"] or second["run_fim"] != est[0]["run_fim"])
        blocks = _launch_blocks(out)
        if len(blocks) == 3:
            check("the second launch shows the real a1 and the new estimate",
                  "a1" in blocks[1] and "estimate  a2 ends about" in blocks[1]
                  and "(2 items left)" in blocks[1], blocks[1])


def test_with_nine_items_in_the_history_the_panel_says_no_estimate_yet():
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, TEN[:9], ["--for", "12h"])
        blocks = _launch_blocks(out)
        check("the first launch says no estimate yet",
              bool(blocks) and "no estimate yet" in blocks[0], str(blocks[:1]))
        check("...and prints no item line", "ends about" not in out.split("ended at")[0]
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


# ---------------------------------------------------------------------------
# Closing the proof survivors (docs/proof/CS-7): irregular histories, the whole
# `estimativa` event, the boundary of the deadline and the wiring in cepa-run.

IRREGULAR = [37, 120, 4100, 95, 880, 15, 2600, 310, 7300, 51, 1999, 640]


def _items_done(secs_list, at="2026-01-05T08:00:00", prefix="s", fila=None):
    """One ledger whose delivered items all END at the same instant `at`
    (item_end only, so work = the seconds), one per entry of `secs_list`."""
    events = []
    for i, secs in enumerate(secs_list, 1):
        ident = f"{prefix}{i}"
        extra = {"fila": fila} if fila else {}
        events.append(ev("item_start", at, id=ident, **extra))
        events.append(ev("item_end", at, id=ident, status="done", segundos=secs,
                         **extra))
    return events


def test_the_history_breaks_a_tie_of_end_times_by_the_order_of_the_record():
    # 31 items ending at the same instant: the oldest by the record's order (the
    # first, 1 s) is the one that falls out, not the largest or the smallest.
    secs = [1] + [1000 + 7 * i for i in range(30)]
    got = t.history_durations([_items_done(secs)])
    check("the 30 kept are the last 30 of the record, in its order",
          got == secs[1:], str(got))


def test_an_item_with_no_end_time_is_the_oldest_of_the_history():
    undated = [ev("item_start", "2026-01-05T08:00:00", id="u1"),
               {"evento": "item_end", "id": "u1", "status": "done", "segundos": 5}]
    dated = _items_done([100 + i for i in range(30)], at="2026-01-06T08:00:00")
    got = t.history_durations([undated, dated])
    check("30 dated items push the undated one out", got == [100 + i for i in range(30)],
          str(got))
    few = t.history_durations([undated, _items_done([100, 200])])
    check("with room, the undated one is kept, before the dated ones",
          few == [5, 100, 200], str(few))


def test_stamps_with_an_offset_are_compared_as_local_wall_time():
    import os
    import time
    old = os.environ.get("TZ")
    os.environ["TZ"] = "Etc/GMT+3"  # UTC-3, a fixed offset
    time.tzset()
    try:
        # 12:00+00:00 is 09:00 local: older than the naive 10:00, newer than 08:00.
        aware = _items_done([111], at="2026-01-05T12:00:00+00:00", prefix="a")
        naive = _items_done([222], at="2026-01-05T10:00:00", prefix="n")
        early = _items_done([333], at="2026-01-05T08:00:00", prefix="e")
        got = t.history_durations([naive, aware, early])
        check("mixed offset and naive stamps sort without error, by local time",
              got == [333, 111, 222], str(got))
        check("one slot keeps the newest by local time",
              t.history_durations([naive, aware, early], limit=1) == [222])
    finally:
        if old is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = old
        time.tzset()


def test_a_retried_item_keeps_the_rows_and_their_keys_in_step():
    events = [
        ev("run_start", "2026-01-05T08:00:00"),
        ev("item_start", "2026-01-05T08:00:00", id="a1"),
        ev("item_end", "2026-01-05T08:10:00", id="a1", status="done", segundos=600),
        ev("verify", "2026-01-05T08:20:00", id="a1", verde=False, segundos=600),
        ev("item_start", "2026-01-05T08:21:00", id="a1"),  # second attempt
        ev("item_end", "2026-01-05T08:31:00", id="a1", status="blocked", segundos=600),
        ev("item_start", "2026-01-05T08:32:00", id="a2"),
        ev("item_end", "2026-01-05T08:42:00", id="a2", status="done", segundos=420),
        ev("verify", "2026-01-05T08:44:00", id="a2", verde=True, segundos=80),
    ]
    got = t.history_durations([events])
    check("only a2 was delivered, worth 420 + 80", got == [500], str(got))


def test_the_percentile_of_an_irregular_history_interpolates():
    seven = [1000, 20, 300, 10, 200, 90, 50]  # sorted: 10 20 50 90 200 300 1000
    check("p20 sits at position 1.2: 20 + 0.2 x 30 = 26",
          abs(t.percentile(seven, 20) - 26) < 1e-9, str(t.percentile(seven, 20)))
    check("p80 sits at position 4.8: 200 + 0.8 x 100 = 280",
          abs(t.percentile(seven, 80) - 280) < 1e-9, str(t.percentile(seven, 80)))


def test_the_run_estimate_uses_the_mean_not_the_median_and_the_deadline_is_exact():
    now = datetime(2026, 12, 18, 10, 0)
    hist = [100] * 9 + [10000]  # mean 1090, median 100
    est = t.estimate(hist, now, 2)
    check("run end = now + mean (1090) x 2", est["run_end"] == now + timedelta(seconds=2180)
          and est["mean"] == 1090, str(est))
    end = est["run_end"]
    check("a deadline exactly at the predicted end is met",
          t.estimate(hist, now, 2, deadline=end)["misses_deadline"] is False)
    check("a deadline one second before it is missed",
          t.estimate(hist, now, 2, deadline=end - timedelta(seconds=1))["misses_deadline"]
          is True)
    check("a deadline one second after it is met",
          t.estimate(hist, now, 2, deadline=end + timedelta(seconds=1))["misses_deadline"]
          is False)


def test_the_no_estimate_line_is_exact_and_the_dates_follow_the_run_start():
    now = datetime(2026, 12, 18, 10, 0)
    nine = t.estimate_lines(t.estimate(TEN[:9], now, 3), "a1", now)
    check("the no-estimate line says 9 of 10", nine == [
        "estimate  no estimate yet (9 of 10 delivered items needed in the history "
        "of this repo)"], str(nine))
    origin = datetime(2026, 12, 17, 22, 0)  # the run started the day before
    lines = t.estimate_lines(
        t.estimate(TEN, now, 3, deadline=now + timedelta(hours=2)), "a1", origin)
    check("every time of the estimate carries the date when the day differs",
          lines == ["estimate  a1 ends about 18/12 10:55 (typical error 25min, last 10 items)",
                    "estimate  run ends about 18/12 12:45 (3 items left)",
                    "estimate  the queue does not finish before the deadline 18/12 12:00"],
          str(lines))


def test_the_whole_estimativa_event_is_pinned():
    now = datetime(2026, 12, 18, 10, 0, 0)
    hist = [100, 250, 1000] * 3 + [7]  # mean 2757 / 10 = 275.7 ... see below
    est = t.estimate(hist, now, 3, deadline=datetime(2026, 12, 18, 10, 5))
    mean = sum(hist) / 10
    want = {"evento": "estimativa", "id": "a1", "disponivel": True, "historico": 10,
            "agora": "2026-12-18T10:00:00", "itens_restantes": 3,
            "item_previsto": (now + timedelta(seconds=t.percentile(hist, 50))
                              ).isoformat(timespec="seconds"),
            "erro_tipico_seg": round(t.percentile(
                [abs(v - t.percentile(hist, 50)) for v in hist], 50), 1),
            "run_fim": (now + timedelta(seconds=mean * 3)).isoformat(timespec="seconds"),
            "media_seg": round(mean, 1),
            "prazo": "2026-12-18T10:05:00", "perde_prazo": True}
    check("the event has exactly these fields", t.estimate_event(est, "a1") == want,
          f"{t.estimate_event(est, 'a1')} vs {want}")
    frac = t.estimate_event(t.estimate([99.74] * 4 + [100] * 2 + [100.26] * 4, now, 1), "a1")
    check("erro_tipico_seg is written to one decimal, like media_seg",
          frac["erro_tipico_seg"] == 0.3, str(frac))
    hist2 = [101, 202, 303, 404, 505, 606, 707, 808, 909, 1013]  # mean 555.8
    est2 = t.estimate(hist2, now, 1)
    ev2 = t.estimate_event(est2, "a1", fila="q")
    odd = t.estimate([101, 202, 303, 404, 505, 606, 707, 808, 909, 1012.5], now, 1)
    check("a mean of 555.75 is written as 555.8 (one decimal), not as is",
          odd["mean"] == 555.75
          and t.estimate_event(odd, "a1")["media_seg"] == 555.8,
          str(t.estimate_event(odd, "a1")))
    check("media_seg is rounded to one decimal", ev2["media_seg"] == 555.8
          and ev2["fila"] == "q" and ev2["disponivel"] is True
          and ev2["prazo"] is None and ev2["perde_prazo"] is False, str(ev2))
    off = t.estimate_event(t.estimate(hist2[:4], now, 1), "a1", fila="q")
    check("unavailable: only the identity, the verdict and the history size",
          off == {"evento": "estimativa", "id": "a1", "fila": "q",
                  "disponivel": False, "historico": 4}, str(off))
    off2 = t.estimate_event(t.estimate(hist2[:4], now, 1), "a1")
    check("no fila in a single-queue run", off2 == {
        "evento": "estimativa", "id": "a1", "disponivel": False, "historico": 4},
          str(off2))


def _repo_with_history(tmp, durations, name="repo"):
    import json
    root = build_repo(tmp, [item("a1")], name=name)
    d = root / ".claude" / "programs" / "fila" / "until"
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-01-05-0800.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in delivered_history(durations)))
    return root, d


def test_the_forecast_adds_the_current_ledger_and_skips_an_unreadable_record():
    import json
    from test_cepa_until import _until_module
    mod = _until_module()
    with tempfile.TemporaryDirectory() as tmp:
        root, d = _repo_with_history(tmp, TEN)
        (d / "2026-01-06-0800.jsonl").write_bytes(b"\xff\xfe not utf-8 \xff\n")
        # The current ledger lives outside every folder `run_ledgers` lists.
        cur = Path(tmp) / "elsewhere.jsonl"
        cur.write_text("".join(json.dumps(e) + "\n" for e in
                               delivered_history([555], start=datetime(2026, 12, 1, 8, 0),
                                                 prefix="c")))
        now = datetime(2026, 12, 18, 10, 0)
        est = mod.forecast_of(cur, root, "a2", None, 2, None, now=now)
        check("the unreadable record is skipped and the current ledger is in: 11 items",
              est["available"] and est["history"] == 11, str(est))
        check("...and the arithmetic is over those 11 durations",
              est["mean"] == (sum(TEN) + 555) / 11, str(est))
        missing = Path(tmp) / "not-written-yet.jsonl"
        est2 = mod.forecast_of(missing, root, "a1", None, 2, None, now=now)
        check("a current ledger that does not exist yet is no history, not an error",
              est2["history"] == 10, str(est2))


def test_the_panel_reads_its_dates_from_the_run_start_and_records_the_fila():
    import contextlib
    import io
    import json
    from test_cepa_until import _until_module
    mod = _until_module()
    with tempfile.TemporaryDirectory() as tmp:
        ledger = Path(tmp) / "run.jsonl"
        ledger.write_text("".join(json.dumps(e) + "\n" for e in [
            ev("run_start", "2026-12-17T23:50:00"),
            ev("item_start", "2026-12-17T23:51:00", id="a1", fila="q"),
            ev("item_end", "2026-12-17T23:55:00", id="a1", status="done", segundos=240),
            ev("verify", "2026-12-17T23:58:00", id="a1", verde=True, segundos=180)]))
        now = datetime(2026, 12, 18, 0, 10)
        est = t.estimate(TEN, now, 3)
        logged = []
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            mod.show_time_panel(ledger, logged.append, launching="a2",
                                forecast=("a2", "q", est))
        out = buf.getvalue()
        check("the times of the day after the run start carry their date",
              "estimate  a2 ends about 18/12 01:05 (typical error 25min, last 10 items)" in out
              and "estimate  run ends about 18/12 02:55 (3 items left)" in out, out)
        check("the event recorded is the whole one, with the fila",
              logged == [t.estimate_event(est, "a2", "q")]
              and logged[0]["fila"] == "q", str(logged))


def _estimates(events):
    return [e for e in events if e["evento"] == "estimativa"]


def test_an_orphan_in_progress_item_counts_as_left():
    with tempfile.TemporaryDirectory() as tmp:
        orphan = dict(item("a1", status="in_progress"),
                      claimed_by={"session_id": "morta", "pid": 1,
                                  "hostname": "outra-maquina", "cwd": "/nao/existe",
                                  "branch": "until/old",
                                  "started_at": "2026-01-01T00:00:00+00:00"})
        root = build_repo(tmp, [orphan, item("a2"), item("a3")])
        _seed(root, TEN)
        binv = fake_claude(tmp, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "12h", "--verify", "true", "--no-analysis"],
                         extra_env={"COLUMNS": "100"})
        d = root / ".claude" / "programs" / "fila" / "until"
        events = t.read_events(sorted(d.glob("*.jsonl"))[-1])
        est = _estimates(events)
        check("the run took the orphan first", est and est[0]["id"] == "a1",
              str(est[:1]) + (p.stdout + p.stderr)[-600:])
        check("2 pending + the orphan = 3 items left at its launch",
              bool(est) and est[0]["itens_restantes"] == 3, str(est[:1]))


def test_a_plan_item_with_no_status_is_pending_not_an_orphan():
    with tempfile.TemporaryDirectory() as tmp:
        bare = item("a1")
        del bare["status"]
        root = build_repo(tmp, [bare])
        _seed(root, TEN)
        binv = fake_claude(tmp, WORKS)
        run_until(root, binv, plan_of(root),
                  ["--for", "12h", "--verify", "true", "--no-analysis"],
                  extra_env={"COLUMNS": "100"})
        d = root / ".claude" / "programs" / "fila" / "until"
        est = _estimates(t.read_events(sorted(d.glob("*.jsonl"))[-1]))
        check("one pending item, nothing added for it: 1 item left",
              bool(est) and est[0]["itens_restantes"] == 1, str(est[:1]))


def test_an_estimate_that_fails_never_stops_the_launch():
    import json
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        _seed(root, TEN)
        d = root / ".claude" / "programs" / "fila" / "until"
        # valid JSON the arithmetic cannot take: an id that is a list
        (d / "2026-01-04-0800.jsonl").write_text(json.dumps(
            ev("item_start", "2026-01-04T08:00:00", id=["x"])) + "\n")
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "bad record"], cwd=root, check=True)
        binv = fake_claude(tmp, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "12h", "--verify", "true", "--no-analysis"],
                         extra_env={"COLUMNS": "100"})
        out = ANSI.sub("", p.stdout + p.stderr)
        events = t.read_events(sorted(d.glob("*.jsonl"))[-1])
        check("the run ends well anyway", p.returncode == 0, out[-1200:])
        check("both items were delivered",
              len([e for e in events if e["evento"] == "item_end"
                   and e.get("status") == "done"]) == 2, str(events)[-800:])
        check("no estimate was recorded and no estimate line printed",
              _estimates(events) == [] and "estimate  " not in out, out[-1200:])


def test_under_all_the_estimate_records_the_queue_of_the_item():
    import json
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        root, paths = al._repo(tmp, {"a": [item("a1")], "b": [item("b1")]})
        d = root / ".claude" / "queues" / "a" / "until"
        d.mkdir(parents=True)
        (d / "2026-01-05-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in delivered_history(TEN)))
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "history"], cwd=root, check=True)
        p, _ = al._run(tmp, root, ["--all", "--for", "12h", "--no-verify",
                                   "--no-analysis"], via_launcher=False,
                       claude_body=al.DONE_IN_ITS_QUEUE)
        ledgers = sorted((root / ".claude" / "queues" / "_all" / "until").glob("*.jsonl"))
        events = t.read_events(ledgers[-1]) if ledgers else []
        est = _estimates(events)
        check("one estimate per launch, each naming its queue",
              [(e["id"], e.get("fila")) for e in est] == [("a1", "a"), ("b1", "b")],
              str(est) + (p.stdout + p.stderr)[-800:])
        shown = ANSI.sub("", p.stdout)
        check("the panel names the item as queue/id under --all",
              "estimate  a/a1 ends about" in shown
              and "estimate  b/b1 ends about" in shown, shown[-1500:])
        check("the history had the 10 seeded items (+ a1 for the second)",
              [e["historico"] for e in est] == [10, 11], str(est))


def test_with_block_the_run_end_counts_only_the_open_items_of_the_block():
    """CS-1 of docs/spec/estimativa-do-run-por-bloco.md: `cepa run --block B` on a
    queue of 30 pending items, 4 of them in block B, says `(4 items left)` at the
    first launch, with the run end = launch + mean x 4. Before, it counted the 30
    pending items of the whole queue."""
    import json
    import test_cepa_run_block as rb
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"a{i}", "A") for i in range(1, 27)]
                  + [(f"b{i}", "B") for i in range(1, 5)])
        root, _path = rb._repo(tmp, layout)
        d = root / ".claude" / "queues" / "fila" / "until"
        d.mkdir(parents=True)
        (d / "2026-01-05-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in delivered_history(TEN)))
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "history"], cwd=root, check=True)
        body = rb.DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'B'")
        p, _calls = al._run(tmp, root, ["fila", "--block", "B", "--for", "12h",
                                        "--no-verify", "--no-analysis"],
                            claude_body=body)
        out = ANSI.sub("", p.stdout + p.stderr)
        ledgers = sorted(d.glob("*.jsonl"))
        events = t.read_events(ledgers[-1]) if ledgers else []
        est = _estimates(events)
        check("the run launched the 4 items of block B, b1 first",
              [e["id"] for e in est] == ["b1", "b2", "b3", "b4"],
              str(est) + out[-1200:])
        if not est:
            return
        first = est[0]
        check("recorded: 4 items left at the first launch, not 30",
              first["itens_restantes"] == 4, str(first))
        now = _at(first["agora"])
        check("recorded: run end = launch + mean (3300) x 4",
              abs((_at(first["run_fim"]) - (now + timedelta(seconds=13200)))
                  .total_seconds()) <= 1, str(first))
        run_start = _at(next(e for e in events if e["evento"] == "run_start")["quando"])
        end = t.human_time(_at(first["run_fim"]), run_start)
        check("the first launch prints the run end with 4 items left",
              f"estimate  run ends about {end} (4 items left)" in out, out[-2000:])
        check("no launch counts the whole queue", "(30 items left)" not in out
              and "(29 items left)" not in out, out[-2000:])
        check("the items left go down with the block: 4, 3, 2, 1",
              [e["itens_restantes"] for e in est] == [4, 3, 2, 1], str(est))


def test_with_block_the_items_left_are_pending_and_in_progress_not_blocked_nor_dropped():
    """CS-1, the rule of the spec's 'Decided without asking': with `--block`, the
    items left count the block's `pending` and `in_progress` (an orphan the run
    takes counts once), not `blocked` nor `dropped`. Block B: b1 orphan
    `in_progress`, b2..b4 pending, b5 blocked, b6 dropped = 4 items left."""
    import json
    import yaml
    import test_cepa_run_block as rb
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"a{i}", "A") for i in range(1, 4)]
                  + [(f"b{i}", "B") for i in range(1, 7)])
        root, path = rb._repo(tmp, layout)
        plan = yaml.safe_load(path.read_text())
        by_id = {it["id"]: it for it in plan["items"]}
        by_id["b1"].update(status="in_progress", claimed_by={
            "session_id": "morta", "pid": 1, "hostname": "outra-maquina",
            "cwd": "/nao/existe", "branch": "until/old",
            "started_at": "2026-01-01T00:00:00+00:00"})
        by_id["b5"].update(status="blocked", evidence="travado de antes")
        by_id["b6"].update(status="dropped", evidence="não será feito")
        path.write_text(yaml.safe_dump(plan, allow_unicode=True, sort_keys=False))
        d = root / ".claude" / "queues" / "fila" / "until"
        d.mkdir(parents=True)
        (d / "2026-01-05-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in delivered_history(TEN)))
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "history"], cwd=root, check=True)
        body = rb.DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'B'")
        p, _calls = al._run(tmp, root, ["fila", "--block", "B", "--for", "12h",
                                        "--no-verify", "--no-analysis"],
                            claude_body=body)
        out = ANSI.sub("", p.stdout + p.stderr)
        ledgers = sorted(d.glob("*.jsonl"))
        est = _estimates(t.read_events(ledgers[-1]) if ledgers else [])
        check("the run took the orphan b1 first",
              bool(est) and est[0]["id"] == "b1", str(est[:1]) + out[-1200:])
        check("orphan + 3 pending = 4 items left; blocked and dropped not counted",
              bool(est) and est[0]["itens_restantes"] == 4, str(est[:1]))
        check("the screen says (4 items left) at the first launch",
              "(4 items left)" in out, out[-2000:])


def test_with_two_blocks_the_items_left_are_the_sum_of_the_named_blocks():
    """CS-2 of docs/spec/estimativa-do-run-por-bloco.md: `cepa run --block A,B` on
    a queue with 3 open items in block A, 2 in B and 10 outside them (block C,
    first in queue order) says `(5 items left)` at the first launch: the sum of
    the named blocks, not the 15 pending items of the whole queue."""
    import json
    import test_cepa_run_block as rb
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"c{i}", "C") for i in range(1, 11)]
                  + [(f"a{i}", "A") for i in range(1, 4)]
                  + [(f"b{i}", "B") for i in range(1, 3)])
        root, _path = rb._repo(tmp, layout, blocks=rb.BLOCKS_ABC)
        d = root / ".claude" / "queues" / "fila" / "until"
        d.mkdir(parents=True)
        (d / "2026-01-05-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in delivered_history(TEN)))
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "history"], cwd=root, check=True)
        body = rb.DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'A,B'")
        p, _calls = al._run(tmp, root, ["fila", "--block", "A,B", "--for", "12h",
                                        "--no-verify", "--no-analysis"],
                            claude_body=body)
        out = ANSI.sub("", p.stdout + p.stderr)
        ledgers = sorted(d.glob("*.jsonl"))
        events = t.read_events(ledgers[-1]) if ledgers else []
        est = _estimates(events)
        check("the run launched the 5 items of blocks A and B, in queue order",
              [e["id"] for e in est] == ["a1", "a2", "a3", "b1", "b2"],
              str(est) + out[-1200:])
        if not est:
            return
        first = est[0]
        check("recorded: 5 items left at the first launch, not 15",
              first["itens_restantes"] == 5, str(first))
        now = _at(first["agora"])
        check("recorded: run end = launch + mean (3300) x 5",
              abs((_at(first["run_fim"]) - (now + timedelta(seconds=16500)))
                  .total_seconds()) <= 1, str(first))
        check("the first launch prints (5 items left)",
              "(5 items left)" in out, out[-2000:])
        check("no launch counts the whole queue",
              "(15 items left)" not in out and "(14 items left)" not in out,
              out[-2000:])
        check("the items left go down across both blocks: 5, 4, 3, 2, 1",
              [e["itens_restantes"] for e in est] == [5, 4, 3, 2, 1], str(est))


def test_with_block_the_launch_line_shows_the_block_not_the_whole_queue():
    """CS-3 of docs/spec/estimativa-do-run-por-bloco.md: `cepa run --block B` with
    4 pending of 4 in block B (and 26 more outside it) prints `block B: 4 pending
    of 4` on the launch line, not `queue: 30 pending, 0 done`. A done item of
    the block counts in the total only (`3 pending of 4`); `--block A,B` names
    each block; without `--block` the line stays the whole queue's."""
    import test_cepa_run_block as rb
    import test_cepa_until_all as al

    def launch_line(out):
        return next((ln for ln in out.splitlines() if "1st item:" in ln), "")

    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"a{i}", "A") for i in range(1, 27)]
                  + [(f"b{i}", "B") for i in range(1, 5)])
        root, path = rb._repo(tmp, layout)
        args = ["--for", "12h", "--dry-run", "--no-verify", "--no-analysis"]
        p, _ = al._run(tmp, root, ["fila", "--block", "B", *args])
        line = launch_line(ANSI.sub("", p.stdout + p.stderr))
        check("--block B: the launch line says `block B: 4 pending of 4`",
              "block B: 4 pending of 4" in line, line or p.stdout[-1200:])
        check("--block B: the launch line does not count the whole queue",
              "queue: 30 pending" not in line, line)
        p, _ = al._run(tmp, root, ["fila", "--block", "A,B", *args])
        line = launch_line(ANSI.sub("", p.stdout + p.stderr))
        check("--block A,B: each named block on the launch line",
              "block A: 26 pending of 26" in line
              and "block B: 4 pending of 4" in line, line)
        p, _ = al._run(tmp, root, ["fila", *args])
        line = launch_line(ANSI.sub("", p.stdout + p.stderr))
        check("without --block the launch line is the whole queue's",
              "queue: 30 pending, 0 done" in line and "block " not in line, line)
        rb._edit_plan(root, path, lambda it: it["b1"].update(
            status="done", evidence="feito"))
        p, _ = al._run(tmp, root, ["fila", "--block", "B", *args])
        line = launch_line(ANSI.sub("", p.stdout + p.stderr))
        check("a done item of the block: `block B: 3 pending of 4`",
              "block B: 3 pending of 4" in line, line)

    # The count rule of the spec: `pending` and `in_progress` count, `blocked`
    # does not (but stays in the total). Block B: b1 orphan `in_progress`,
    # b2 blocked, b3 and b4 pending = `3 pending of 4`.
    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"a{i}", "A") for i in range(1, 4)]
                  + [(f"b{i}", "B") for i in range(1, 5)])
        root, path = rb._repo(tmp, layout)
        rb._edit_plan(root, path, lambda it: (
            it["b1"].update(status="in_progress", claimed_by={
                "session_id": "morta", "pid": 1, "hostname": "outra-maquina",
                "cwd": "/nao/existe", "branch": "until/old",
                "started_at": "2026-01-01T00:00:00+00:00"}),
            it["b2"].update(status="blocked", evidence="travado de antes")))
        p, _ = al._run(tmp, root, ["fila", "--block", "B", "--for", "12h",
                                   "--dry-run", "--no-verify", "--no-analysis"])
        line = launch_line(ANSI.sub("", p.stdout + p.stderr))
        check("in_progress counts, blocked does not: `block B: 3 pending of 4`",
              "block B: 3 pending of 4" in line, line or p.stdout[-1200:])


def test_the_estimativa_event_records_the_predicted_time_and_the_typical_error():
    """CS-6 of docs/spec/estimativa-do-run-por-bloco.md: after a `--block B` launch
    (4 open items in B, 26 outside) the ledger's `estimativa` event carries
    `item_previsto` (launch + median, the HH:MM the panel prints), `erro_tipico_seg`
    (the typical error in seconds, the panel's `typical error` before its rounding
    to the minute) and `itens_restantes` = the block's 4, and no `item_de` /
    `item_ate` (the old p20/p80 range)."""
    import json
    import test_cepa_run_block as rb
    import test_cepa_until_all as al
    with tempfile.TemporaryDirectory() as tmp:
        layout = ([(f"a{i}", "A") for i in range(1, 27)]
                  + [(f"b{i}", "B") for i in range(1, 5)])
        root, _path = rb._repo(tmp, layout)
        d = root / ".claude" / "queues" / "fila" / "until"
        d.mkdir(parents=True)
        (d / "2026-01-05-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in delivered_history(TEN)))
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "history"], cwd=root, check=True)
        body = rb.DONE_IN_BLOCK_A.replace("'--block', 'A'", "'--block', 'B'")
        p, _calls = al._run(tmp, root, ["fila", "--block", "B", "--for", "12h",
                                        "--no-verify", "--no-analysis"],
                            claude_body=body)
        out = ANSI.sub("", p.stdout + p.stderr)
        ledgers = sorted(d.glob("*.jsonl"))
        events = t.read_events(ledgers[-1]) if ledgers else []
        est = _estimates(events)
        check("the run launched the 4 items of block B",
              [e["id"] for e in est] == ["b1", "b2", "b3", "b4"],
              str(est) + out[-1200:])
        if not est:
            return
        first = est[0]
        check("no event keeps the old p20/p80 keys",
              all("item_de" not in e and "item_ate" not in e for e in est), str(est))
        check("the first event has the predicted time and the typical error",
              "item_previsto" in first and "erro_tipico_seg" in first, str(first))
        if "item_previsto" not in first or "erro_tipico_seg" not in first:
            return
        now = _at(first["agora"])
        check("item_previsto = launch + median (3300 s)",
              abs((_at(first["item_previsto"]) - (now + timedelta(seconds=3300)))
                  .total_seconds()) <= 1, str(first))
        check("erro_tipico_seg = the typical error in seconds (1500)",
              first["erro_tipico_seg"] == 1500, str(first))
        check("itens_restantes is the block's 4, not the queue's 30",
              first["itens_restantes"] == 4, str(first))
        run_start = _at(next(e for e in events if e["evento"] == "run_start")["quando"])
        at = t.human_time(_at(first["item_previsto"]), run_start)
        minutes = round(first["erro_tipico_seg"] / 60)
        check("the panel prints the same time and the same error as the event",
              f"estimate  b1 ends about {at} (typical error {minutes}min, last 10 items)"
              in out, out[-2000:])


def _history_of(median, error, n=10):
    """`n` durations (n a multiple of 10 plus the shape below) whose median is
    `median` and whose typical error (median of |v - median|) is `error`: 40% at
    median - error, 20% at the median, 40% at median + error."""
    k = n // 10
    return [median - error] * (4 * k) + [median] * (2 * k) + [median + error] * (4 * k)


def test_the_item_estimate_is_one_time_with_the_typical_error_beside_it():
    """CS-4 of docs/spec/estimativa-do-run-por-bloco.md: a repo whose 30-item
    history has median 92 min and typical error 59 min, launched at 13:53, prints
    `estimate  a1 ends about 15:25 (typical error 59min, last 30 items)` and no
    `ends between` line."""
    # The literal 13:53 case, through the estimate and its lines.
    now = datetime(2026, 12, 18, 13, 53)
    hist = _history_of(92 * 60, 59 * 60, 30)
    lines = t.estimate_lines(t.estimate(hist, now, 3), "a1", now)
    check("13:53 + median 92 min = 15:25, typical error 59min, last 30 items",
          lines[0] == "estimate  a1 ends about 15:25 (typical error 59min, last 30 items)",
          str(lines))
    check("no `ends between` line", not any("ends between" in l for l in lines),
          str(lines))

    # The error reads as minutes up to 60, as `1h05` above it.
    for error_min, shown in ((60, "60min"), (61, "1h01"), (65, "1h05"), (125, "2h05")):
        h = _history_of(200 * 60, error_min * 60, 10)
        got = t.estimate_lines(t.estimate(h, now, 3), "a1", now)[0]
        check(f"typical error of {error_min} min reads `{shown}`",
              got == f"estimate  a1 ends about 17:13 (typical error {shown}, "
                     "last 10 items)", got)

    # The error is rounded to the minute, not cut: 29.6 min reads 30, and the
    # `1h05` form starts from the rounded value (59.6 min is still `60min`).
    # Nor rounded up: 30.02 min reads 30, and 60.02 min is still `60min`.
    for error_sec, shown in ((1776, "30min"), (1801, "30min"), (3575, "60min"),
                             (3601, "60min"), (3640, "1h01")):
        h = _history_of(200 * 60, error_sec, 10)
        got = t.estimate_lines(t.estimate(h, now, 3), "a1", now)[0]
        check(f"typical error of {error_sec} s rounds to `{shown}`",
              got == f"estimate  a1 ends about 17:13 (typical error {shown}, "
                     "last 10 items)", got)

    # A lopsided history, where the mean (87 min) is far from the median (30 min):
    # the item's time is the median's, and one very long item does not move the
    # typical error (10 min).
    lopsided = [1200] * 3 + [1800] * 3 + [2400] * 3 + [36000]
    got = t.estimate_lines(t.estimate(lopsided, now, 3), "a1", now)[0]
    check("with one very long item, the time is the median's, not the mean's",
          got == "estimate  a1 ends about 14:23 (typical error 10min, last 10 items)",
          got)

    # The real launcher: the clock is the machine's, so the expected time comes
    # from the launch time the ledger records.
    with tempfile.TemporaryDirectory() as tmp:
        p, out, events = _run(tmp, _history_of(92 * 60, 59 * 60, 30), ["--for", "12h"])
        est = [e for e in events if e["evento"] == "estimativa"]
        blocks = _launch_blocks(out)
        if not est or not blocks:
            check("the run launched with an estimate", False, out[-1500:])
            return
        run_start = _at(next(e for e in events if e["evento"] == "run_start")["quando"])
        base = _at(est[0]["agora"])  # recorded to the second
        wanted = {f"estimate  a1 ends about "
                  f"{t.human_time(base + timedelta(seconds=5520 + extra), run_start)} "
                  "(typical error 59min, last 30 items)" for extra in (0, 1)}
        check("the first launch prints one time with the typical error beside it",
              any(w in blocks[0] for w in wanted), f"{sorted(wanted)}\n{blocks[0]}")
        check("...and no `ends between` line", "ends between" not in out, out[-1500:])
        check("the run line is the same as before (mean x items left)",
              "estimate  run ends about" in blocks[0] and "(3 items left)" in blocks[0],
              blocks[0])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
