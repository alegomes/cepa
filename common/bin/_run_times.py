#!/usr/bin/env python3
"""The arithmetic of the `Time` panel of `cepa run` (CS-1 of
docs/spec/tempos-do-run.md): start, end, duration, work and build of each item
and of the whole run, computed from the events of the ledger (`<run>.jsonl`).

It is a module of pure functions (no I/O besides `read_events` and the transcript
reading of `agent_times`, CS-3; no clock) so the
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
import os
import re
from datetime import datetime, timedelta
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


# ---------------------------------------------------------------------------
# CS-3: the time of each agent that worked on an item, read from the transcript
# Claude Code writes for the item's session (`claude --session-id <uuid>`) and
# recorded in the item's `item_end`, because the transcript lives outside the
# repo and expires. Layout: `<config>/projects/<slug>/<session>.jsonl` for the
# main agent, `<config>/projects/<slug>/<session>/subagents/agent-*.jsonl` (+
# `.meta.json` with `agentType`) for each subagent. `<config>` is
# `$CLAUDE_CONFIG_DIR`, else `~/.claude`, the same directory Claude Code uses.
# The session id is a fresh uuid, so it is looked up in every project slug
# instead of rebuilding the slug from the tree path.
#
# Fields added to `item_end`:
#   agentes      list of {nome, inicio, fim, segundos}, one per transcript file
#                (the main agent is `main`), or None when the time is missing
#   agentes_seg  seconds of the UNION of the agents' intervals: a minute in which
#                two agents ran in parallel counts once (as `cepa clock` does)
#   agentes_ausente  why the time is missing (`transcript missing`,
#                `transcript unreadable: ...`); only present when it is
# Measuring never raises: a failure becomes `agentes_ausente`.


def projects_dir():
    base = os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude")
    return Path(base) / "projects"


def _transcript_span(path):
    """(first, last) timestamp of a transcript file, aware datetimes, or None."""
    first = last = None
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            ts = rec.get("timestamp") if isinstance(rec, dict) else None
            if not isinstance(ts, str):
                continue
            try:
                at = datetime.fromisoformat(ts.replace("Z", "+00:00"))
            except ValueError:
                continue
            if at.tzinfo is None:
                at = at.astimezone()
            if first is None or at < first:
                first = at
            if last is None or at > last:
                last = at
    return (first, last) if first is not None else None


def _agent_name(transcript):
    meta = Path(str(transcript)[:-len(".jsonl")] + ".meta.json")
    try:
        name = json.loads(meta.read_text(encoding="utf-8")).get("agentType")
    except (OSError, ValueError, AttributeError):
        name = None
    return name or "?"


def union_seconds(intervals):
    """Seconds covered by the intervals, overlaps counted once."""
    merged = []
    for a, b in sorted(intervals):
        if merged and a <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b])
    return int(sum((b - a).total_seconds() for a, b in merged))


def _local(at):
    return at.astimezone().replace(tzinfo=None).isoformat(timespec="seconds")


def agent_times(session_id, root=None):
    """The fields CS-3 adds to `item_end` for the session `session_id`."""
    try:
        root = Path(root) if root is not None else projects_dir()
        if not session_id:
            return {"agentes": None, "agentes_ausente": "transcript missing"}
        found = sorted(root.glob(f"*/{session_id}.jsonl")) if root.is_dir() else []
        if not found:
            return {"agentes": None, "agentes_ausente": "transcript missing"}
        main = found[0]
        files = [(main, "main")] + [
            (f, _agent_name(f)) for f in sorted(
                (main.parent / session_id / "subagents").glob("agent-*.jsonl"))]
        agents, spans = [], []
        for path, name in files:
            span = _transcript_span(path)
            if span is None:
                continue
            a, b = span
            spans.append((a, b))
            agents.append({"nome": name, "inicio": _local(a), "fim": _local(b),
                           "segundos": int((b - a).total_seconds())})
        if not agents:
            return {"agentes": None,
                    "agentes_ausente": "transcript unreadable: no timestamp"}
        return {"agentes": agents, "agentes_seg": union_seconds(spans)}
    except Exception as exc:  # noqa: BLE001  (measuring must never break the run)
        return {"agentes": None,
                "agentes_ausente": f"transcript unreadable: {type(exc).__name__}: {exc}"}


# One line of the "mais lentos:" block of `tests/run-all.sh`: "  412s  tests/x.py".
_SLOW_LINE = re.compile(r"^  (\d+)s  (\S.*?)\s*$")


def slowest_tests(text):
    """The slowest test files a build reported (CS-4), from its output: the LAST
    "mais lentos:" block `tests/run-all.sh` prints in its summary, as a list of
    {arquivo, segundos}, slowest first. None when the build printed no such block
    (a Maven build, a suite cut before its summary): the field is then left out
    of the ledger, never estimated. Never raises."""
    try:
        lines = text.splitlines()
    except AttributeError:
        return None
    start = max((i for i, l in enumerate(lines) if l.rstrip() == "mais lentos:"),
                default=None)
    if start is None:
        return None
    files = []
    for line in lines[start + 1:]:
        m = _SLOW_LINE.match(line)
        if not m:
            break
        files.append({"arquivo": m.group(2), "segundos": int(m.group(1))})
    return files or None


# ---------------------------------------------------------------------------
# CS-5: `cepa run times <queue>/<run>`, where the time of one run went, read from
# its ledger alone (so it works for runs recorded before CS-1..CS-4: what the
# ledger lacks is absent, never estimated).

# event -> stage name. Waits (quota, network) are stages of their own, never
# added to the work or to the build.
_STAGE_OF = {
    "verify": "build",
    "item_end": "item sessions",
    "partida_conferida": "starting-point build",
    "largada": "launch",
    "leitura_previa": "pre-read",
    "hooks_reinstalados": "hooks reinstall",
    "rede_voltou": "network wait",
    "pausa_de_cota": "quota wait",
    "instalado_no_pouso": "landing install",
}


def _wait_seconds(ev):
    """Seconds of one event for its stage: `segundos`, except the quota pause, which
    lasts from `quando` to `acorda`."""
    if ev.get("evento") == "pausa_de_cota":
        try:
            start = datetime.fromisoformat(ev["quando"])
            wake = datetime.fromisoformat(ev["acorda"])
        except (KeyError, TypeError, ValueError):
            return None
        return max((wake - start).total_seconds(), 0)
    return _secs(ev)


def breakdown(events, agent_lookup=None):
    """Where the time of a run went. A dict:
      run     {start, end, seconds, finished} (ISO strings; `seconds` may be None)
      stages  [{stage, seconds, count, percent}] largest first; a stage the ledger
              never recorded is not there; `percent` is of the run duration
      unmeasured  seconds of the run no stage accounts for (only when > 0), else None
      after_run   [{stage, seconds, count}]: events stamped after `run_end` (the
              landing install); not part of the run, so not in `stages`
      items   [{name, span, work, build, agents}] one per item, `agents` a short
              text (`main 30s, qa 4m; union 7m` or `—`)
      full_builds, delivered, builds_per_item   full builds of the run
              (`full_builds`) over items delivered (`delivered_items`), rounded to
              2 decimals; `builds_per_item` is None when nothing was delivered
    `agent_lookup(session_id)` (optional) gives the `agent_times` fields for an
    `item_end` that has a session id but no `agentes`. Never raises on odd events."""
    rows, run = measure(events)
    start, end = run["start"], run["end"]
    seconds = (max((end - start).total_seconds(), 0)
               if start is not None and end is not None else None)
    stages, after = {}, {}

    def after_end(ev):
        at = _when(ev)
        return bool(run["finished"] and at is not None and end is not None and at > end)

    for ev in events:
        stage = _STAGE_OF.get(ev.get("evento"))
        secs = _wait_seconds(ev) if stage else None
        if secs is None:
            continue
        target = after if after_end(ev) else stages
        slot = target.setdefault(stage, [0, 0])
        slot[0] += secs
        slot[1] += 1

    def listed(table, pct=False):
        out = [{"stage": k, "seconds": round(v[0], 1) if v[0] % 1 else int(v[0]),
                "count": v[1]} for k, v in table.items()]
        out.sort(key=lambda r: -r["seconds"])
        if pct:
            for r in out:
                r["percent"] = (round(100 * r["seconds"] / seconds)
                                if seconds else None)
        return out

    stage_rows = listed(stages, pct=True)
    gap = (seconds - sum(r["seconds"] for r in stage_rows)) if seconds else 0
    origin = start or next((r["start"] for r in rows if r["start"]), None)

    # the agents of each item: `agentes` of its item_end, else the transcript
    agents, current = {}, {}
    for ev in events:
        kind = ev.get("evento")
        if kind == "item_start":
            current[ev.get("id")] = f"{ev.get('fila')}/{ev.get('id')}" if ev.get("fila") \
                else str(ev.get("id"))
        elif kind == "item_end":
            name = current.get(ev.get("id"))
            got = None
            try:
                if isinstance(ev.get("agentes"), list):
                    got = {"agentes": ev["agentes"], "agentes_seg": ev.get("agentes_seg")}
                elif ev.get("session_id") and agent_lookup is not None:
                    got = agent_lookup(ev["session_id"])
            except Exception:  # noqa: BLE001  (the agents are optional here)
                got = None
            agents.setdefault(name, []).append(got)
    items = []
    for r in rows:
        by_name, union = {}, 0
        for got in agents.get(r["name"], []):
            for ag in (got or {}).get("agentes") or []:
                by_name[ag.get("nome", "?")] = (by_name.get(ag.get("nome", "?"), 0)
                                                + (ag.get("segundos") or 0))
            union += (got or {}).get("agentes_seg") or 0
        parts = [f"{n} {human_duration(v)}" for n, v in by_name.items()]
        text = MISSING
        if parts:
            text = ", ".join(parts) + f"; union {human_duration(union)}"
        items.append({"name": r["name"],
                      "span": span_text(r["start"], r["end"], origin),
                      "work": r["work"], "build": r["build"], "shared": r["shared"],
                      "agents": text})
    iso = lambda d: d.isoformat(timespec="seconds") if d is not None else None  # noqa: E731
    built = full_builds([e for e in events if not after_end(e)])
    delivered = delivered_items(events)
    return {"run": {"start": iso(start), "end": iso(end), "seconds": seconds,
                    "finished": run["finished"],
                    "span": span_text(start, end, origin)},
            "stages": stage_rows,
            "unmeasured": gap if gap and gap > 0 else None,
            "after_run": listed(after),
            "items": items,
            "full_builds": built,
            "delivered": delivered,
            "builds_per_item": round(built / delivered, 2) if delivered else None}


# ---------------------------------------------------------------------------
# CS-6: `cepa run times` with no target compares the latest runs of the repo.

def _delivered_keys(events):
    """The `(fila, id)` of each item a run delivered: a distinct item whose LAST
    `item_end` says `done` and whose last `verify` naming it (`id` or `par`), if
    there is one, is green. On a `no_meio` event (the culprit search, on the
    commit of `id`) `par` only says which red build is being searched: a green
    there says nothing about it. `verify_adiado_sem_conferir` (the item's
    deferred full build never ran) counts as not green: a later green `verify`
    of the item delivers it again. Its `fila` (written by `--all` runs) says
    which queue's item it was; without it, the last started item of that id."""
    current, status, green = {}, {}, {}
    for ev in events:
        kind = ev.get("evento")
        if kind == "item_start":
            current[ev.get("id")] = (ev.get("fila"), ev.get("id"))
        elif kind == "item_end":
            status[current.get(ev.get("id"), (None, ev.get("id")))] = ev.get("status")
        elif kind == "verify":
            par = None if ev.get("no_meio") else ev.get("par")
            for ident in (ev.get("id"), par):
                if ident is not None:
                    green[current.get(ident, (None, ident))] = bool(ev.get("verde"))
        elif kind == "verify_adiado_sem_conferir":
            ident, queue = ev.get("id"), ev.get("fila")
            key = ((queue, ident) if queue is not None
                   else current.get(ident, (None, ident)))
            green[key] = False
    return {key for key, st in status.items()
            if st == "done" and green.get(key, True)}


