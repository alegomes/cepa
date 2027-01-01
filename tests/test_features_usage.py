#!/usr/bin/env python3
"""`bin/features-usage.py` computes use and benefit per feature sheet, and
`bin/features-index.py` checks the `measure` key both of them read.

Everything runs over a temporary ledger, runs root and sheets, except the last
case, which only reads the real sheets.

    python3 tests/test_features_usage.py
"""

import contextlib
import importlib.util
import io
import json
import os
import site
import socket
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from _isolated_telemetry import isolate
isolate()

REPO = Path(__file__).resolve().parent.parent
USAGE = REPO / "bin" / "features-usage.py"
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("features_index", REPO / "bin" / "features-index.py")
index = importlib.util.module_from_spec(spec)
spec.loader.exec_module(index)

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def T(event, **more):
    return {"source": "telemetry", "event": event, **more}


def R(event, **more):
    return {"source": "runs", "event": event, **more}


NM = {"not_measured": "nothing records it"}
WEST = {"TZ": "America/Sao_Paulo"}


def event(kind, day="2026-12-20", repo="wego-a", at="12:00:00+00:00", **fields):
    return {"ts": f"{day}T{at}", "event": kind, "repo": repo, **fields}


class World:
    """A repository with sheets, a ledger and a runs root."""

    def __init__(self, sheets, events=(), runs=None, raw=""):
        self.root = Path(tempfile.mkdtemp())
        self.sheets = self.root / "docs" / "features"
        self.sheets.mkdir(parents=True)
        for ident, (use, benefit) in sheets.items():
            self.sheet(ident, {"use": use, "benefit": benefit})
        self.ledger = self.root / "ledger"
        self.ledger.mkdir()
        if events or raw:
            self.log(events, raw)
        self.runs = self.root / "runs"
        for name, records in (runs or {}).items():
            path = self.runs / name / ".claude" / "queues" / "q" / "until" / "1.jsonl"
            path.parent.mkdir(parents=True)
            path.write_text("".join(json.dumps(r) + "\n" for r in records))

    def sheet(self, ident, measure, extra=""):
        head = {"id": ident, "name": f"Name {ident}", "group": "session", "next_version": "keep"}
        text = "---\n" + "".join(f"{k}: {v}\n" for k, v in head.items())
        text += "measure:\n" + "".join(f"  {k}: {json.dumps(v)}\n" for k, v in measure.items())
        text += extra + "where_seen: here\n---\nbody --- with dashes\nmeasured_in: in the body\n"
        (self.sheets / f"{ident}.md").write_text(text)

    def log(self, events, raw=""):
        with open(self.ledger / "events-2026-12.jsonl", "a") as f:
            f.write("".join(json.dumps(e) + "\n" for e in events) + raw)

    def run(self, *args, until="2026-12-30", env=None):
        return subprocess.run(
            [sys.executable, str(USAGE), "--root", str(self.root), "--runs-root", str(self.runs),
             *(["--until", until] if until else []), *args],
            env={**os.environ, "CEPA_TELEMETRY_DIR": str(self.ledger), **(env or {})},
            capture_output=True, text=True, timeout=60)

    def table(self, until="2026-12-30"):
        path = self.sheets / "usage" / f"{until}.md"
        return path.read_text() if path.is_file() else ""

    def cells(self, ident, **run):
        """(use cell, benefit cell) of one row, from a dry run."""
        p = self.run("--dry-run", **run)
        for line in p.stdout.splitlines():
            if line.startswith(f"| [Name {ident}]"):
                parts = [c.strip() for c in line.strip("|").split("|")]
                return parts[1], parts[3]
        return p.stderr, p.stderr


def number(cell):
    return cell.split(" ")[0].rstrip(";")


def test_filter_and_window():
    events = [event("k", repo=r) for r in ("cepa", "tmp123", "my-wego-app", "wegox", None)]
    events += [event("k", repo="wego-a"), event("k", repo="wego-b-until-1")]
    events += [event("k", day="2026-11-30"), event("k", day="2026-12-30", at="23:59:59+00:00"),
               event("k", day="2026-12-30", at="22:00:00-03:00")]  # 12-31 in UTC
    events += [event("k", day="2026-12-01", at="00:00:00+00:00"), event("k", day="2026-12-31")]
    w = World({"a": (T("k"), NM)}, events)
    use, _ = w.cells("a")
    check("only wego- repositories, window of 30 days with both ends", number(use) == "4", use)
    out = w.run("--dry-run").stdout
    check("the table states window, filter, kept and left out",
          "2026-12-01 to 2026-12-30, both included (30 days)" in out
          and "starts with `wego-`" in out and "4 events kept, 5 left out" in out, out)
    use = w.run("--dry-run", "--days", "31").stdout
    check("--days widens the window", "2026-11-30 to 2026-12-30" in use and "| 5 |" in use, use)
    p = w.run("--days", "0")
    check("--days 0 is refused", p.returncode != 0 and "--days must be 1 or more" in p.stderr
          and not w.table(), p.stderr)
    check("the table names its filter", "- Filter: only repositories whose name starts with `wego-`." in out)
    today = date.today()
    w.log([event("k", day=str(today))])
    out = w.run("--dry-run", until=None).stdout
    check("without --until the window ends today", f"per feature, {today}\n" in out, out)


