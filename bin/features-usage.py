#!/usr/bin/env python3
"""Computes use and benefit of each feature sheet and writes a dated table.

Each sheet in docs/features/ declares in `measure` which events count as use
and which as benefit (format in docs/next-major-version.md, section 5.4). Only
repositories whose name starts with `wego-` are counted: Cepa's own tests write
into the same ledger. Reads local files only, so it costs no model quota.

    bin/features-usage.py                              # the 30 days ending today
    bin/features-usage.py --days 7 --until 2026-12-30
    bin/features-usage.py --dry-run                    # print, write nothing

Writes docs/features/usage/<until>.md and points the `measured_in` line of each
sheet at the newest table in that folder. Then run bin/features-index.py.

The window is the N calendar days ending on `--until`, both ends included:
telemetry timestamps are read in UTC, run records in the local time they carry.
"""

import argparse
import importlib.util
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location(
    "features_index", Path(__file__).resolve().parent / "features-index.py")
index = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(index)

PREFIX = "wego-"
POINTER = re.compile(r"^measured_in:[^\r\n]*", re.M)


class Refused(Exception):
    pass


def telemetry_day(record):
    ts = datetime.fromisoformat(str(record["ts"]).replace("Z", "+00:00"))
    return (ts.astimezone(timezone.utc) if ts.tzinfo else ts).date()


def run_day(record):
    return datetime.fromisoformat(str(record["quando"])).date()


class Source:
    """The records of one source: those in the window of `wego-` repositories,
    and, over every record read, when each event kind, set of fields and agent
    first showed."""

    def __init__(self, name_key, day_of, start, until):
        self.name_key, self.day_of, self.start, self.until = name_key, day_of, start, until
        self.kept, self.files = [], set()
        self.first_event, self.first_agent, self.first_shape = {}, {}, {}
        self.read = self.wego = self.left_out = self.malformed = 0

    def add(self, path, repo=None):
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                record = json.loads(line)
                day = self.day_of(record)
                kind = record[self.name_key]
                if not isinstance(kind, str):
                    raise ValueError("no event name")
            except (ValueError, KeyError, TypeError, OverflowError, RecursionError):
                self.malformed += 1
                continue
            name = repo or str(record.get("repo"))
            self.read += 1
            self.wego += name.startswith(PREFIX)
            self.first_event[kind] = min(day, self.first_event.get(kind, day))
            shape = kind, frozenset(k for k, v in record.items() if v not in (None, ""))
            self.first_shape[shape] = min(day, self.first_shape.get(shape, day))
            agents = record.get("por_agente")
            for agent in agents if isinstance(agents, dict) else []:
                self.first_agent[agent] = min(day, self.first_agent.get(agent, day))
            if not self.start <= day <= self.until:
                continue
            if name.startswith(PREFIX):
                self.kept.append((name, kind, record))
                self.files.add(path)
            else:
                self.left_out += 1


def read_telemetry(folder, start, until):
    source = Source("event", telemetry_day, start, until)
    for path in sorted(folder.glob("events-*.jsonl")):
        source.add(path)
    if not source.read:
        raise Refused("the telemetry ledger is missing or empty")
    if not source.kept:
        raise Refused(f"no event of a {PREFIX} repository between {start} and {until}")
    return source


def read_runs(root, start, until):
    source = Source("evento", run_day, start, until)
    for path in sorted(root.glob("*/.claude/queues/*/until/*.jsonl")):
        source.add(path, repo=path.relative_to(root).parts[0])
    if not source.kept:
        raise Refused(f"no run record of a {PREFIX} directory under the runs root "
                      f"between {start} and {until}")
    return source


def matches(record, where):
    for field, wanted in where.items():
        if field not in record:
            return False
        got = index.as_list(record[field])
        if isinstance(wanted, dict):
            if not any(index.is_number(g) and g >= wanted["min"] for g in got):
                return False
        elif not any(g == w for g in got for w in index.as_list(wanted)):
            return False
    return True


def count(side, source):
    if "agent" in side:
        agents = set(index.as_list(side["agent"]))
        return len({r.get("sessao") for _, _, r in source.kept
                    if isinstance(r.get("sessao"), str) and r["sessao"] and isinstance(r.get("por_agente"), dict)
                    and agents & set(r["por_agente"])})
    events = set(index.as_list(side["event"]))
    found = [(repo, r) for repo, kind, r in source.kept
             if kind in events and matches(r, side.get("where", {}))]
    field = side.get("distinct")
    if not field:
        return len(found)
    return len({(repo, json.dumps(r[field], sort_keys=True))
                for repo, r in found if r.get(field) not in (None, "")})


def within(narrow, wide):
    """True when every value the `where` entry `narrow` accepts, `wide` accepts."""
    if isinstance(wide, dict):
        if isinstance(narrow, dict):
            return narrow["min"] >= wide["min"]
        return all(index.is_number(v) and v >= wide["min"] for v in index.as_list(narrow))
    return not isinstance(narrow, dict) and set(index.as_list(narrow)) <= set(index.as_list(wide))