def delivered_items(events):
    """The number of items a run delivered, from its events alone (old and
    unfinished runs have no `run_end.entregues`); see `_delivered_keys`."""
    return len(_delivered_keys(events))


def full_builds(events):
    """The number of builds of the whole suite that ran, among the `verify`
    events. Not one: an event with no `segundos` (it passes a verdict on to
    another item), one with `arquivos` (only the failed tests ran again) and one
    whose throwaway worktree never opened. One cut by the clock ran, so counts."""
    return sum(1 for e in events
               if e.get("evento") == "verify" and _secs(e) is not None
               and not e.get("arquivos")
               and NO_WORKTREE not in (e.get("motivo") or ""))


def _clean(v):
    return round(v, 1) if isinstance(v, float) and v % 1 else (
        int(v) if isinstance(v, float) else v)


def _mean(values):
    values = [v for v in values if v is not None]
    return _clean(sum(values) / len(values)) if values else None


def _pooled_per_item(rows):
    """Average time per delivered item over `rows`: their summed durations over
    their summed deliveries, so a run that delivered nothing still weighs in with
    its time, and a one-item run does not count as much as a ten-item one."""
    secs = [r["seconds"] for r in rows if r["seconds"] is not None]
    n = sum(r["delivered"] for r in rows if r["seconds"] is not None)
    return _clean(sum(secs) / n) if n else None