def test_where_distinct_agent():
    events = [
        event("p", cmd="x:a", flag=True, card="C1", reasons=["r1", "r9"]),
        event("p", cmd="x:b", flag=False, card="C1", reasons=["r2"]),
        event("p", cmd="x:c", flag=True, card="C1", repo="wego-b"),
        event("p", cmd="x:a", flag=False, card="C2"),
        event("p", cmd="x:a", card=""),
        event("q", cmd="x:a", card="C3"),
        event("token_usage", sessao="s1", por_agente={"p:dev": {}, "main": {}}),
        event("token_usage", sessao="s1", por_agente={"p:dev": {}}),
        event("token_usage", sessao="s2", por_agente={"p:rev": {}}),
        event("token_usage", sessao="s3", por_agente={"other": {}}),
        event("token_usage", sessao="s4", repo="cepa", por_agente={"p:dev": {}}),
    ]
    w = World({
        "one": (T("p", where={"cmd": "x:a"}), T("p", where={"cmd": "x:a", "flag": True})),
        "many": (T(["p", "q"], where={"cmd": ["x:a", "x:b"]}), T("p", where={"reasons": ["r9", "r7"]})),
        "dist": (T("p", distinct="card"), NM),
        "agent": ({"source": "telemetry", "agent": ["p:dev", "p:rev"]},
                  {"source": "telemetry", "agent": "p:dev"}),
    }, events)
    use, benefit = w.cells("one")
    check("where with one value", number(use) == "3", use)
    check("where needs every field to match", number(benefit) == "1", benefit)
    check("a filtered subset of the use shows numerator, denominator and share",
          "1 / 3 = 33.3%" in benefit, benefit)
    use, benefit = w.cells("many")
    check("event and where accept lists", number(use) == "5", use)
    check("a list field matches when any element is wanted", number(benefit) == "1", benefit)
    check("no share when the benefit is not part of the use", "%" not in benefit, benefit)
    use, _ = w.cells("dist")
    check("distinct counts each value once per repository, empty left out", number(use) == "3", use)
    use, benefit = w.cells("agent")
    check("agent counts distinct sessions of wego repositories", number(use) == "2", use)
    check("agent with one name", number(benefit) == "1" and "%" not in benefit, benefit)


def load_usage():
    spec = importlib.util.spec_from_file_location("features_usage", USAGE)
    usage = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(usage)
    return usage


def test_is_part_of():
    usage = load_usage()
    part = usage.is_part_of
    check("fewer events are part of the use", part(T("a"), T(["a", "b"])))
    check("another event is not", not part(T("c"), T(["a", "b"])))
    check("another source is not", not part(R("a"), T("a")))
    check("another distinct is not", not part(T("a", distinct="card"), T("a")))
    check("dropping the use's filter is not",
          not part(T("a"), T("a", where={"v": "x"})))
    check("a value outside the use's filter is not",
          not part(T("a", where={"v": ["x", "y"]}), T("a", where={"v": "x"})))


def test_runs():
    def rec(kind, when="2026-12-20T10:00:00", **f):
        return {"evento": kind, "quando": when, **f}
    runs = {
        "wego-a": [rec("item_end", status="done"), rec("item_end", status="blocked"),
                   rec("item_end", "2026-11-30T23:00:00", status="done"),
                   rec("item_end", "2026-12-30T23:59:00", status="done")],
        "cepa": [rec("item_end", status="done"), rec("only_cepa")],
    }
    w = World({"a": (R("item_end"), R("item_end", where={"status": "done"}))},
              [event("k")], runs)
    use, benefit = w.cells("a", env=WEST)
    check("run records of wego- directories, inside the window", number(use) == "3", use)
    check("benefit over run records with share", "2 / 3 = 66.7%" in benefit, benefit)
    check("run records left out are counted", "3 records kept, 2 left out" in w.run("--dry-run").stdout)
    empty = World({"a": (R("item_end"), NM)}, [event("k")], {"cepa": [rec("item_end")]})
    p = empty.run()
    check("no wego run record at all is an error, nothing written",
          p.returncode == 1 and not empty.table(), p.stderr)
    stale = World({"a": (R("item_end"), NM)}, [event("k")],
                  {"wego-a": [rec("item_end", "2026-11-30T23:00:00"), rec("item_end", "2026-12-31T00:00:00")]})
    before = (stale.sheets / "a.md").read_bytes()
    p = stale.run()
    check("no wego run record in the window is an error, nothing written",
          p.returncode == 1 and not stale.table() and (stale.sheets / "a.md").read_bytes() == before
          and "between 2026-12-01 and 2026-12-30" in p.stderr and "Nothing written" in p.stderr,
          (p.returncode, p.stderr))


def test_states():
    events = [event("k", day="2026-10-01"), event("j", day="2026-10-01", repo="cepa"),
              event("late", day="2026-12-29"), event("k", day="2026-12-20")]
    w = World({
        "zero": (T("j"), T("nope")),
        "nm": (NM, T(["k", "typo"])),
        "late": (T("late"), {"source": "telemetry", "agent": "p:ghost"}),
    }, events)
    use, benefit = w.cells("zero")
    check("an event seen elsewhere and not matched is 0", use == "0", use)
    check("a kind never recorded is shown as such",
          benefit == "**NEVER RECORDED** (event nope)", benefit)
    use, benefit = w.cells("nm")
    check("not measured shows the reason", use == "not measured: nothing records it", use)
    check("one absent name of a list is named", "never recorded: typo" in benefit, benefit)
    use, benefit = w.cells("late")
    check("a kind younger than the window says since when",
          use == "1 (recorded since 2026-12-29)", use)
    check("an agent never recorded is shown as such", "NEVER RECORDED** (agent p:ghost)" in benefit, benefit)


