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
    `agent_lookup(session_id)` (optional) gives the `agent_times` fields for an
    `item_end` that has a session id but no `agentes`. Never raises on odd events."""
    rows, run = measure(events)
    start, end = run["start"], run["end"]
    seconds = (max((end - start).total_seconds(), 0)
               if start is not None and end is not None else None)
    stages, after = {}, {}
    for ev in events:
        stage = _STAGE_OF.get(ev.get("evento"))
        secs = _wait_seconds(ev) if stage else None
        if secs is None:
            continue
        at = _when(ev)
        target = after if (run["finished"] and at is not None and end is not None
                           and at > end) else stages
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
    return {"run": {"start": iso(start), "end": iso(end), "seconds": seconds,
                    "finished": run["finished"],
                    "span": span_text(start, end, origin)},
            "stages": stage_rows,
            "unmeasured": gap if gap and gap > 0 else None,
            "after_run": listed(after),
            "items": items}