def run_order_key(events, name):
    """Sort key of a run: its `run_start` time, else its first event's time,
    else (no time at all) before every dated run, by file name."""
    at = next((_when(e) for e in events if e.get("evento") == "run_start"
               and _when(e) is not None), None)
    at = at or next((t for t in map(_when, events) if t is not None), None)
    if at is not None and at.tzinfo is not None:
        # a stamp with an offset compares as local wall time, like the naive ones
        at = at.astimezone().replace(tzinfo=None)
    return (at is not None, at or datetime.min, name)


# ---------------------------------------------------------------------------
# CS-8: the quality signals shown next to the time in the comparison.

# The `motivo` texts of a build that never judged the code: cut by the clock, or
# its throwaway worktree did not open. `cepa run` writes them from here.
UNFINISHED = "did not finish within the window"
NO_WORKTREE = "could not open a worktree"


def _judged_nothing(event):
    """Anywhere in `motivo`: an item taken off with an unjudged batch carries the
    text inside a sentence."""
    reason = event.get("motivo") or ""
    return UNFINISHED in reason or NO_WORKTREE in reason

def quality(events):
    """The quality signals of a run, from its events alone:
      red_builds    `verify` events that came out red (each build counts once).
                    One that judged nothing (`_judged_nothing`) is not red;
      new_attempts  `item_start` events with `tentativa` above 1;
      stuck         distinct items whose LAST state in the run is blocked: an
                    `item_end` with status `blocked`, a red return
                    (`volta_vermelha`) to `blocked`, or `esgotado` with
                    `bloqueado`; a later `item_end` with another status clears it."""
    red = sum(1 for e in events
              if e.get("evento") == "verify" and e.get("verde") is False
              and not _judged_nothing(e))
    retries = sum(1 for e in events if e.get("evento") == "item_start"
                  and isinstance(e.get("tentativa"), int) and e["tentativa"] > 1)
    current, state = {}, {}
    for e in events:
        kind, ident = e.get("evento"), e.get("id")
        key = current.get(ident, (e.get("fila"), ident))
        if kind == "item_start":
            current[ident] = (e.get("fila"), ident)
        elif kind in ("item_end", "volta_vermelha"):
            state[key] = e.get("status")
        elif kind == "esgotado" and e.get("bloqueado"):
            state[key] = "blocked"
    return {"red_builds": red, "new_attempts": retries,
            "stuck": sum(1 for st in state.values() if st == "blocked")}