def test_recorded_since_field():
    events = [event("k", day="2026-10-01", v="old"),
              event("k", day="2026-12-27", level="full", card="C1"),
              event("k", day="2026-12-28", reasons=["r"], repo="cepa"),
              event("k", day="2026-12-29", reasons=["r"], level="full"),
              event("k", day="2026-12-20", empty="", null=None),
              event("j", day="2026-12-05", level="full")]
    w = World({
        "where": (T("k", where={"level": "full"}), T("k", where={"reasons": "r"})),
        "both": (T("k", where={"level": "full", "reasons": "r"}), T(["k", "j"], where={"level": "full"})),
        "dist": (T("k", distinct="card"), T("k", where={"level": "other"})),
        "never": (T("k", where={"ghost": 1}), T("k", distinct="empty")),
        "nil": (T("k", where={"null": 1, "level": "full"}), T("k", where={"card": "C1", "reasons": "r"})),
        "old": (T("k", where={"v": "old"}), NM),
    }, events)
    use, benefit = w.cells("where")
    check("recorded since is the first day the field showed",
          use == "2 (recorded since 2026-12-27)", use)
    check("a field first seen outside the filter dates it too",
          benefit.startswith("1 (recorded since 2026-12-28)"), benefit)
    use, benefit = w.cells("both")
    check("several fields date from the first record with all of them",
          use == "1 (recorded since 2026-12-29)", use)
    check("the date is the oldest among the listed events",
          benefit.startswith("3 (recorded since 2026-12-05)"), benefit)
    use, benefit = w.cells("dist")
    check("distinct dates from its field", use == "1 (recorded since 2026-12-27)", use)
    check("a field that exists and never matched is 0", number(benefit) == "0", benefit)
    use, benefit = w.cells("never")
    check("a where field never seen is named",
          use == "**NEVER RECORDED** (field ghost of event k)", use)
    check("a distinct field only ever empty is never recorded",
          benefit == "**NEVER RECORDED** (field empty of event k)", benefit)
    use, benefit = w.cells("nil")
    check("only the absent field is named, null counts as absent",
          use == "**NEVER RECORDED** (field null of event k)", use)
    check("fields never in one record say so",
          benefit == "**NEVER RECORDED** (fields card, reasons together of event k)", benefit)
    use, _ = w.cells("old")
    check("a field older than the window has no note", use == "0", use)


def test_min():
    events = [event("p", n=v) for v in (0, 1, 2, 5, True, "3")]
    events += [event("p", n=[0, 4]), event("p")]
    w = World({"a": (T("p"), T("p", where={"n": {"min": 1}}, note="what is | left out")),
               "b": (T("p", where={"n": {"min": 2}}), T("p", where={"n": {"min": 5}})),
               "c": ({"source": "telemetry", "agent": "x", "note": "agent note"}, NM)}, events)
    use, benefit = w.cells("a")
    check("min counts numbers at least N, no booleans or text", number(benefit) == "4", benefit)
    check("min is part of an unfiltered use", "4 / 8 = 50.0%" in benefit, benefit)
    use, benefit = w.cells("b")
    check("a higher min is part of a lower one", number(use) == "3" and "1 / 3" in benefit, (use, benefit))
    out = w.run("--dry-run").stdout
    check("min and note are shown in words",
          "| telemetry: p; n >= 1; note: what is / left out |" in out
          and "| telemetry: sessions with agent x; note: agent note |" in out, out)
    usage = load_usage()
    part = usage.is_part_of
    low, high = T("a", where={"n": {"min": 1}}), T("a", where={"n": {"min": 2}})
    check("a lower min is not part of a higher one", not part(low, high))
    check("values at least N are part of min", part(T("a", where={"n": [1, 2]}), low))
    check("a value under N is not", not part(T("a", where={"n": [0, 2]}), low))
    check("a boolean is not", not part(T("a", where={"n": True}), low))
    check("min is not part of a list of values", not part(low, T("a", where={"n": [1, 2]})))


def test_no_model_no_network():
    w = World({"a": (T("k"), R("item_end"))}, [event("k")],
              {"wego-a": [{"evento": "item_end", "quando": "2026-12-20T10:00:00"}]})
    fake = w.root / "path"
    fake.mkdir()
    marker = w.root / "claude-was-called"
    (fake / "claude").write_text(f"#!/bin/sh\ntouch '{marker}'\n")
    (fake / "claude").chmod(0o755)
    old_path = os.environ["PATH"]
    os.environ["PATH"] = f"{fake}{os.pathsep}{old_path}"
    try:
        p = w.run()
    finally:
        os.environ["PATH"] = old_path
    check("runs with a fake claude first in PATH and never calls it",
          p.returncode == 0 and w.table() and not marker.exists(), p.stderr)

    tried = []

    class Blocked(BaseException):
        pass

    def block(name):
        def refuse(*a, **k):
            tried.append(name)
            raise Blocked(name)
        return refuse

    targets = [(socket.socket, "__init__"), (subprocess.Popen, "__init__")]
    targets += [(os, n) for n in ("system", "fork", "posix_spawn", "posix_spawnp", "execv", "execve")
                if hasattr(os, n)]
    saved = [(owner, name, owner.__dict__[name]) for owner, name in targets]
    env = os.environ.get("CEPA_TELEMETRY_DIR")
    os.environ["CEPA_TELEMETRY_DIR"] = str(w.ledger)
    code, out = None, io.StringIO()
    try:
        for owner, name in targets:
            setattr(owner, name, block(name))
        with contextlib.redirect_stdout(out):
            code = load_usage().main(["--root", str(w.root), "--runs-root", str(w.runs),
                                      "--until", "2026-12-30"])
    except Blocked:
        pass
    finally:
        for owner, name, value in saved:
            setattr(owner, name, value)
        if env is None:
            del os.environ["CEPA_TELEMETRY_DIR"]
        else:
            os.environ["CEPA_TELEMETRY_DIR"] = env
    check("runs in process with sockets and processes blocked",
          code == 0 and not tried and "table written" in out.getvalue(), (code, tried))


