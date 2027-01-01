#!/usr/bin/env python3
"""Builds docs/features/README.md from the feature sheets, and checks them.

Each sheet is docs/features/<id>.md with a YAML header (format in
docs/next-major-version.md, section 5.4). This script is the only writer
of the index: edit a sheet, run it again.

    bin/features-index.py            # check the sheets and write the index
    bin/features-index.py --check    # check only, exit 1 on any problem

A sheet fails the check when a required key is missing, `group`, `state`
or `next_version` is outside its list, `id` differs from the file name,
`measure` has an unknown key, source or shape, `measured_in` names a table
that does not exist, or a path in `pieces` does not exist in the repository. The pieces of a sheet
with `state: removed` are not checked: the feature was deleted and they live in
the git tag its note names.
"""

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "docs" / "features"
INDEX = DIR / "README.md"

REQUIRED = [
    "id", "name", "promise", "pain", "group", "state", "evidence",
    "evidence_source", "use_30d", "use_source", "where_seen", "pieces",
    "harness_needs", "next_version", "next_version_note", "measure",
]
GROUPS = ["verification", "unattended run", "queue", "session", "integrations", "teams"]
STATES = ["works", "partial", "frozen", "removed"]
NEXT = ["keep", "cut", "later"]
SECTIONS = ["## How it works", "## Why it exists", "## Content angle"]
SIDES = ["use", "benefit"]
SOURCES = ["telemetry", "runs"]
SIDE_KEYS = ["source", "event", "where", "distinct", "agent", "note"]
NOTE_MAX = 120
TABLE_NAME = re.compile(r"\d{4}-\d{2}-\d{2}\.md")


def load(path):
    text = path.read_text()
    parts = text.split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        raise ValueError("no YAML header between two --- lines")
    head = yaml.safe_load(parts[1])
    if not isinstance(head, dict):
        raise ValueError("header is not a mapping")
    return head, parts[2]


def as_list(value):
    return value if isinstance(value, list) else [value]


def _text(value):
    return isinstance(value, str) and value.strip() != ""


def _names(value):
    return bool(as_list(value)) and all(_text(v) for v in as_list(value))


def is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _where_value(value):
    if isinstance(value, dict):
        return list(value) == ["min"] and is_number(value["min"])
    return bool(as_list(value)) and all(isinstance(x, (str, int, float)) for x in as_list(value))


def _side_problems(name, side):
    at = f"measure.{name}"
    if not isinstance(side, dict):
        return [f"{at} is not a mapping"]
    if "not_measured" in side:
        if len(side) > 1:
            return [f"{at}: `not_measured` takes no other key"]
        return [] if _text(side["not_measured"]) else [f"{at}: `not_measured` needs a reason"]
    out = [f"{at}: unknown key `{k}`" for k in side if k not in SIDE_KEYS]
    if side.get("source") not in SOURCES:
        out.append(f"{at}: source `{side.get('source')}` is not one of {SOURCES}")
    if ("event" in side) == ("agent" in side):
        out.append(f"{at}: needs `event` or `agent`, one of the two")
    for key in ("event", "agent"):
        if key in side and not _names(side[key]):
            out.append(f"{at}: `{key}` is not a name or a list of names")
    if "agent" in side:
        if side.get("source") != "telemetry":
            out.append(f"{at}: `agent` exists only in source telemetry")
        out += [f"{at}: `agent` takes no `{k}`" for k in ("where", "distinct") if k in side]
    if "distinct" in side and not _text(side["distinct"]):
        out.append(f"{at}: `distinct` is not a field name")
    if "where" in side:
        where = side["where"]
        if not (isinstance(where, dict) and where and all(
                _text(k) and _where_value(v) for k, v in where.items())):
            out.append(f"{at}: `where` is not a mapping of field to value, list of values or {{min: number}}")
    if "note" in side:
        note = side["note"]
        if not (_text(note) and "\n" not in note and "\r" not in note and len(note) <= NOTE_MAX):
            out.append(f"{at}: `note` is not one line of at most {NOTE_MAX} characters")
    return out


