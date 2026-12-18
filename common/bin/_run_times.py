#!/usr/bin/env python3
"""The arithmetic of the `Time` panel of `cepa run` (CS-1 of
docs/spec/tempos-do-run.md): start, end, duration, work and build of each item
and of the whole run, computed from the events of the ledger (`<run>.jsonl`).

It is a module of pure functions (no I/O besides `read_events`, no clock) so the
panel at each item launch (CS-2) and the comparison command (CS-5, CS-6) reuse the
same numbers. cepa-run imports it; it is not a command of its own.

Rules (the spec's "Decided without asking"):
  - start of an item = `quando` of its first `item_start`;
  - work = sum of `segundos` of ALL its `item_end` (every attempt);
  - build = sum of `segundos` of the `verify` events naming it in `id` or `par`;
  - end of an item = `quando` of its last `verify` (id or par), else of its last
    `item_end`: the end is the end of the build, not of the agent;
  - a build that checked two items (`par`) ends both and is marked `shared`; in
    the run total it counts once (once per `verify` event);
  - a run without `run_end` ends at its last event and is marked `not finished`.
"""

import json
from datetime import datetime
from pathlib import Path

MISSING = "—"


def read_events(path):
    """The events of a ledger file, in order; lines that are not JSON are skipped."""
    events = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if isinstance(ev, dict):
            events.append(ev)
    return events


def _when(ev):
    try:
        return datetime.fromisoformat(ev["quando"])
    except (KeyError, TypeError, ValueError):
        return None


def _secs(ev):
    v = ev.get("segundos")
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def measure(events):
    """`(items, run)`. `items` is a list of dicts in order of first `item_start`:
    `name`, `start`, `end` (datetimes or None), `work`, `build` (seconds; `build`
    is None when no build was recorded), `shared` (bool). `run`: `start`, `end`,
    `work`, `build`, `finished`. Every field may be None when the ledger lacks it."""
    items = {}      # key -> row
    current = {}    # bare id -> key of the last started item with that id
    run_start = run_end = last = None
    work_total = 0
    build_total = 0
    any_build = False

    def row_of(ident):
        key = current.get(ident)
        return items.get(key) if key is not None else None

    for ev in events:
        at = _when(ev)
        if at is not None:
            last = at
        kind = ev.get("evento")
        if kind == "run_start" and run_start is None:
            run_start = at
        elif kind == "run_end":
            run_end = at
        elif kind == "item_start":
            ident = ev.get("id")
            fila = ev.get("fila")
            key = (fila, ident)
            current[ident] = key
            if key not in items:
                items[key] = {"name": f"{fila}/{ident}" if fila else str(ident),
                              "start": at, "end": None, "work": 0, "build": None,
                              "shared": False}
            else:
                # A new attempt: until it has a build of its own, its end is the
                # end of its session, never the build of the previous attempt.
                items[key]["_built"] = False
        elif kind == "item_end":
            row = row_of(ev.get("id"))
            secs = _secs(ev)
            if secs is not None:
                work_total += secs
            if row is not None:
                row["work"] += secs or 0
                if not row.get("_built"):
                    row["end"] = at or row["end"]
        elif kind == "verify":
            secs = _secs(ev)
            if secs is not None:
                build_total += secs
                any_build = True
            shared = ev.get("par") is not None
            for ident in (ev.get("id"), ev.get("par")):
                row = row_of(ident) if ident is not None else None
                if row is None:
                    continue
                if secs is not None:
                    row["build"] = (row["build"] or 0) + secs
                if shared:
                    row["shared"] = True
                if at is not None:
                    row["end"] = at
                    row["_built"] = True
    rows = []
    for row in items.values():
        row.pop("_built", None)
        rows.append(row)
    finished = run_end is not None
    run = {"start": run_start, "end": run_end if finished else last,
           "work": work_total, "build": build_total if any_build else None,
           "finished": finished}
    return rows, run


def human_duration(seconds):
    """`45s`, `12m`, `3h28`; the missing value is `—`."""
    if seconds is None:
        return MISSING
    seconds = max(int(seconds), 0)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m"
    return f"{seconds // 3600}h{seconds % 3600 // 60:02d}"


def human_time(at, run_start):
    """`10:52`, with `dd/mm ` in front when the day differs from the run's start."""
    if at is None:
        return MISSING
    text = at.strftime("%H:%M")
    if run_start is not None and at.date() != run_start.date():
        text = at.strftime("%d/%m ") + text
    return text


def span_text(start, end, run_start):
    """`10:52 → 14:20 (3h28)`; the parts that are missing show `—`."""
    dur = None
    if start is not None and end is not None:
        dur = max((end - start).total_seconds(), 0)
    return (f"{human_time(start, run_start)} → {human_time(end, run_start)} "
            f"({human_duration(dur)})")


def time_rows(events):
    """The lines of the `Time` panel as tuples of strings
    `(name, span, work, build)`: one per item, the run last (named `run`)."""
    items, run = measure(events)
    origin = run["start"] or next((r["start"] for r in items if r["start"]), None)
    out = []
    for r in items:
        build = human_duration(r["build"])
        out.append((r["name"], span_text(r["start"], r["end"], origin),
                    f"work {human_duration(r['work'])}",
                    f"build {build}" + (" shared" if r["shared"] and r["build"] is not None
                                        else "")))
    span = span_text(run["start"], run["end"], origin)
    if not run["finished"]:
        span += " not finished"
    out.append(("run", span, f"work {human_duration(run['work'])}",
                f"build {human_duration(run['build'])}"))
    return out


def launch_rows(events, launching=None):
    """The `Time` panel at an item's launch (CS-2): the rows of `time_rows` for the
    items the run already closed, in the same format, without the run line (the
    run is still going) and without `launching`, the item starting now (a new
    attempt of an item is not closed). Empty when nothing closed yet."""
    return [r for r in time_rows(events)[:-1] if r[0] != launching]