def days_ago(at, now):
    """Calendar days between `at` (ISO text) and `now`; None without `at`."""
    try:
        when = _naive(datetime.fromisoformat(at))
    except (TypeError, ValueError):
        return None
    return (_naive(now).date() - when.date()).days


def compare(runs, last=10, now=None, later_fixes=None):
    """Compare runs. `runs` is a list of `(target, events)`. Returns a dict:
      runs      [{target, start, end, span, seconds, work, build, delivered,
                per_item, finished}] oldest first, the `last` latest only;
                `build` / `per_item` / `seconds` are None when missing
      averages  {runs, seconds, work, build, per_item} over the FINISHED runs
                (`per_item` = their summed durations / their summed deliveries)
                (a run without `run_end` is left out); None when no run counts
      stages    [{stage, seconds, count, percent}] summed over the finished
                runs, largest first; `percent` is of the summed durations
    Waits (quota, network) are stages of their own, never part of work or build.
    Each run row also carries its quality (CS-8): `red_builds`, `new_attempts`,
    `stuck` (see `quality`), `ended_days_ago` (from its end, or its last event
    when not finished, to `now`; None without `now`) and `later_fixes`, the
    count `later_fixes(selected runs)` returns for it (None when it cannot be
    linked to git, or no `later_fixes` is given)."""
    ordered = sorted(runs, key=lambda r: run_order_key(r[1], r[0]))
    selected = ordered[-last:] if last else ordered
    fixes = later_fixes(selected) if later_fixes else {}
    rows, stage_sum, stage_n, total = [], {}, {}, 0
    for target, events in selected:
        items, run = measure(events)
        data = breakdown(events)
        seconds = data["run"]["seconds"]
        origin = run["start"] or next((r["start"] for r in items if r["start"]), None)
        delivered = delivered_items(events)
        row = {"target": target,
               "start": data["run"]["start"], "end": data["run"]["end"],
               "span": span_text(run["start"], run["end"], origin),
               "seconds": _clean(seconds) if seconds is not None else None,
               "work": _clean(run["work"]), "build": _clean(run["build"])
               if run["build"] is not None else None,
               "delivered": delivered,
               "per_item": (_clean(seconds / delivered)
                            if seconds is not None and delivered else None),
               "finished": run["finished"],
               **quality(events),
               "later_fixes": fixes.get(target),
               "ended_days_ago": (days_ago(data["run"]["end"], now)
                                  if now is not None else None)}
        rows.append(row)
        if run["finished"]:
            if seconds is not None:
                total += seconds
            for st in data["stages"]:
                stage_sum[st["stage"]] = stage_sum.get(st["stage"], 0) + st["seconds"]
                stage_n[st["stage"]] = stage_n.get(st["stage"], 0) + st["count"]
    done = [r for r in rows if r["finished"]]
    averages = {"runs": len(done),
                "seconds": _mean([r["seconds"] for r in done]),
                "work": _mean([r["work"] for r in done]),
                "build": _mean([r["build"] for r in done]),
                "per_item": _pooled_per_item(done)}
    stages = [{"stage": k, "seconds": _clean(v), "count": stage_n[k],
               "percent": round(100 * v / total) if total else None}
              for k, v in stage_sum.items()]
    stages.sort(key=lambda r: -r["seconds"])
    return {"runs": rows, "averages": averages if done else None, "stages": stages}