def is_part_of(benefit, use):
    """True when everything `benefit` counts is also counted by `use`."""
    if "event" not in benefit or "event" not in use or benefit["source"] != use["source"]:
        return False
    if benefit.get("distinct") != use.get("distinct"):
        return False
    narrow = benefit.get("where", {})
    return set(index.as_list(benefit["event"])) <= set(index.as_list(use["event"])) and all(
        field in narrow and within(narrow[field], values)
        for field, values in use.get("where", {}).items())


def result(side, sources):
    """(number or None, the text of the cell)."""
    if "not_measured" in side:
        return None, f"not measured: {side['not_measured']}"
    source = sources[side["source"]]
    key, first = ("agent", source.first_agent) if "agent" in side else ("event", source.first_event)
    names = index.as_list(side[key])
    seen = [first[n] for n in names if n in first]
    if not seen:
        return None, f"**NEVER RECORDED** ({key} {', '.join(names)})"
    since = min(seen)
    fields = set(side.get("where", {})) | ({side["distinct"]} if "distinct" in side else set())
    if fields:
        shapes = {s: day for s, day in source.first_shape.items() if s[0] in names}
        carried = [day for (_, keys), day in shapes.items() if fields <= keys]
        if not carried:
            absent = sorted(f for f in fields if not any(f in keys for _, keys in shapes))
            what = (f"field {', '.join(absent)}" if absent
                    else f"fields {', '.join(sorted(fields))} together")
            return None, f"**NEVER RECORDED** ({what} of event {', '.join(names)})"
        since = min(carried)
    number = count(side, source)
    notes = []
    if since > source.start:
        notes.append(f"recorded since {since}")
    missing = [n for n in names if n not in first]
    if key == "event" and missing:
        notes.append(f"never recorded: {', '.join(missing)}")
    return number, f"{number:,}" + (f" ({'; '.join(notes)})" if notes else "")


def declared(side):
    if "not_measured" in side:
        return ""
    note = f"; note: {side['note']}" if "note" in side else ""
    if "agent" in side:
        return f"telemetry: sessions with agent {', '.join(index.as_list(side['agent']))}{note}"
    text = f"{side['source']}: {', '.join(index.as_list(side['event']))}"
    for field, values in side.get("where", {}).items():
        if isinstance(values, dict):
            text += f"; {field} >= {values['min']}"
            continue
        shown = [json.dumps(v) if isinstance(v, bool) else str(v) for v in index.as_list(values)]
        text += f"; {field} = {' or '.join(shown)}"
    if "distinct" in side:
        text += f"; distinct {side['distinct']} per repository"
    return text + note


def row(head, sources):
    use, benefit = head["measure"]["use"], head["measure"]["benefit"]
    used, use_text = result(use, sources)
    got, benefit_text = result(benefit, sources)
    if used and got is not None and is_part_of(benefit, use):
        benefit_text += f"; {got:,} / {used:,} = {100 * got / used:.1f}%"
    cells = [f"[{head['name']}](../{head['id']}.md)", use_text, declared(use),
             benefit_text, declared(benefit)]
    return "| " + " | ".join(index.cell(c) for c in cells) + " |"


def render(sheets, sources, start, until):
    days = (until - start).days + 1
    lines = [
        f"# Use and benefit per feature, {until}",
        "",
        "Generated by `bin/features-usage.py` from the `measure` key of each sheet. Do not edit by hand.",
        "",
        f"- Window: {start} to {until}, both included ({days} days).",
        f"- Filter: only repositories whose name starts with `{PREFIX}`.",
    ]
    labels = {"telemetry": ("telemetry ledger (events-*.jsonl)", "events"),
              "runs": ("run records (.claude/queues/*/until/*.jsonl)", "records")}
    for name, source in sources.items():
        label, unit = labels[name]
        lines.append(f"- Source read: {label}. In the window: {len(source.kept):,} {unit} kept, "
                     f"{source.left_out:,} left out by the filter, from {len(source.files):,} files "
                     f"with kept {unit}. Malformed lines skipped in the whole source: {source.malformed:,}.")
    lines += [
        "",
        "`0`: the event kind exists in the source and none matched. `not measured`: nothing records it. "
        "**NEVER RECORDED**: the event, agent or field declared is absent from every record read, of every month "
        "(run records are read only under the runs root). "
        "`recorded since`: the kind, or a field the count depends on, is younger than the window, "
        "so the count covers only part of it.",
    ]
    for group in index.GROUPS:
        rows = [h for h in sheets if h["group"] == group]
        if not rows:
            continue
        lines += ["", f"## {group.capitalize()}", "",
                  "| Feature | Use | Counted as use | Benefit | Counted as benefit |", "|---|---|---|---|---|"]
        rows.sort(key=lambda h: (index.NEXT.index(h["next_version"]), h["id"]))
        lines += [row(h, sources) for h in rows]
    return "\n".join(lines) + "\n"