def test_ledger_errors():
    for label, events, raw in (("missing", [], ""), ("of only bad lines", [], "nonsense\n"),
                               ("with no wego event in the window", [event("k", repo="cepa")], "")):
        w = World({"a": (T("k"), NM)}, events, raw=raw)
        before = (w.sheets / "a.md").read_bytes()
        p = w.run()
        why = "no event of a wego-" if "window" in label else "ledger is missing or empty"
        check(f"ledger {label}: exit 1, no table, sheet untouched, says why",
              p.returncode == 1 and not w.table() and (w.sheets / "a.md").read_bytes() == before
              and "Nothing written" in p.stderr and why in p.stderr, (p.returncode, p.stderr))
    w = World({"a": (T("k"), NM)}, [event("k")],
              raw='{"broken\n[1]\n{"ts": "soon", "event": "k"}\n{"ts": "2026-12-20T00:00:00+00:00"}\n'
                  '{"ts": "2026-12-20T00:00:00+00:00", "event": 7}\n\n')
    p = w.run("--dry-run")
    check("malformed lines are skipped and counted, blank ones are not",
          "Malformed lines skipped in the whole source: 5." in p.stdout and "| 1 (recorded since 2026-12-20) |" in p.stdout,
          p.stdout + p.stderr)


def test_pointer_and_rerun():
    w = World({"a": (T("k"), NM), "b": (T("k"), NM)}, [event("k")])
    w.sheet("b", {"use": T("k"), "benefit": NM}, extra="measured_in: docs/features/usage/2026-01-01.md\n")
    a, b = w.sheets / "a.md", w.sheets / "b.md"
    a.write_bytes(a.read_bytes().replace(b"\n", b"\r\n"))
    b.write_bytes(b.read_bytes().replace(b"\n", b"\r\n"))
    old_a, old_b = a.read_bytes(), b.read_bytes()
    p = w.run("--dry-run")
    check("--dry-run writes nothing", p.returncode == 0 and not w.table() and a.read_bytes() == old_a)
    p = w.run()
    line = b"measured_in: docs/features/usage/2026-12-30.md"
    check("the table is written", p.returncode == 0 and "| Feature |" in w.table(), p.stderr)
    new_a = a.read_bytes()
    check("the line is added right after measure, the rest is byte-identical",
          new_a.replace(line + b"\r\n", b"") == old_a and line + b"\r\nwhere_seen" in new_a, new_a)
    check("the command says what it wrote",
          "2 sheets, table written to docs/features/usage/2026-12-30.md" in p.stdout, p.stdout)
    check("an existing line is replaced, the body one is not",
          b.read_bytes() == old_b.replace(b"docs/features/usage/2026-01-01.md",
                                          b"docs/features/usage/2026-12-30.md"), b.read_bytes())
    first = (w.table(), new_a, b.read_bytes())
    w.run()
    check("a rerun changes nothing", (w.table(), a.read_bytes(), b.read_bytes()) == first)
    w.log([event("k", day="2027-01-05")])
    w.run()
    check("events after --until leave the table as it was", w.table() == first[0], w.table())
    w.run(until="2026-12-25")
    check("an older table does not move the pointer back",
          w.table("2026-12-25") and b.read_bytes() == first[2], b.read_bytes())


def test_pointer_lands_after_the_whole_block():
    added = "measured_in: docs/features/usage/2026-12-30.md"
    for label, old, new in (
            ("a blank line in measure", "\n  benefit:", "\n\n  benefit:"),
            ("an unindented comment in measure", "\n  benefit:", "\n# why\n  benefit:"),
            ("both, then the end of the header", "\nwhere_seen: here", "\n\n# tail"),
            ("a quoted measure key", "measure:", '"measure":'),
            ("a tab-only line in a quoted reason", '"nothing records', '"nothing\n\t\n  records')):
        for eol in (b"\n", b"\r\n"):
            w = World({"a": (T("k"), NM)}, [event("k")])
            a = w.sheets / "a.md"
            a.write_bytes(a.read_bytes().replace(old.encode(), new.encode()).replace(b"\n", eol))
            before = a.read_bytes()
            first, second = w.run(), w.run()
            after, line = a.read_bytes(), added.encode() + eol
            head = after.split(b"---")[1]
            check(f"{label} ({eol!r}): line after the block, rest unchanged, still loads",
                  first.returncode == second.returncode == 0 and after.replace(line, b"") == before
                  and (line + b"where_seen" in head or head.endswith(line)), (after, second.stderr))
    # a flow mapping closed at column 0 leaves no safe place for the line
    w = World({"a": (T("k"), NM), "b": (T("k"), NM)}, [event("k")])
    b = w.sheets / "b.md"
    flow = 'measure: {use: %s,\n  benefit: %s\n}\n' % (json.dumps(T("k")), json.dumps(NM))
    b.write_text("---\nid: b\nname: B\ngroup: session\nnext_version: keep\n" + flow + "---\n")
    before = [(w.sheets / n).read_bytes() for n in ("a.md", "b.md")]
    p = w.run()
    check("a header the line would break is refused and nothing is written",
          p.returncode == 1 and "b.md: `measured_in` cannot be set" in p.stderr and not w.table()
          and [(w.sheets / n).read_bytes() for n in ("a.md", "b.md")] == before, p.stderr)