# ---------------------------------------------------------------------------
# CS-7: the completion estimate of the item in progress and of the run, in the
# `Time` panel of each launch. Rules (the spec's "Decided without asking"):
#   - history = the 30 latest delivered items of the repo (by the end of the
#     item), each worth its work plus its builds, across every ledger;
#   - item: the median of that history added to the launch, with the typical error
#     beside it (the median of |duration - median| over the same items, shown
#     as `59min`, or `1h05` above 60 minutes);
#   - run: the mean of that history times the items left (the one launching
#     included), added to the launch;
#   - fewer than 10 items in the history: no estimate, the panel says so;
#   - the median is the percentile 50, which interpolates linearly between the
#     two neighbours (position `(n - 1) * pct / 100` of the sorted values).
# The forecast lives in the launch panel only; the final panel has real times and
# the estimate is recorded in the ledger (`estimativa` event, built by
# `estimate_event`) so its error can be measured later.

HISTORY_ITEMS = 30
MIN_HISTORY = 10


def _naive(at):
    if at is not None and at.tzinfo is not None:
        at = at.astimezone().replace(tzinfo=None)
    return at


def history_durations(runs_events, limit=HISTORY_ITEMS):
    """Seconds (work plus builds) of the `limit` latest delivered items over
    `runs_events`, a list of event lists (one per ledger), oldest first. A shared
    build counts in full for each item it checked."""
    found = []
    for events in runs_events:
        keys = _delivered_keys(events)
        rows, _run = measure(events)
        for key, row in zip(_row_keys(events), rows):
            if key in keys:
                # an item with no end time sorts first (`datetime.min`): oldest
                found.append((_naive(row["end"]) or datetime.min,
                              row["work"] + (row["build"] or 0)))
    found.sort(key=lambda f: f[0])  # stable: ties keep the record's order
    return [secs for _end, secs in found[-limit:]]