def load_sheets(folder):
    sheets, bad = [], []
    for path in sorted(folder.glob("*.md")):
        if path.name == "README.md":
            continue
        try:
            head, _ = index.load(path)
            found = index.measure_problems(head.get("measure"))
            found += [f"missing key `{k}`" for k in ("id", "name", "group", "next_version") if k not in head]
            found += index.id_problems(path, head) if "id" in head else []
            if head.get("group") not in index.GROUPS or head.get("next_version") not in index.NEXT:
                found.append("unknown group or next_version")
        except Exception as err:
            head, found = None, [str(err).splitlines()[0]]
        bad += [f"{path.name}: {p}" for p in found]
        sheets.append((path, head))
    if bad:
        raise Refused("\n".join(bad))
    if not sheets:
        raise Refused("no feature sheet found")
    return sheets


def pointed(path, target):
    """The sheet's bytes with its `measured_in` line set and every other byte kept.
    Refuses when the header would no longer load as before plus that line."""
    text = path.read_bytes().decode("utf-8")
    before, head, after = text.split("---", 2)
    # the pointer is placed by line, and only LF and CRLF end one here
    if re.search(r"\r(?!\n)", head):
        raise Refused(f"{path.name}: the header has lone CR line ends; save it with LF or CRLF")
    line = f"measured_in: {target}"
    if POINTER.search(head):
        new = POINTER.sub(line, head, count=1)
    else:
        # after the whole block: blank, indented and comment lines belong to it
        block = re.search(r"^measure:.*\n(?:(?:[ \t\r#].*)?\n)*", head, re.M)
        cut = block.end() if block else len(head)
        eol = "\r\n" if head.startswith("\r\n") else "\n"
        new = head[:cut] + line + eol + head[cut:]
    try:
        loaded = index.yaml.safe_load(new)
    except index.yaml.YAMLError:
        loaded = None
    if loaded != {**index.yaml.safe_load(head), "measured_in": target}:
        raise Refused(f"{path.name}: `measured_in` cannot be set without breaking the header")
    return "---".join([before, new, after]).encode("utf-8")


def check_writable(path):
    """Refuses, before anything is written, a file that could not be written."""
    if path.exists():
        spot, ok = path, path.is_file() and os.access(path, os.W_OK)
    else:
        # the folder of the table may not exist yet: then its parent has to take it
        spot = path.parent if path.parent.exists() else path.parent.parent
        ok = spot.is_dir() and os.access(spot, os.W_OK | os.X_OK)
    if not ok:
        raise Refused(f"{spot}: cannot be written")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--until", type=date.fromisoformat, default=date.today())
    ap.add_argument("--runs-root", type=Path, default=Path.home() / "coding" / "wego")
    ap.add_argument("--root", type=Path, default=index.ROOT, help="repository that holds docs/features")
    ap.add_argument("--dry-run", action="store_true", help="print the table, write nothing")
    args = ap.parse_args(argv)
    if args.days < 1:
        ap.error("--days must be 1 or more")
    if args.days > args.until.toordinal():
        ap.error("--days reaches back before year 1")
    start = args.until - timedelta(days=args.days - 1)
    folder = args.root / "docs" / "features"
    ledger = Path(os.environ.get("CEPA_TELEMETRY_DIR") or Path.home() / ".claude" / "cepa-telemetry")
    try:
        sheets = load_sheets(folder)
        heads = [h for _, h in sheets]
        wanted = {h["measure"][s].get("source") for h in heads for s in index.SIDES}
        sources = {"telemetry": read_telemetry(ledger, start, args.until)}
        if "runs" in wanted:
            sources["runs"] = read_runs(args.runs_root, start, args.until)
        table = render(heads, sources, start, args.until)
        out = folder / "usage" / f"{args.until}.md"
        newest = max([out.name] + [p.name for p in out.parent.glob("*.md") if index.TABLE_NAME.fullmatch(p.name)])
        # every sheet is checked before anything is written, in a dry run too
        new_sheets = [(path, pointed(path, f"docs/features/usage/{newest}")) for path, _ in sheets]
        if args.dry_run:
            print(table, end="")
            return 0
        for path in [out, *(path for path, _ in sheets)]:
            check_writable(path)
    except (Refused, OSError) as err:
        print(f"{err}\nNothing written.", file=sys.stderr)
        return 1
    target = out
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        for target, data in [(out, table.encode("utf-8")), *new_sheets]:
            target.write_bytes(data)
    except OSError as err:
        print(f"{target}: {err.strerror}; some files may already be written, fix this and run again.",
              file=sys.stderr)
        return 1
    print(f"{len(sheets)} sheets, table written to {out.relative_to(args.root)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