def _canonical(side):
    """A side with every value as a sorted list, to compare two sides. The
    note is words for the reader, not part of what is counted."""
    def norm(value):
        if isinstance(value, dict):
            return [f"min {float(value['min'])}"]
        return sorted(map(repr, as_list(value)))
    return {k: {f: norm(v) for f, v in val.items()} if k == "where"
            else norm(val) if k in ("event", "agent") else val
            for k, val in side.items() if k != "note"}


def measure_problems(measure):
    """What is wrong with the `measure` key of a sheet. features-usage.py uses
    this same function, so what it computes is what the check accepts."""
    if not isinstance(measure, dict):
        return ["measure is not a mapping"]
    out = [f"measure: unknown key `{k}`" for k in measure if k not in SIDES]
    for name in SIDES:
        out += _side_problems(name, measure[name]) if name in measure else [f"measure: missing `{name}`"]
    if not out and "not_measured" not in measure["use"] \
            and _canonical(measure["use"]) == _canonical(measure["benefit"]):
        out.append("measure: use and benefit count the same thing")
    return out


def id_problems(path, head):
    """features-usage.py uses this too: the id names and sorts the rows."""
    return [] if head.get("id") == path.stem else [f"id `{head.get('id')}` differs from the file name"]


def problems(path, head, body):
    out = [f"missing key `{k}`" for k in REQUIRED if k not in head]
    out += id_problems(path, head)
    for key, allowed in (("group", GROUPS), ("state", STATES), ("next_version", NEXT)):
        if key in head and head[key] not in allowed:
            out.append(f"{key} `{head[key]}` is not one of {allowed}")
    if "measure" in head:
        out += measure_problems(head["measure"])
    if "measured_in" in head and not (ROOT / str(head["measured_in"])).is_file():
        out.append(f"measured_in `{head['measured_in']}` does not exist")
    checked = [] if head.get("state") == "removed" else head.get("pieces") or []
    for piece in checked:
        target = str(piece).split(" (")[0].strip()
        # not checked: a glob, a file of each project (`<project>/...`), a path in the home folder
        if "*" in target or "<" in target or target.startswith("~"):
            continue
        if not (ROOT / target).exists():
            out.append(f"piece `{target}` does not exist")
    out += [f"missing section `{s}`" for s in SECTIONS if s not in body]
    if "\u2014" in path.read_text():
        out.append("contains an em-dash")
    return out


def cell(value):
    return str(value).replace("|", "/").replace("\n", " ").strip()


def render(sheets):
    lines = [
        "# Cepa feature inventory",
        "",
        "Written by `bin/features-index.py` from the sheets in this folder. Do not edit by hand.",
        "",
    ]
    total = len(sheets)
    lines.append(f"{total} features. For the next major version: " + ", ".join(
        f"{sum(1 for h in sheets if h['next_version'] == n)} {n}" for n in NEXT) + ".")
    tables = sorted(p.name for p in (DIR / "usage").glob("*.md") if TABLE_NAME.fullmatch(p.name))
    if tables:
        lines += ["", f"Use and benefit of each feature, latest table: [{tables[-1][:-3]}](usage/{tables[-1]})."]
    for group in GROUPS:
        rows = [h for h in sheets if h["group"] == group]
        if not rows:
            continue
        lines += ["", f"## {group.capitalize()}", "",
                  "| Feature | Promise | State | Next version | Note |", "|---|---|---|---|---|"]
        for h in sorted(rows, key=lambda h: (NEXT.index(h["next_version"]), h["id"])):
            lines.append(f"| [{cell(h['name'])}]({h['id']}.md) | {cell(h['promise'])} | {h['state']} "
                         f"| {h['next_version']} | {cell(h['next_version_note'])} |")
    return "\n".join(lines) + "\n"


def main():
    check_only = "--check" in sys.argv[1:]
    sheets, bad = [], 0
    for path in sorted(DIR.glob("*.md")):
        if path.name == "README.md":
            continue
        try:
            head, body = load(path)
            found = problems(path, head, body)
        except Exception as err:  # a sheet that does not parse is a problem, not a crash
            head, found = None, [str(err).splitlines()[0]]
        for p in found:
            print(f"{path.name}: {p}")
        bad += bool(found)
        if head and not found:
            sheets.append(head)
    if bad:
        print(f"{bad} sheet(s) with problems; index not written.")
        return 1
    if not check_only:
        INDEX.write_text(render(sheets))
        print(f"{len(sheets)} sheets, index written to {INDEX.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