def test_defaults():
    w = World({"a": (T("k"), R("item_end"))})
    (w.root / "bin").mkdir()
    for name in ("features-usage.py", "features-index.py"):
        (w.root / "bin" / name).write_bytes((REPO / "bin" / name).read_bytes())
    home = w.root / "home"
    ledger = home / ".claude" / "cepa-telemetry"
    runs = home / "coding" / "wego" / "wego-a" / ".claude" / "queues" / "q" / "until"
    for folder in (ledger, runs):
        folder.mkdir(parents=True)
    (ledger / "events-2026-12.jsonl").write_text(json.dumps(event("k")) + "\n")
    (runs / "1.jsonl").write_text('{"evento": "item_end", "quando": "2026-12-20T10:00:00"}\n')
    env = {**os.environ, "HOME": str(home), "PYTHONUSERBASE": site.getuserbase()}
    env.pop("CEPA_TELEMETRY_DIR", None)
    p = subprocess.run([sys.executable, str(w.root / "bin" / "features-usage.py"), "--until", "2026-12-30"],
                       env=env, cwd=home, capture_output=True, text=True, timeout=60)
    check("default root, runs root and ledger",
          p.returncode == 0 and w.table().count("1 (recorded since 2026-12-20)") == 2, (p.stderr, w.table()))


def test_cells():
    """One row per sheet: (use, benefit, expected use cell, expected benefit cell)."""
    agents = lambda *a: {"source": "telemetry", "agent": list(a)}
    events = [
        event("p", day="2026-12-01", cmd="x:a", flag=True, n=1),
        event("p", day="2026-12-01", cmd="x:b", flag=False, n=1),
        event("s", day="2026-12-27", v=1), event("s", day="2026-12-29", v=2),
        event("old", day="2026-12-05"), event("young", day="2026-12-27"),
        event("token_usage", day="2026-12-05", sessao="s1", por_agente={"p:dev": {}}),
        event("token_usage", day="2026-12-20", sessao="s1", por_agente={"p:dev": {}}),
        event("token_usage", por_agente={"p:dev": {}}),
        event("token_usage", sessao="", por_agente={"p:dev": {}}),
        event("token_usage", sessao=["s9"], por_agente={"p:dev": {}}),
        event("token_usage", sessao=9, por_agente={"p:dev": {}}),
        event("token_usage", sessao="s2", por_agente=["p:dev", "p:list"]),
        event("token_usage", sessao="s3", por_agente=5),
    ]
    ab = {"cmd": ["x:a", "x:b"]}
    table = {
        "zero": (T("p", where={"cmd": "no"}), T("p", where={"cmd": "no", "flag": True}), "0", "0"),
        "gone": (T("p"), T("p", where={"ghost": 1}), "2", "**NEVER RECORDED** (field ghost of event p)"),
        "shape": (T("s", where={"v": [1, 2]}), NM, "2 (recorded since 2026-12-27)", None),
        "agent": (agents("p:dev"), NM, "1 (recorded since 2026-12-05)", None),
        "list": (agents("p:list"), agents("p:dev", "p:ghost"),
                 "**NEVER RECORDED** (agent p:list)", "1 (recorded since 2026-12-05)"),
        "oldest": (T(["young", "old"]), NM, "2 (recorded since 2026-12-05)", None),
        "samemin": (T("p", where={"n": {"min": 1}}), T("p", where={"n": {"min": 1}, "flag": True}),
                    "2", "1; 1 / 2 = 50.0%"),
        "subset": (T("p", where=ab), T("p", where={"cmd": "x:a"}), "2", "1; 1 / 2 = 50.0%"),
        "absent": (T("p", where={f: 1 for f in "hcafbged"}), NM,
                   "**NEVER RECORDED** (field a, b, c, d, e, f, g, h of event p)", None),
    }
    w = World({k: v[:2] for k, v in table.items()}, events)
    for ident, (_, _, use, benefit) in table.items():
        got = w.cells(ident)
        check(f"cells of {ident}", got == (use, benefit or "not measured: nothing records it"), got)


def test_whole_table():
    w = World({"z": (T("k"), NM), "a": (T("k"), R("item_end")), "q": (NM, NM)}, [event("k")] * 1000,
              {"wego-a": [{"evento": "item_end", "quando": "2026-12-20T10:00:00"}]})
    (w.ledger / "events-2026-11.jsonl").write_text(json.dumps(event("k")) + "\n")
    (w.ledger / "events-2026-10.jsonl").write_text(
        "".join(json.dumps(e) + "\n" for e in (event("k", day="2026-10-01"), event("k", repo="cepa"))))
    for ident, old, new in (("a", "next_version: keep", "next_version: cut"),
                            ("q", "group: session", "group: queue")):
        path = w.sheets / f"{ident}.md"
        path.write_text(path.read_text().replace(old, new))
    head = "| Feature | Use | Counted as use | Benefit | Counted as benefit |\n|---|---|---|---|---|\n"
    since = "(recorded since 2026-12-20)"
    nm = "not measured: nothing records it"
    expected = (
        "# Use and benefit per feature, 2026-12-30\n\n"
        "Generated by `bin/features-usage.py` from the `measure` key of each sheet. Do not edit by hand.\n\n"
        "- Window: 2026-12-01 to 2026-12-30, both included (30 days).\n"
        "- Filter: only repositories whose name starts with `wego-`.\n"
        "- Source read: telemetry ledger (events-*.jsonl). In the window: 1,001 events kept, 1 left out by the "
        "filter, from 2 files with kept events. Malformed lines skipped in the whole source: 0.\n"
        "- Source read: run records (.claude/queues/*/until/*.jsonl). In the window: 1 records kept, 0 left out "
        "by the filter, from 1 files with kept records. Malformed lines skipped in the whole source: 0.\n\n"
        "`0`: the event kind exists in the source and none matched. `not measured`: nothing records it. "
        "**NEVER RECORDED**: the event, agent or field declared is absent from every record read, of every month "
        "(run records are read only under the runs root). `recorded since`: the kind, or a field the count "
        "depends on, is younger than the window, so the count covers only part of it.\n\n"
        f"## Queue\n\n{head}| [Name q](../q.md) | {nm} |  | {nm} |  |\n\n"
        f"## Session\n\n{head}| [Name z](../z.md) | 1,001 | telemetry: k | {nm} |  |\n"
        f"| [Name a](../a.md) | 1,001 | telemetry: k | 1 {since} | runs: item_end |\n")
    out = w.run("--dry-run").stdout
    check("the whole table, byte for byte", out == expected, out)


