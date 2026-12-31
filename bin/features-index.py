#!/usr/bin/env python3
"""Builds docs/features/README.md from the feature sheets, and checks them.

Each sheet is docs/features/<id>.md with a YAML header (format in
docs/next-major-version.md, section 5.4). This script is the only writer
of the index: edit a sheet, run it again.

    bin/features-index.py            # check the sheets and write the index
    bin/features-index.py --check    # check only, exit 1 on any problem

A sheet fails the check when a required key is missing, `group`, `state`
or `next_version` is outside its list, `id` differs from the file name,
or a path in `pieces` does not exist in the repository. The pieces of a sheet
with `state: removed` are not checked: the feature was deleted and they live in
the git tag its note names.
"""

import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DIR = ROOT / "docs" / "features"
INDEX = DIR / "README.md"

REQUIRED = [
    "id", "name", "promise", "pain", "group", "state", "evidence",
    "evidence_source", "use_30d", "use_source", "where_seen", "pieces",
    "harness_needs", "next_version", "next_version_note",
]
GROUPS = ["verification", "unattended run", "queue", "session", "integrations", "teams"]
STATES = ["works", "partial", "frozen", "removed"]
NEXT = ["keep", "cut", "later"]
SECTIONS = ["## How it works", "## Why it exists", "## Content angle"]


def load(path):
    text = path.read_text()
    parts = text.split("---", 2)
    if len(parts) < 3 or parts[0].strip():
        raise ValueError("no YAML header between two --- lines")
    head = yaml.safe_load(parts[1])
    if not isinstance(head, dict):
        raise ValueError("header is not a mapping")
    return head, parts[2]


def problems(path, head, body):
    out = [f"missing key `{k}`" for k in REQUIRED if k not in head]
    if head.get("id") != path.stem:
        out.append(f"id `{head.get('id')}` differs from the file name")
    for key, allowed in (("group", GROUPS), ("state", STATES), ("next_version", NEXT)):
        if key in head and head[key] not in allowed:
            out.append(f"{key} `{head[key]}` is not one of {allowed}")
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
