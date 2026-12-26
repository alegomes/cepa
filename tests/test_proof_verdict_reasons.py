#!/usr/bin/env python3
"""`verdict: unproven` must say why, in `unproven_reasons`
(docs/spec/unproven-reasons-reach-the-builder.md, CS-6).

build-hex/hooks/proof-verdict-guard.py reads the field with two parsers: PyYAML
and a line fallback for when PyYAML cannot load. The cases run under both. The
fallback is reached for real: a copy of the hook with no `_vendor/` beside it,
run with `python3 -S` (no site-packages).

Run with `tests/run-all.sh --quick test_proof_verdict_reasons`.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# The hook emits telemetry; see tests/_isolated_telemetry.py.
from _isolated_telemetry import isolate

TELE = Path(isolate())

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"
VALUES = ("surviving-perturbation", "vacuous-test", "uncovered-line",
          "regression-green-at-base", "zero-tests-run", "other")

TMP = Path(tempfile.mkdtemp())
BARE_HOOK = TMP / "bare" / "hooks" / HOOK.name
BARE_HOOK.parent.mkdir(parents=True)
shutil.copy(HOOK, BARE_HOOK)

PARSERS = {"yaml": [sys.executable, str(HOOK)],
           "lines": [sys.executable, "-S", str(BARE_HOOK)]}

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(parser, extra="", verdict="unproven", rel="docs/proof/X.yaml"):
    content = f"schema_version: 2\ncard: X\nverdict: {verdict}\n{extra}"
    payload = json.dumps({"tool_name": "Write",
                          "tool_input": {"file_path": str(TMP / "repo" / rel),
                                         "content": content},
                          "cwd": str(TMP)})
    return subprocess.run(PARSERS[parser], input=payload,
                          capture_output=True, text=True)


def last_event():
    lines = [line for p in sorted(TELE.glob("events-*.jsonl"))
             for line in p.read_text().splitlines()]
    return json.loads(lines[-1]) if lines else {}


BLOCKED = {
    "field absent": "",
    "empty flow list": "unproven_reasons: []\n",
    "empty flow list with spaces": "unproven_reasons: [ ]\n",
    "key with no value": "unproven_reasons:\nlevels: {}\n",
    "scalar instead of a list": "unproven_reasons: vacuous-test\n",
    "field nested under another key":
        "scope:\n  unproven_reasons: [vacuous-test]\n",
    "scalar starting with a dash": "unproven_reasons: -1\n",
    "key with no value, another key's list below":
        "unproven_reasons:\nlevels:\n- l1\n",
    "scalar with a list-like line below":
        "unproven_reasons: other\n- vacuous-test\n",
    "empty flow list with a comment": "unproven_reasons: [ # c\n]\n",
    "scalar starting with a dash below the key": "unproven_reasons:\n  -foo\n",
    "key repeated, last one empty":
        "unproven_reasons: [vacuous-test]\nunproven_reasons: []\n",
    "flow list with only a comma": "unproven_reasons: [,]\n",
    "document marker below the key": "unproven_reasons:\n---\n",
    "comment then document marker below the key":
        "unproven_reasons:\n# c\n---\n",
}
ALLOWED = {
    "flow list": "unproven_reasons: [surviving-perturbation]\n",
    "flow list over two lines": "unproven_reasons: [\n  surviving-perturbation]\n",
    "block list": "unproven_reasons:\n  - surviving-perturbation\n",
    "block list, unindented": "unproven_reasons:\n- surviving-perturbation\n",
    "block list after a comment":
        "unproven_reasons:  # closed list\n  - surviving-perturbation\n",
    "block list after comment-only lines":
        "unproven_reasons:\n  # why\n  #\n  - vacuous-test\n",
    "block list after a blank line and an unindented comment":
        "unproven_reasons:\n\n# why\n\n  - vacuous-test\n",
    "block list, CRLF": "unproven_reasons:\r\n  - vacuous-test\r\n",
    "block list after a blank line, CRLF":
        "unproven_reasons:\r\n\r\n  - vacuous-test\r\n",
    "flow list after two spaces": "unproven_reasons:  [vacuous-test]\n",
    "flow list after a tab": "unproven_reasons:\t[vacuous-test]\n",
    "flow list with a comment before the first value":
        "unproven_reasons: [ # why ]\n  # more\n  vacuous-test]\n",
    "key repeated, last one filled":
        "unproven_reasons: []\nunproven_reasons: [vacuous-test]\n",
    "block list with the item below its dash":
        "unproven_reasons:\n  -\n    vacuous-test\n",
    "block list, bare dash at end of file": "unproven_reasons:\n  -",
}

for parser in PARSERS:
    for case, extra in BLOCKED.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case} -> blocked",
              r.returncode == 2 and "unproven_reasons" in r.stderr,
              f"rc={r.returncode} {r.stderr[:300]}")
    for case, extra in ALLOWED.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case} -> allowed", r.returncode == 0,
              f"rc={r.returncode} {r.stderr[:300]}")
    for verdict in ("Unproven", "UNPROVEN"):
        r = run(parser, verdict=verdict)
        check(f"[{parser}] {verdict} without the field -> blocked",
              r.returncode == 2 and "unproven_reasons" in r.stderr,
              f"rc={r.returncode} {r.stderr[:300]}")

# a long run of spaces on the key line must not backtrack quadratically
started = time.monotonic()
r = run("lines", "unproven_reasons:" + " " * 40000 + "x\n")
elapsed = time.monotonic() - started
check("[lines] 40000 spaces on the key line -> blocked, in linear time",
      r.returncode == 2 and elapsed < 5,
      f"rc={r.returncode} {elapsed:.1f}s")

r = run("lines")
check("the `lines` runs really use the fallback parser",
      "could not load PyYAML" in r.stderr, r.stderr[:300])

r = run("yaml")
check("the refusal names the missing field",
      "without `unproven_reasons`" in r.stderr, r.stderr)
# read from the list line only: the example line also names a value
accepted = r.stderr.partition("Accepted values:")[2]
for value in VALUES:
    check(f"the refusal lists `{value}`", value in accepted, r.stderr)
check("the refusal shows what to write",
      "unproven_reasons: [" in r.stderr, r.stderr)
ev = last_event()
check("the refusal is in the ledger",
      ev.get("event") == "proof_verdict" and ev.get("card") == "X"
      and ev.get("verdict") == "unproven"
      and ev.get("blocked") == "unproven_without_reasons", str(ev))

r = run("yaml", rel=".claude/proof/X.yaml")
check("the old .claude/proof/ path is checked too", r.returncode == 2,
      f"rc={r.returncode}")

for verdict in ("proven", "needs-human"):
    r = run("yaml", verdict=verdict)
    check(f"{verdict} without the field -> allowed", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")

r = run("yaml", rel="docs/proof/ui-x.yaml")
check("unproven ui proof (its own hook and schema) -> allowed",
      r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof verdict-reasons tests passed")