def test_odd_input():
    w = World({"a": (T("k"), R("item_end"))},
              [event("k", day="2026-12-30", at="23:00:00")],  # no zone: read as UTC
              {"wego-a": [{"evento": "item_end", "quando": "2026-12-20T10:00:00", "repo": "cepa"}]},
              raw='   \n' + "[" * 100000 + '\n{"ts": "0001-01-01T00:00:00+14:00", "event": "k"}\n')
    with open(w.ledger / "events-2026-12.jsonl", "ab") as f:
        f.write(json.dumps(event("k", note="@")).encode().replace(b"@", b"\xff") + b"\n")
    (w.ledger / "other.jsonl").write_text(json.dumps(event("k")) + "\n")
    queue = w.runs / "wego-a" / ".claude" / "queues" / "q"
    (queue / "other").mkdir()
    for stray in (queue / "other" / "1.jsonl", queue / "1.jsonl", w.runs / "wego-a" / "1.jsonl"):
        stray.write_text('{"evento": "item_end", "quando": "2026-12-20T10:00:00"}\n')
    p = w.run("--dry-run", env=WEST)
    check("odd lines: two malformed, no crash", p.returncode == 0
          and "Malformed lines skipped in the whole source: 2." in p.stdout, p.stderr)
    got = w.cells("a", env=WEST)
    check("only event and run files are read, the folder names the repository",
          [number(c) for c in got] == ["2", "1"], got)
    for days in ("1000000", str(10 ** 30)):
        p = w.run("--days", days)
        check(f"--days {days[:8]} is a clean error", p.returncode == 2 and "before year 1" in p.stderr
              and "Traceback" not in p.stderr and not w.table(), p.stderr)
    (w.sheets / "usage").mkdir()
    (w.sheets / "usage" / "notes.md").write_text("not a table")
    w.run()
    check("the pointer names a dated table",
          "measured_in: docs/features/usage/2026-12-30.md\n" in (w.sheets / "a.md").read_text())


def test_sheet_refusals():
    def refused(*edits):
        w = World({"a": (T("k"), NM), "z": (T("k"), NM)}, [event("k")])
        for ident, old, new in edits:
            path = w.sheets / f"{ident}.md"
            path.write_text(path.read_text().replace(old, new))
        p = w.run()
        return p.returncode, p.stderr.splitlines(), w
    for label, old, new, words in (
            ("no id", "id: a\n", "", "a.md: missing key `id`"),
            ("an unknown next_version", "next_version: keep", "next_version: maybe",
             "a.md: unknown group or next_version")):
        code, lines, w = refused(("a", old, new))
        check(f"refuses a sheet with {label}", code == 1 and words in lines and not w.table(), lines)
    code, lines, w = refused(("a", "name: Name a", "name: [x"), ("z", "id: z\n", ""))
    try:
        index.load(w.sheets / "a.md")
        first = ""
    except Exception as err:
        first = str(err).splitlines()[0]
    check("every bad sheet is named, one line each, no traceback",
          code == 1 and lines == [f"a.md: {first}", "z.md: missing key `id`", "Nothing written."], lines)