def _row_keys(events):
    """The `(fila, id)` of each row `measure` returns, in the same order."""
    keys = []
    for ev in events:
        if ev.get("evento") == "item_start":
            key = (ev.get("fila"), ev.get("id"))
            if key not in keys:
                keys.append(key)
    return keys


def percentile(values, pct):
    """The `pct`-th percentile of `values`, linear between the two neighbours."""
    v = sorted(values)
    pos = (len(v) - 1) * pct / 100
    lo = int(pos)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (pos - lo)


def estimate(history, now, items_left, deadline=None):
    """The estimate made at a launch at `now`. `history` is the list of seconds of
    `history_durations`; `items_left` counts the item launching. Returns
    `{available: False, history, needed}`, or `{available: True, history, item_at,
    typical_error, run_end, mean, items_left, deadline, misses_deadline, ...}`:
    `item_at` is `now` plus the median of the history, `typical_error` the median
    of |duration - median| in seconds."""
    n = len(history)
    if n < MIN_HISTORY:
        return {"available": False, "history": n, "needed": MIN_HISTORY}
    left = max(int(items_left or 0), 1)
    mean = sum(history) / n
    median = percentile(history, 50)
    typical_error = percentile([abs(v - median) for v in history], 50)
    run_end = now + timedelta(seconds=mean * left)
    return {"available": True, "history": n, "now": now,
            "item_at": now + timedelta(seconds=median),
            "typical_error": typical_error,
            "run_end": run_end, "mean": mean, "items_left": left,
            "deadline": deadline,
            "misses_deadline": deadline is not None and run_end > deadline}


def _error_text(seconds):
    """`59min`; above 60 minutes the `1h05` form (rounded to the minute)."""
    minutes = round(seconds / 60)
    return f"{minutes}min" if minutes <= 60 else f"{minutes // 60}h{minutes % 60:02d}"


def estimate_lines(est, name, origin):
    """The lines the launch panel adds under the closed items; `origin` is the
    run's start (the `dd/mm` of `human_time` shows when the day changes)."""
    if not est["available"]:
        return [f"estimate  no estimate yet ({est['history']} of {est['needed']} "
                "delivered items needed in the history of this repo)"]
    at = lambda d: human_time(d, origin)  # noqa: E731
    left = est["items_left"]
    lines = [f"estimate  {name} ends about {at(est['item_at'])} "
             f"(typical error {_error_text(est['typical_error'])}, "
             f"last {est['history']} items)",
             f"estimate  run ends about {at(est['run_end'])} "
             f"({left} item{'' if left == 1 else 's'} left)"]
    if est["misses_deadline"]:
        lines.append("estimate  the queue does not finish before the deadline "
                     f"{at(est['deadline'])}")
    return lines


def estimate_event(est, ident, fila=None):
    """The `estimativa` event a launch records in the ledger (no `quando`: the
    ledger writer stamps it). `agora` is the launch time the estimate used."""
    iso = lambda d: None if d is None else d.isoformat(timespec="seconds")  # noqa: E731
    if not est["available"]:
        return {"evento": "estimativa", "id": ident, **({"fila": fila} if fila else {}),
                "disponivel": False, "historico": est["history"]}
    return {"evento": "estimativa", "id": ident, **({"fila": fila} if fila else {}),
            "disponivel": True, "historico": est["history"],
            "agora": iso(est["now"]), "itens_restantes": est["items_left"],
            "item_previsto": iso(est["item_at"]),
            "erro_tipico_seg": round(est["typical_error"], 1),
            "run_fim": iso(est["run_end"]), "media_seg": round(est["mean"], 1),
            "prazo": iso(est["deadline"]), "perde_prazo": est["misses_deadline"]}