def test_validator():
    good = T("k")
    refused = {
        "not a mapping": [1],
        "a missing side": {"use": good},
        "an extra side": {"use": good, "benefit": NM, "cost": NM},
        "a side that is not a mapping": {"use": "k", "benefit": NM},
        "an unknown key": {"use": {**good, "wher": {}}, "benefit": NM},
        "an unknown source": {"use": {"source": "ledger", "event": "k"}, "benefit": NM},
        "no event and no agent": {"use": {"source": "telemetry"}, "benefit": NM},
        "event and agent": {"use": {**good, "agent": "a"}, "benefit": NM},
        "an empty event list": {"use": T([]), "benefit": NM},
        "an event that is not a name": {"use": T(3), "benefit": NM},
        "agent over runs": {"use": {"source": "runs", "agent": "a"}, "benefit": NM},
        "agent with where": {"use": {"source": "telemetry", "agent": "a", "where": {"x": 1}}, "benefit": NM},
        "agent with distinct": {"use": {"source": "telemetry", "agent": "a", "distinct": "x"}, "benefit": NM},
        "an empty distinct": {"use": T("k", distinct=""), "benefit": NM},
        "an empty where": {"use": T("k", where={}), "benefit": NM},
        "a where value that is a mapping": {"use": T("k", where={"x": {"y": 1}}), "benefit": NM},
        "an empty where list": {"use": T("k", where={"x": []}), "benefit": NM},
        "not_measured with another key": {"use": {**NM, "source": "runs"}, "benefit": NM},
        "an empty reason": {"use": {"not_measured": " "}, "benefit": NM},
        "a min that is not a number": {"use": T("k", where={"x": {"min": "1"}}), "benefit": NM},
        "a boolean min": {"use": T("k", where={"x": {"min": True}}), "benefit": NM},
        "min with another key": {"use": T("k", where={"x": {"min": 1, "max": 2}}), "benefit": NM},
        "an empty note": {"use": T("k", note=" "), "benefit": NM},
        "a note that is not text": {"use": T("k", note=3), "benefit": NM},
        "a note of two lines": {"use": T("k", note="a\nb"), "benefit": NM},
        "a note with a carriage return": {"use": T("k", note="a\rb"), "benefit": NM},
        "a long note": {"use": T("k", note="x" * 121), "benefit": NM},
        "a note beside not_measured": {"use": {**NM, "note": "x"}, "benefit": NM},
        "the same count twice but for the note": {"use": good, "benefit": T("k", note="x")},
        "the same min twice": {"use": T("k", where={"x": {"min": 1}}),
                               "benefit": T("k", where={"x": {"min": 1.0}})},
        "the same count twice": {"use": good, "benefit": T(["k"])},
        "an event list with a non-name": {"use": T(["a", 3]), "benefit": NM},
        "a where list with a non-value": {"use": T("k", where={"x": ["a", None]}), "benefit": NM},
        "a where field that is not a name": {"use": T("k", where={"": "a"}), "benefit": NM},
        "the same values in another order": {"use": T("k", where={"x": ["a", "b"]}),
                                             "benefit": T("k", where={"x": ["b", "a"]})},
        "the same filtered count twice": {"use": T("k", where={"x": "a"}),
                                          "benefit": T("k", where={"x": ["a"]})},
    }
    for label, measure in refused.items():
        check(f"refuses {label}", index.measure_problems(measure))
    for value in (None, [1]):
        found = index.measure_problems(value)
        check("says `measure` is not a mapping", found == ["measure is not a mapping"], found)
    for measure in ({"use": good, "benefit": T("k", where={"x": True})}, {"use": NM, "benefit": NM},
                    {"use": good, "benefit": T("k", where={"x": 1.5})},
                    {"use": good, "benefit": T("k", where={"x": {"min": 1}}, note="x" * 120)},
                    {"use": T("k", where={"x": {"min": 1}}), "benefit": T("k", where={"x": {"min": 2}})},
                    {"use": T("k", where={"x": {"min": 1}}), "benefit": T("k", where={"x": "min 1.0"})},
                    {"use": {"source": "telemetry", "agent": ["a"]}, "benefit": R("k", distinct="id")}):
        check("accepts a valid measure", index.measure_problems(measure) == [],
              index.measure_problems(measure))
    w = World({"a": (T("k"), NM)}, [event("k")])
    w.sheet("bad", {"use": {"source": "ledger", "event": "k"}, "benefit": NM})
    p = w.run()
    check("the command refuses an invalid sheet with the same words",
          p.returncode == 1 and "bad.md: measure.use: source `ledger`" in p.stderr and not w.table(),
          p.stderr)


def test_table_layout():
    events = [event("p", cmd="x:a", flag=True, card="C1"),
              event("token_usage", sessao="s", por_agente={"p:dev": {}})]
    w = World({"b": (T("p", where={"cmd": ["x:a", "x:b"], "flag": True}, distinct="card"), NM),
               "a": ({"source": "telemetry", "agent": "p:dev"}, NM),
               "c": (NM, NM)}, events)
    c = w.sheets / "c.md"
    c.write_text(c.read_text().replace("group: session", "group: queue")
                 .replace("next_version: keep", "next_version: cut"))
    (w.sheets / "README.md").write_text("index, not a sheet")
    p = w.run("--dry-run")
    out = p.stdout
    check("the index file is not read as a sheet", p.returncode == 0, p.stderr)
    check("each side says in words what was counted",
          "| telemetry: p; cmd = x:a or x:b; flag = true; distinct card per repository |" in out
          and "| telemetry: sessions with agent p:dev |" in out, out)
    check("rows are grouped as the index and sorted by id",
          0 < out.find("## Queue") < out.find("[Name c]") < out.find("## Session")
          < out.find("[Name a]") < out.find("[Name b]"), out)
    check("the legend explains a field never recorded and a young one",
          "the event, agent or field declared is absent" in out
          and "the kind, or a field the count depends on, is younger" in out, out)
    d = w.sheets / "a.md"
    sound = d.read_text()
    for label, broken, words in (
            ("a sheet with no name", sound.replace("name: Name a\n", ""), "missing key `name`"),
            ("an unknown group", sound.replace("group: session", "group: misc"), "unknown group"),
            ("a sheet with no header", "text", "a.md: no YAML header")):
        d.write_text(broken)
        p = w.run()
        check(f"refuses {label}", p.returncode == 1 and words in p.stderr and not w.table(), p.stderr)
    none = World({}, [event("k")])
    p = none.run()
    check("a folder with no sheet is an error", p.returncode == 1 and "no feature sheet" in p.stderr,
          p.stderr)


def files(w):
    """Every sheet and table of the world, with its bytes."""
    return {str(p): p.read_bytes() for p in w.sheets.rglob("*.md") if p.is_file()}


def refused_untouched(w, label, words, *args):
    before = files(w)
    p = w.run(*args)
    check(f"{label}: exit 1, says why, nothing written",
          p.returncode == 1 and words in p.stderr and "Nothing written" in p.stderr
          and "Traceback" not in p.stderr and files(w) == before, (p.returncode, p.stderr))


def two_sheets():
    return World({"a": (T("k"), NM), "b": (T("k"), NM)}, [event("k")])


def test_headers_refused():
    old = "measured_in: docs/features/usage/2026-01-01.md\n"
    for label, edit in (
            ("a header with lone CR line ends", lambda t: t.replace("\n", "\r")),
            ("one lone CR in a CRLF header",
             lambda t: t.replace("\n", "\r\n").replace("keep\r\n", "keep\r")),
            ("a measured_in folded by hand",
             lambda t: t.replace("where_seen", old.replace(" ", "\n  ") + "where_seen")),
            ("two measured_in lines", lambda t: t.replace("where_seen", old + old + "where_seen"))):
        w = two_sheets()
        b = w.sheets / "b.md"
        b.write_bytes(edit(b.read_text()).encode())
        words = "b.md: the header has lone CR line ends" if "CR" in label else "b.md: `measured_in` cannot be set"
        refused_untouched(w, label, words)
        refused_untouched(w, f"{label}, --dry-run", words, "--dry-run")
    w = two_sheets()
    b = w.sheets / "b.md"
    b.write_text(b.read_text().replace("id: b", "id: 7"))
    refused_untouched(w, "an id that is a number", "b.md: id `7` differs from the file name")


def test_file_system_errors():
    w = two_sheets()
    (w.ledger / "events-x.jsonl").mkdir()
    refused_untouched(w, "a folder named as a ledger file", "events-x.jsonl")
    w = two_sheets()
    (w.sheets / "usage").write_text("a file")
    (w.sheets / "usage").chmod(0o755)  # executable: permissions alone would let it pass
    refused_untouched(w, "a file where the tables folder goes", f"{w.sheets / 'usage'}: cannot be written")
    w = two_sheets()
    (w.sheets / "usage" / "2026-12-30.md").mkdir(parents=True)
    refused_untouched(w, "a folder where the table goes", "2026-12-30.md: cannot be written")

    if os.geteuid() == 0:
        print("  skip  read-only sheet, table and folder: running as root, which writes them anyway")
    else:
        for label, target in (("a read-only sheet", "b.md"), ("a read-only table", "usage/2026-12-30.md"),
                              ("a read-only tables folder", "usage")):
            w = two_sheets()
            path = w.sheets / target
            if target.startswith("usage"):
                (w.sheets / "usage").mkdir()
                if target.endswith(".md"):
                    path.write_text("old table")
            mode = path.stat().st_mode
            path.chmod(mode & ~0o222)
            try:
                refused_untouched(w, label, f"{path}: cannot be written")
            finally:
                path.chmod(mode)

    # an error that no check can foresee: the second sheet fails in the middle of writing
    w = two_sheets()
    real, env = Path.write_bytes, os.environ.get("CEPA_TELEMETRY_DIR")

    def full(path, data):
        if path.name == "b.md":
            raise OSError(28, "No space left on device")
        return real(path, data)

    err, code = io.StringIO(), None
    os.environ["CEPA_TELEMETRY_DIR"] = str(w.ledger)
    Path.write_bytes = full
    try:
        with contextlib.redirect_stderr(err):
            code = load_usage().main(["--root", str(w.root), "--runs-root", str(w.runs), "--until", "2026-12-30"])
    except OSError as e:
        code = repr(e)
    finally:
        Path.write_bytes = real
        if env is None:
            del os.environ["CEPA_TELEMETRY_DIR"]
        else:
            os.environ["CEPA_TELEMETRY_DIR"] = env
    said = err.getvalue()
    check("an error in the middle of writing: exit 1, names the file, says to run again",
          code == 1 and len(said.splitlines()) == 1 and str(w.sheets / "b.md") in said
          and "some files may already be written" in said and "run again" in said
          and "Nothing written" not in said, (code, said))


def test_index():
    head = {k: "x" for k in index.REQUIRED}
    head.update(id="a", group="session", state="removed", next_version="keep",
                measure={"use": NM, "benefit": NM})
    body = "\n".join(index.SECTIONS)
    path = Path(tempfile.mkdtemp()) / "a.md"
    path.write_text("x")
    found = index.problems(path, head, body)
    check("a sound sheet passes", found == [], found)
    found = index.problems(path, {k: v for k, v in head.items() if k != "measure"}, body)
    check("the index requires `measure`", found == ["missing key `measure`"], found)
    found = index.problems(path, dict(head, measure={"use": NM}), body)
    check("the index validates `measure`", found == ["measure: missing `benefit`"], found)
    found = index.problems(path, dict(head, id=7), body)
    check("the index refuses an id other than the file name", found == ["id `7` differs from the file name"], found)
    found = index.problems(path, dict(head, measured_in="docs/features/usage/1999-01-01.md"), body)
    check("the index refuses a table that does not exist",
          found == ["measured_in `docs/features/usage/1999-01-01.md` does not exist"], found)
    keys = ("id name promise pain group state evidence evidence_source use_30d use_source "
            "where_seen pieces harness_needs next_version next_version_note measure").split()
    lost = [k for k in keys if f"missing key `{k}`" not in
            index.problems(path, {n: v for n, v in head.items() if n != k}, body)]
    check("each required key is demanded", not lost, lost)
    root, index.ROOT = index.ROOT, Path(tempfile.mkdtemp())
    (index.ROOT / "tables").mkdir()
    (index.ROOT / "tables" / "t.md").write_text("x")
    for label, target, sound in (("a table under the repository", "tables/t.md", True),
                                 ("a folder as a table", "tables", False)):
        found = index.problems(path, dict(head, measured_in=target), body)
        check(f"measured_in: {label}", (found == []) is sound, found)
    index.ROOT = root
    real = index.DIR
    index.DIR = Path(tempfile.mkdtemp())
    (index.DIR / "usage").mkdir()
    check("no table, no link", "latest table" not in index.render([head]))
    for name in ("2026-12-01.md", "2027-01-01.md", "notes.md"):
        (index.DIR / "usage" / name).write_text("x")
    out = index.render([head])
    check("the index links the newest dated table",
          "[2027-01-01](usage/2027-01-01.md)" in out and "notes" not in out, out)
    index.DIR = real


def test_real_sheets():
    sheets = [p for p in sorted(index.DIR.glob("*.md")) if p.name != "README.md"]
    bad = {}
    for path in sheets:
        head, _ = index.load(path)
        found = index.measure_problems(head.get("measure"))
        if found:
            bad[path.name] = found
    check(f"all {len(sheets)} real sheets carry a valid measure", sheets and not bad, bad)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)
