#!/usr/bin/env python3
"""`verdict: unproven` must say why, in `unproven_reasons`
(docs/spec/unproven-reasons-reach-the-builder.md, CS-6), with values from a
closed vocabulary, `other` carrying `unproven_reason_text` (CS-7).

build-hex/hooks/proof-verdict-guard.py reads the file with PyYAML, and with
`shape_problem`, a closed list of accepted shapes, when PyYAML cannot load. The
cases run under both. The fallback is reached for real: a copy of the hook with
no `_vendor/` beside it, run with `python3 -S` (no site-packages). Without PyYAML
no `unproven` passes.

CS-10: build-hex/agents/proof-reviewer.md, the file that tells the agent what to
write, names the two fields and the same values as the hook's constant, in its
YAML model and in "Verdict routing".

Run with `tests/run-all.sh --quick test_proof_verdict_reasons`.
"""

import importlib.util
import json
import os
import random
import re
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


def run(parser, extra="", verdict="unproven", rel="docs/proof/X.yaml",
        content=None):
    if content is None:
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


# refused with and without PyYAML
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
    "flow list after a tab": "unproven_reasons:\t[vacuous-test]\n",
    "a null item": "unproven_reasons: [null]\n",
    "an empty string item": 'unproven_reasons: [""]\n',
    "a blank string item": 'unproven_reasons: ["  "]\n',
    "a number item": "unproven_reasons: [1]\n",
    "a word YAML reads as a boolean": "unproven_reasons: [yes]\n",
    "a null item after a good one":
        "unproven_reasons:\n- vacuous-test\n- null\n",
    "a bare dash at end of file": "unproven_reasons:\n  -",
    # finding CS-6/fallback-accepts-broken-field (git show 039702ef)
    "`[` then a document marker": "unproven_reasons: [\n---\n",
    "`[` then the next key": "unproven_reasons: [\nlevels: {}\n",
    "`[a` never closed": "unproven_reasons: [a\n",
    "`[}`": "unproven_reasons: [}\n",
    "`- ]` below the key": "unproven_reasons:\n- ]\n",
    "key repeated with a space before the colon":
        "unproven_reasons: [vacuous-test]\nunproven_reasons : []\n",
    "key repeated, quoted":
        'unproven_reasons: [vacuous-test]\n"unproven_reasons": []\n',
    "key inside a multi-line quoted string":
        'note: "a\nunproven_reasons: [vacuous-test]\nb"\n',
    "key inside a flow mapping":
        "note: {a: 1,\nunproven_reasons: [vacuous-test]}\n",
}
# a usable list: allowed with PyYAML, refused without it like any `unproven`
ALLOWED = {
    "flow list": "unproven_reasons: [surviving-perturbation]\n",
    "flow list of two":
        "unproven_reasons: [surviving-perturbation, vacuous-test]\n",
    "flow list with spaces and a comment":
        "unproven_reasons: [ vacuous-test , zero-tests-run ]  # why\n",
    "block list": "unproven_reasons:\n  - surviving-perturbation\n",
    "block list of two": "unproven_reasons:\n- uncovered-line\n- vacuous-test\n",
    "block list, unindented": "unproven_reasons:\n- surviving-perturbation\n",
    "block list, comment on the item":
        "unproven_reasons:\n  - zero-tests-run  # why\n",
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
    "other keys after the list":
        "unproven_reasons: [vacuous-test]\nlevels:\n  l2_coverage:\n    status: pass\n",
}
# valid YAML in another spelling: same outcome
NONCANONICAL = {
    "flow list on the line below the key":
        "unproven_reasons:\n  [vacuous-test]\n",
    "flow list over two lines":
        "unproven_reasons: [\n  surviving-perturbation]\n",
    "flow list with a comment before the first value":
        "unproven_reasons: [ # why ]\n  # more\n  vacuous-test]\n",
    "key repeated, last one filled":
        "unproven_reasons: []\nunproven_reasons: [vacuous-test]\n",
    "block list with the item below its dash":
        "unproven_reasons:\n  -\n    vacuous-test\n",
    "space before the colon": "unproven_reasons : [vacuous-test]\n",
    "quoted key": '"unproven_reasons": [vacuous-test]\n',
    "quoted item": 'unproven_reasons: ["vacuous-test"]\n',
    "anchor before a block list": "unproven_reasons: &a\n- vacuous-test\n",
    "not right below the verdict":
        "levels: {}\nunproven_reasons: [vacuous-test]\n",
    "a blank line after the verdict": "\nunproven_reasons: [vacuous-test]\n",
}
# a file whose verdict is not read as YAML says it: refused in both
UNREADABLE = {
    "invalid YAML with a filled list":
        "verdict: unproven\nx: [\nunproven_reasons: [other]\n",
    "space before the verdict colon, broken": "verdict : unproven\nx: [\n",
    "quoted verdict key, broken": '"verdict": unproven\nx: [\n',
    "only `[a`": "[a\n",
    "a list instead of a mapping": "- verdict: unproven\n",
    "two documents": "verdict: unproven\n---\na: 1\n",
    "comments only": "# nothing\n",
    "empty file": "",
    "blank file": "  \n\n",
    "two verdicts then broken, last needs-human":
        "verdict: unproven\nverdict: needs-human\nx: [\n",
    "two verdicts then broken, last proven":
        "verdict: unproven\nverdict: proven\nx: [\n",
    "quoted verdict key, then needs-human, broken":
        '"verdict": unproven\nverdict: needs-human\nx: [\n',
    "open quote between two verdicts":
        'verdict: unproven\nnote: "\nverdict: needs-human\n',
    "canonical reasons then broken":
        "verdict: unproven\nunproven_reasons: [other]\nx: [\n",
    "proven continued on the next line": "verdict: proven\n  unproven\n",
    "needs-human continued after a blank line":
        "verdict: needs-human\n\n  unproven\n",
    "proven continued after a comment": "verdict: proven\n# c\n  unproven\n",
    "verdict hidden after NEL":
        "card: X\nverdict: needs-human\nnote: a\x85verdict: unproven\n",
    "verdict hidden after a paragraph separator":
        "card: X\nverdict: needs-human\nnote: a\u2029verdict: unproven\n",
    "verdict hidden after a lone CR":
        "card: X\nverdict: needs-human\nnote: a\rverdict: unproven\n",
}
# a readable verdict that holds `unproven` without being exactly it
ODD_VERDICTS = ("[unproven]", "{unproven: x}", "{x: Unproven}", "unproven.",
                "[[a, UNPROVEN]]", "!!set {unproven}", "!!binary dW5wcm92ZW4=",
                "!!pairs [a: unproven]")


def refused(r):
    return r.returncode == 2 and "unproven_reasons" in r.stderr


for parser in PARSERS:
    for case, extra in BLOCKED.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case} -> blocked", refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
    for case, extra in {**ALLOWED, **NONCANONICAL}.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case}",
              r.returncode == 0 if parser == "yaml" else refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
    for case, content in UNREADABLE.items():
        r = run(parser, content=content)
        check(f"[{parser}] {case} -> blocked", refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
    for verdict in ("Unproven", "UNPROVEN", '"unproven"  # why'):
        r = run(parser, verdict=verdict)
        check(f"[{parser}] {verdict} without the field -> blocked", refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
    for verdict in ODD_VERDICTS:
        r = run(parser, verdict=verdict)
        check(f"[{parser}] verdict {verdict} without the field -> blocked",
              refused(r), f"rc={r.returncode} {r.stderr[:300]}")
        ev = last_event()
        if parser == "yaml":
            check(f"[{parser}] verdict {verdict} -> plain `unproven` in the ledger",
                  ev.get("verdict") == "unproven"
                  and ev.get("blocked") == "unproven_without_reasons", str(ev))
        r = run(parser, "unproven_reasons: [vacuous-test]\n", verdict=verdict)
        check(f"[{parser}] verdict {verdict} with the field",
              r.returncode == 0 if parser == "yaml" else refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
    for verdict in ("proven", "needs-human", "'Needs-Human'"):
        r = run(parser, verdict=verdict)
        check(f"[{parser}] {verdict} without the field -> allowed",
              r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")
    for verdict in ("proven", "needs-human"):
        r = run(parser, content=f"\ufeff# c\n---\ncard: X\nverdict: {verdict}\n")
        check(f"[{parser}] {verdict}, byte order mark and `---` first -> allowed",
              r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")
        for case, below in (("blank, comment, next key", "\n# c\nlevels: {}\n"),
                            ("indented comment to the end", "  # c\n\n"),
                            ("CRLF before the next key", "\r\nlevels: {}\r\n")):
            r = run(parser, below, verdict=verdict)
            check(f"[{parser}] {verdict}, {case} -> allowed", r.returncode == 0,
                  f"rc={r.returncode} {r.stderr[:300]}")
    seen = last_event()
    r = run(parser, content="", rel="docs/proof/ui-empty.yaml")
    check(f"[{parser}] empty ui proof -> left alone, no event",
          r.returncode == 0 and last_event() == seen,
          f"rc={r.returncode} {r.stderr[:300]} {last_event()}")

# CS-7: a value outside the vocabulary; (file lines, the values it must name)
OUTSIDE = {
    "unknown value": ("unproven_reasons: [flaky]\n", ["flaky"]),
    "unknown among good ones":
        ("unproven_reasons: [vacuous-test, flaky, zero-tests-run]\n", ["flaky"]),
    "several unknown":
        ("unproven_reasons: [flaky, vacuous-test, slow]\n", ["flaky", "slow"]),
    "capitalised": ("unproven_reasons: [Vacuous-test]\n", ["Vacuous-test"]),
    "`OTHER` in capitals": ("unproven_reasons: [OTHER]\n", ["OTHER"]),
    "padding inside quotes":
        ('unproven_reasons: [" vacuous-test "]\n', [" vacuous-test "]),
    "block style": ("unproven_reasons:\n- flaky\n", ["flaky"]),
    # exact match: a piece of a value, or a value with more text, is outside
    "a piece of a value": ("unproven_reasons: [test]\n", ["test"]),
    "the start of a value": ("unproven_reasons: [uncovered]\n", ["uncovered"]),
    "a value with a suffix":
        ("unproven_reasons: [vacuous-test-x]\n", ["vacuous-test-x"]),
    "two values in one string":
        ('unproven_reasons: ["vacuous-test, other"]\n', ["vacuous-test, other"]),
    "underscore for the dash":
        ("unproven_reasons: [vacuous_test]\n", ["vacuous_test"]),
    "a full stop after the value":
        ('unproven_reasons: ["vacuous-test."]\n', ["vacuous-test."]),
    # no other field of the file excuses a wrong value
    "wrong value with a text":
        ("unproven_reasons: [flaky]\nunproven_reason_text: why\n", ["flaky"]),
    "wrong value next to `other` with its text":
        ("unproven_reasons: [flaky, other]\nunproven_reason_text: why\n",
         ["flaky"]),
    "wrong value in a whole proof":
        ("unproven_reasons: [flaky]\nlevels: {l2_coverage: {status: pass}}\n"
         "routing_reason: why\n", ["flaky"]),
}
# CS-7: `other` without a usable `unproven_reason_text`
LIST = "unproven_reasons: [other]\n"
NO_TEXT = {
    "text absent": LIST,
    "text null": LIST + "unproven_reason_text:\n",
    "text empty": LIST + 'unproven_reason_text: ""\n',
    "text blank": LIST + 'unproven_reason_text: "  \\t\\n "\n',
    "text a number": LIST + "unproven_reason_text: 1\n",
    "text a boolean": LIST + "unproven_reason_text: yes\n",
    "text a list": LIST + "unproven_reason_text: [why]\n",
    "text a mapping": LIST + "unproven_reason_text: {why: x}\n",
    "text nested under another key":
        LIST + "scope:\n  unproven_reason_text: why\n",
    "`other` next to another reason": "unproven_reasons: [vacuous-test, other]\n",
    "`other` before another reason": "unproven_reasons: [other, vacuous-test]\n",
    "`other` between two reasons":
        "unproven_reasons: [vacuous-test, other, uncovered-line]\n",
    "the text under another name": LIST + "routing_reason: the run died\n",
    "`other` last of the six": f"unproven_reasons: [{', '.join(VALUES)}]\n",
    "`other` first of the six":
        f"unproven_reasons: [{', '.join(VALUES[::-1])}]\n",
    "`other` twice": "unproven_reasons: [other, other]\n",
    "`other` in a whole proof":
        LIST + "levels: {l2_coverage: {status: pass}}\nrouting_reason: why\n"
        "proof_level: full\n",
    "block style": "unproven_reasons:\n- other\n",
}
# accepted with PyYAML, refused without it like any `unproven`
PASSES = {f"`{v}` alone": f"unproven_reasons: [{v}]\n"
          for v in VALUES if v != "other"}
PASSES.update({
    "`other` with its text": LIST + "unproven_reason_text: the run died\n",
    "`other` in a block list, text above":
        "unproven_reason_text: why\nunproven_reasons:\n- other\n",
    "all six": f"unproven_reasons: [{', '.join(VALUES)}]\n"
               "unproven_reason_text: why\n",
    "blank text without `other` is not judged":
        "unproven_reasons: [vacuous-test]\nunproven_reason_text: ''\n",
    "a repeated value is not judged":
        "unproven_reasons: [vacuous-test, vacuous-test]\n",
})


def names(r, values):
    """The refusal names each value, and no accepted one, ahead of the list of
    accepted ones."""
    head, _, accepted = r.stderr.partition("Accepted values:")
    return all(f"`{v}`" in head for v in values) \
        and not any(f"`{v}`" in head for v in VALUES if v not in values) \
        and all(v in accepted for v in VALUES)


def tagged(tag):
    ev = last_event()
    return ev.get("event") == "proof_verdict" and ev.get("card") == "X" \
        and ev.get("verdict") == "unproven" and ev.get("blocked") == tag


ASKS = "without `unproven_reason_text`"
for parser in PARSERS:
    for case, (extra, values) in OUTSIDE.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case} -> blocked", refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
        if parser == "yaml":
            check(f"[{parser}] {case}: names the value and the accepted ones",
                  "outside the vocabulary" in r.stderr and names(r, values),
                  r.stderr)
            check(f"[{parser}] {case}: ledger",
                  tagged("unknown_unproven_reason"), str(last_event()))
    for case, extra in NO_TEXT.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case} -> blocked", refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")
        if parser == "yaml":
            check(f"[{parser}] {case}: asks for the text",
                  ASKS in r.stderr
                  and "Add a top-level `unproven_reason_text:`" in r.stderr,
                  r.stderr)
            check(f"[{parser}] {case}: ledger",
                  tagged("other_without_reason_text"), str(last_event()))
    for case, extra in PASSES.items():
        r = run(parser, extra)
        check(f"[{parser}] unproven, {case}",
              r.returncode == 0 if parser == "yaml" else refused(r),
              f"rc={r.returncode} {r.stderr[:300]}")

# CS-7: every item of the list is judged, wherever it sits and however long the
# list is. A wrong value, then `other`, at each place of lists of 1 to 10
# reasons; and lists of 1 to 10 wrong values, all of them named.
GOOD = [v for v in VALUES if v != "other"]
MISSED = {"wrong value refused": [], "only the wrong value named": [],
          "`other` without text refused": [], "`other` with text passes": [],
          "every wrong value named": []}
for n in range(1, 11):
    for i in range(n):
        items = [GOOD[k % len(GOOD)] for k in range(n)]
        items[i] = "flaky"
        r = run("yaml", f"unproven_reasons: [{', '.join(items)}]\n")
        if not (refused(r) and tagged("unknown_unproven_reason")):
            MISSED["wrong value refused"].append((n, i))
        if not names(r, ["flaky"]):
            MISSED["only the wrong value named"].append((n, i))
        items[i] = "other"
        extra = f"unproven_reasons: [{', '.join(items)}]\n"
        r = run("yaml", extra)
        if not (refused(r) and tagged("other_without_reason_text")):
            MISSED["`other` without text refused"].append((n, i))
        if run("yaml", extra + "unproven_reason_text: why\n").returncode != 0:
            MISSED["`other` with text passes"].append((n, i))
    wrong = [f"wrong-{k}" for k in range(n)]
    mixed = [v for pair in zip(wrong, GOOD * 2) for v in pair]
    r = run("yaml", f"unproven_reasons: [{', '.join(mixed)}]\n")
    if not (refused(r) and names(r, wrong)):
        MISSED["every wrong value named"].append(n)
for case, where in MISSED.items():
    check(f"[yaml] lists of 1 to 10 reasons, each place: {case}", not where,
          f"(length, place) missed: {where}")

# an odd verdict is still logged as `unproven` by the two new refusals
for extra, tag in (("unproven_reasons: [flaky]\n", "unknown_unproven_reason"),
                   (LIST, "other_without_reason_text")):
    r = run("yaml", extra, verdict="[unproven]")
    check(f"odd verdict, {tag} -> `unproven` in the ledger",
          r.returncode == 2 and tagged(tag), str(last_event()))
r = run("yaml", "unproven_reasons: [flaky, other]\n")
check("unknown value and no text -> the value is reported first",
      r.returncode == 2 and tagged("unknown_unproven_reason")
      and ASKS not in r.stderr, r.stderr)
# what comes from the file is cut and escaped
r = run("yaml", f'unproven_reasons: ["a\\e[31m", "{"z" * 200}"]\n')
check("unknown value with a control character -> escaped",
      r.returncode == 2 and "`a\\x1b[31m`" in r.stderr
      and "\x1b" not in r.stderr, repr(r.stderr[:300]))
check("long unknown value -> cut",
      "`" + "z" * 80 + "...`" in r.stderr and "z" * 81 not in r.stderr,
      r.stderr)
for extra in ("unproven_reasons: [flaky]\n", LIST):
    r = run("yaml", extra, rel="docs/proof/ui-X.yaml")
    check(f"ui proof with {extra.strip()} -> not judged", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")

# the standard form, in spellings the fallback must keep accepting
STANDARD = {
    "a nested block": "levels:\n  l2_coverage:\n    status: pass\n",
    "a hyphen in a key": "a-b: 1\n",
    "a bare dash item": "a:\n-\n  x\n",
    "a nested `verdict:`": "scope:\n  verdict: x\n",
    "keys that only resemble `verdict`": "previous_verdict: x\nVerdict: y\nverdicts: z\n",
}
for parser in PARSERS:
    for case, below in STANDARD.items():
        r = run(parser, below, verdict="needs-human")
        check(f"[{parser}] needs-human, {case} -> allowed", r.returncode == 0,
              f"rc={r.returncode} {r.stderr[:300]}")
    for case, verdict in (("two spaces before the value", " needs-human"),
                          ("comment on the verdict", "needs-human  # why"),
                          ("trailing spaces", "needs-human   ")):
        r = run(parser, verdict=verdict)
        check(f"[{parser}] {case} -> allowed", r.returncode == 0,
              f"rc={r.returncode} {r.stderr[:300]}")

# PyYAML keeps the last of two `verdict` keys, `cepa prove` reads the first
REPEATED = {
    "unproven then proven": "verdict: unproven\nverdict: proven\n",
    "unproven then needs-human": "verdict: unproven\nverdict: needs-human\n",
    "second key quoted": 'verdict: unproven\n"verdict": needs-human\n',
    "second key escaped": 'verdict: unproven\n"\\x76erdict": needs-human\n',
    "proven then unproven with reasons":
        "verdict: proven\nverdict: unproven\nunproven_reasons: [other]\n",
}
# one `verdict` key, but `cepa prove` would also read a line of a value
TEXT = 'note: "a\nverdict: unproven\nb"\n'
REAL = "verdict: needs-human\n"
INSIDE = {
    "quoted text above": TEXT + REAL,
    "no `verdict` key at all": TEXT,
    "quoted text below": REAL + TEXT,
    "flow mapping": "note: {a: 1,\nverdict: unproven}\n" + REAL,
    "quoted real key": TEXT + '"verdict": needs-human\n',
    "lone CR": 'note: "a\rverdict: unproven"\n' + REAL,
    "CRLF": (TEXT + REAL).replace("\n", "\r\n"),
    "byte order mark": "\ufeff" + TEXT + REAL,
    "no space after the colon": "verdict:unproven: 1\n" + REAL,
    "value right after the colon": 'note: "a\nverdict:unproven"\n' + REAL,
}
for case, content in {**REPEATED, **INSIDE}.items():
    r = run("yaml", content=content)
    check(f"second `verdict:`, {case} -> blocked",
          refused(r) and "has more than one `verdict:`" in r.stderr
          and "Keep one" in r.stderr
          and "unproven_reasons: [surviving-perturbation]" in r.stderr
          and all(v in r.stderr.partition("Accepted values:")[2]
                  for v in VALUES),
          f"rc={r.returncode} {r.stderr[:300]}")
    ev = last_event()
    check(f"second `verdict:`, {case} -> ledger tag",
          ev.get("blocked") == "unreadable_proof", str(ev))
r = run("yaml", content=REPEATED["unproven then proven"],
        rel="docs/proof/ui-x.yaml")
check("repeated verdict key in a ui proof -> left alone", r.returncode == 0,
      f"rc={r.returncode} {r.stderr[:300]}")
r = run("yaml", content=INSIDE["quoted text above"], rel="docs/proof/ui-x.yaml")
check("`verdict:` inside a value in a ui proof -> left alone",
      r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")
PROSE = "  text\n  verdict: unproven\n"
for case, content in {
        "literal block scalar": REAL + "note: |\n" + PROSE,
        "folded block scalar": "note: >\n" + PROSE + REAL,
        "byte order mark, verdict first": "\ufeff" + REAL,
        "byte order mark, verdict second": "\ufeffcard: X\n" + REAL,
        "CRLF": "card: X\r\nschema_version: 2\r\n" + REAL}.items():
    r = run("yaml", content=content)
    check(f"one verdict, {case} -> allowed", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")

# PyYAML reads an empty verdict, `cepa prove` reads past the line break
EMPTY_THEN_UNPROVEN = {
    "key on the next line": "verdict:\nunproven: true\n",
    "blank lines between": "verdict:\n\n\nunproven: true\n",
    "CRLF and blank lines": "card: X\r\nverdict:\r\n\r\nunproven: true\r\n",
    "lone CR": "card: X\rverdict:\runproven: true\r",
    "quoted key": 'verdict:\n"unproven": true\n',
    "single-quoted key": "verdict:\n'unproven': true\n",
    "other case": "verdict:\nUnProven: true\n",
    "longer key that starts with the word": "verdict:\nunproven.x: 1\n",
    "unicode line separator": "verdict:\u2028unproven: true\n",
    "key that runs on into a digit": "verdict:\nunproven1: 1\n",
}
for case, content in EMPTY_THEN_UNPROVEN.items():
    r = run("yaml", content=content)
    check(f"empty verdict, {case} -> blocked",
          refused(r) and "without `unproven_reasons`" in r.stderr,
          f"rc={r.returncode} {r.stderr[:300]}")
    ev = last_event()
    check(f"empty verdict, {case} -> ledger",
          ev.get("verdict") == "unproven"
          and ev.get("blocked") == "unproven_without_reasons", str(ev))
    r = run("yaml", content=content + "unproven_reasons: [vacuous-test]\n")
    check(f"empty verdict, {case}, with reasons -> allowed", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")
# neighbours the readers do not read as `unproven`
for case, content in {
        "another word": "verdict:\nunprovable: true\n",
        "a comment on the verdict line": "verdict:  # c\nunproven: true\n",
        "another key that ends in `verdict`":
            REAL + "previous_verdict:\nunproven: true\n",
        "nested": REAL + "a:\n  verdict:\n  unproven: true\n"}.items():
    r = run("yaml", content=content)
    check(f"not read as unproven, {case} -> allowed", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")

# only the file name makes a proof a `ui-` one, not a folder above it
r = run("yaml", rel="ui-app/docs/proof/X.yaml")
check("unproven in a folder named `ui-app` -> blocked", refused(r),
      f"rc={r.returncode} {r.stderr[:300]}")

# one case per rule of the canonical shape: (file, what the refusal says)
V = "verdict: needs-human\n"
NOT_A_LINE = "is not a plain `key:`, a `- ` item"
CONTINUED = "the line below `verdict:`"
BAD_VALUE = "value is not proven or needs-human"
SHAPE = {
    "line separator": (V + "a: b\u2028c\n", "control character"),
    "form feed": (V + "a: b\x0cc\n", "control character"),
    "byte order mark inside": (V + "a: b\ufeffc\n", "control character"),
    "quoted key": (V + '"a": 1\n', NOT_A_LINE),
    "complex key": (V + "? a\n", NOT_A_LINE),
    "merge key": (V + "<<: *a\n", NOT_A_LINE),
    "flow mapping at column 0": (V + "{a: 1}\n", NOT_A_LINE),
    "no space after the colon": (V + "a:1\n", NOT_A_LINE),
    "document marker after content": (V + "---\n", NOT_A_LINE),
    "end of document marker": (V + "...\n", NOT_A_LINE),
    "item before any key": ("- a\n" + V, "first content line"),
    "indented first line": ("  a: 1\n" + V, "first content line"),
    "comments only": ("# c\n", "first content line"),
    "no verdict": ("card: X\n", "0 `verdict:` lines"),
    "two verdicts": (V + V, "2 `verdict:` lines"),
    "unknown verdict": ("verdict: maybe\n", BAD_VALUE),
    "alias verdict": ("verdict: *v\n", BAD_VALUE),
    "block scalar verdict": ("verdict: >\n  proven\n", BAD_VALUE),
    "unmatched quote": ('verdict: "proven\n', BAD_VALUE),
    "comment without a space": ("verdict: proven#x\n", BAD_VALUE),
    "non-ASCII look-alike": ("verdict: need\u017f-human\n", BAD_VALUE),
    "tab after the verdict colon": ("verdict:\tproven\n", NOT_A_LINE),
    "tab-indented line": (V + "\tx\n", NOT_A_LINE),
    "tab before the verdict value": ("verdict: \tproven\n", BAD_VALUE),
    "trailing tab": ("verdict: proven\t\n", BAD_VALUE),
    "unproven verdict": ("verdict: unproven\nunproven_reasons: [a]\n", BAD_VALUE),
    "indented line below the verdict": (V + "  more\n", CONTINUED),
    "indented line after a blank one": (V + "\n  more\n", CONTINUED),
    "indented line after a comment": (V + "# c\n  more\n", CONTINUED),
    "item below the verdict": (V + "- a\n", CONTINUED),
    "control character \\x01": (V + "a: b\x01c\n", "control character"),
    "vertical tab": (V + "a: b\x0bc\n", "control character"),
    "control character \\x1c": (V + "a: b\x1cc\n", "control character"),
    "open quote at column 0": (V + '"a: 1\n', NOT_A_LINE),
    "dash without a space": (V + "a:\n-x\n", NOT_A_LINE),
    "tab before the comment": ("verdict: proven\t# c\n", BAD_VALUE),
    "tab in front of a comment": (V + "  \t# c\n", CONTINUED),
}
spec = importlib.util.spec_from_file_location("proof_verdict_guard", HOOK)
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
# unreadable YAML that says `proven` or `needs-human` keeps passing
for verdict in ("proven", "needs-human"):
    r = run("yaml", verdict=verdict, extra="x: [\n")
    check(f"unreadable YAML, {verdict} -> allowed", r.returncode == 0,
          f"rc={r.returncode} {r.stderr[:300]}")
r = run("yaml", verdict="needs-human",
        extra="note: the run left it UnProven\nx: [\n")
check("unreadable YAML, needs-human that mentions unproven in prose -> blocked",
      refused(r), f"rc={r.returncode} {r.stderr[:300]}")
ev = last_event()
check("unreadable YAML, needs-human -> the ledger keeps the declared verdict",
      ev.get("verdict") == "needs-human", str(ev))
# a container that holds itself must not hang the walk
r = run("yaml", verdict="&a [*a]")
check("self-referring verdict list -> allowed", r.returncode == 0,
      f"rc={r.returncode} {r.stderr[:300]}")
for case, (content, says) in SHAPE.items():
    got = guard.shape_problem(content)
    check(f"shape: {case}", got is not None and says in got, repr(got))
got = guard.shape_problem("verdict: proven\r\nbad\r\n")
check("shape: a CRLF file is refused at its own line number",
      str(got).startswith("line 2 "), repr(got))


# Differential: whatever PyYAML reads as a verdict that says `unproven`, the
# shape check must refuse, with reasons or without. `yaml` is the hook's vendored copy, put first on
# sys.path by loading the hook.
import yaml  # noqa: E402

PIECES = (
    "card: X", "a:", "verdict: unproven", "verdict: proven", "verdict: needs-human",
    "verdict : unproven", '"verdict": unproven', "verdict: *v", "<<: *m",
    "m: &m {verdict: unproven}", "unproven_reasons: [a]", "unproven_reasons: []",
    "unproven_reasons:", "unproven_reasons : []", "- a", "  - a", "- null", "  -",
    "  x", "  [a]", "[a]", "x: [", "]", "x: {", "}", 'x: "', '"', "x: '", "'",
    "x: |", "# c", "", "---", "unproven_reasons:\t[a]", "verdict:\tunproven", "- a\t",
    "\t", "\tx: 1", "  unproven", "\n  unproven", "  # c",
)


def differential(rounds=60000):
    rng = random.Random(6)
    holes, judged, accepted = [], 0, 0
    for _ in range(rounds):
        lines = [rng.choice(PIECES) for _ in range(rng.randint(1, 6))]
        if rng.random() < 0.7:
            lines.insert(0, "card: X")
        content = "\n".join(lines) + "\n"
        passes = guard.shape_problem(content) is None
        accepted += passes
        try:
            data = yaml.safe_load(content)
        except Exception:  # noqa: BLE001
            continue
        if isinstance(data, dict) and guard.says_unproven(data.get("verdict")):
            judged += 1
            if passes:
                holes.append(content)
    check("differential: the shape check refuses every `unproven`",
          not holes, repr(holes[:3]))
    check("differential: the generator reaches both sides",
          judged > 100 and accepted > 100, f"judged={judged} accepted={accepted}")


differential()


# Differential for the PyYAML path: whenever PyYAML or one of the two text
# readers says `unproven`, the hook refuses unless PyYAML reads usable reasons.
READERS = {
    "cepa-prove": (r"""^verdict:\s*['\"]?([a-z_-]+)['\"]?""", "re.M"),
    "cepa-queue": (r"""^verdict:\s*[\"']?([A-Za-z_-]+)""", "re.MULTILINE"),
}
for name, (pattern, flag) in READERS.items():
    source = (REPO / "common" / "bin" / name).read_text(encoding="utf-8")
    check(f"differential: {name} still reads the verdict with the copied regex",
          f'VERDICT_RE = re.compile(r"{pattern}", {flag})' in source, pattern)

FRAGMENTS = (
    "card: X", "verdict:", "verdict: unproven", "verdict : unproven",
    '"verdict": unproven', "verdict:unproven", "verdict:unproven: 1",
    "Verdict: unproven", "verdict: needs-human", "verdict: proven",
    "verdict: [unproven]", "verdict: ''", 'verdict: "', "verdict: # c",
    "verdict: &v", "verdict: !!str", "verdict: >", "verdict: |",
    "unproven", "  unproven", "unproven: true", "'unproven': 1",
    '"UnProven": x', "unprovable: 1", "unproven}", 'unproven"', 'note: "a',
    'verdict: unproven"', 'b"', "note: {a: 1,", "note: [a,",
    "verdict: unproven}", "verdict:}", "]", "}", "a:", "  b: 1", "note: |",
    "<<: *m", "m: &m {verdict: unproven}", "k: &k verdict", "*k : unproven",
    "# c", "", "  ", "---", "...", "\tx",
)
USABLE = (
    "unproven_reasons: [other]\nunproven_reason_text: why",
    "unproven_reasons:\n- vacuous-test",
)
REASONS = USABLE + (
    "unproven_reasons: [other]",
    "unproven_reasons: [other]\nunproven_reason_text: '  '",
    "unproven_reasons: [flaky]", "unproven_reasons: [vacuous-test, Other]",
    "unproven_reasons: []", "unproven_reasons: [1]", "unproven_reasons: [null]",
    'unproven_reasons: ["  "]', "unproven_reasons: other",
    "unproven_reasons:",
)


def usable(data):
    if not isinstance(data, dict):
        return False
    reasons = data.get("unproven_reasons")
    if not (isinstance(reasons, list) and reasons
            and all(isinstance(r, str) and r in VALUES for r in reasons)):
        return False
    text = data.get("unproven_reason_text")
    return "other" not in reasons or (isinstance(text, str) and bool(text.strip()))


def hook_refuses(content):
    """The hook's own steps from the content to `reasons_refusal`."""
    error = None
    try:
        verdict = guard.parse_with_yaml(content)[0]
    except Exception as exc:  # noqa: BLE001
        error = exc
        verdict = guard.parse_with_lines(content)[0]
    declared = verdict.strip().lower() if isinstance(verdict, str) else "?"
    return guard.reasons_refusal(content, declared, error) is not None


def yaml_differential(rounds=20000):
    rng = random.Random(6)
    holes, seen = [], {"yaml": 0, "text only": 0, "with reasons": 0, "free": 0}
    for _ in range(rounds):
        lines = [rng.choice(FRAGMENTS) for _ in range(rng.randint(1, 5))]
        if rng.random() < 0.5:
            # half of them a usable list, so that both outcomes are reached
            lines.insert(rng.randint(0, len(lines)),
                         rng.choice(USABLE if rng.random() < 0.5
                                    else REASONS))
        end = rng.choice(("\n", "\n", "\r\n", "\r", None))
        content = "".join(line + (end or rng.choice(("\n", "\r\n", "\r")))
                          for line in lines)
        if rng.random() < 0.1:
            content = "\ufeff" + content
        try:
            data = yaml.safe_load(content)
        except Exception:  # noqa: BLE001
            data = None
        by_yaml = isinstance(data, dict) \
            and guard.says_unproven(data.get("verdict"))
        # `read_text` turns CRLF and a lone CR into LF before the readers look
        text = content.replace("\r\n", "\n").replace("\r", "\n")
        matches = (re.search(pattern, text, re.M)
                   for pattern, _ in READERS.values())
        by_text = any(m and m.group(1).lower() == "unproven" for m in matches)
        if not (by_yaml or by_text):
            seen["free"] += not hook_refuses(content)
            continue
        seen["yaml" if by_yaml else "text only"] += 1
        if usable(data):
            seen["with reasons"] += not hook_refuses(content)
        elif not hook_refuses(content):
            holes.append(content)
    check("differential: with PyYAML, every `unproven` without reasons is "
          "refused", not holes, f"{len(holes)} {sorted(holes, key=len)[:5]!r}")
    check("differential: the PyYAML generator reaches every side",
          min(seen.values()) > 50, str(seen))
    return seen


started = time.monotonic()
seen = yaml_differential()
print(f"      {seen} in {time.monotonic() - started:.1f}s")

# a long run of spaces on the verdict line must not backtrack quadratically
started = time.monotonic()
r = run("lines", content="verdict: needs-human" + " " * 40000 + "x\n")
elapsed = time.monotonic() - started
check("[lines] 40000 spaces on the verdict line -> blocked, in linear time",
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

r = run("yaml", content="verdict: unproven\nx: [\n")
check("unreadable YAML: says so, with the cause on one line",
      "could not be read as YAML (ParserError: while parsing" in r.stderr
      and "Fix the YAML" in r.stderr, r.stderr)
cause = r.stderr.partition("could not be read as YAML (")[2].splitlines()[0]
check("unreadable YAML: the cause is cut", cause.endswith("...)."), cause)
check("unreadable YAML: the cause has no line breaks, escaped or not",
      "\\n" not in cause, cause)
ev = last_event()
check("unreadable YAML: its own tag in the ledger",
      ev.get("event") == "proof_verdict" and ev.get("verdict") == "unproven"
      and ev.get("blocked") == "unreadable_proof", str(ev))
unreadable_yaml = r.stderr

r = run("lines", "unproven_reasons: [other]\n")
said = " ".join(r.stderr.split())
check("no PyYAML, unproven: says why it cannot be checked",
      "declares verdict: unproven but PyYAML could not load, so the file "
      "cannot be checked" in said, r.stderr)
check("no PyYAML, unproven: says to restore the library, not to change the "
      "verdict", "Restore the plugin's `_vendor/yaml` copy (reinstall the "
      "plugin) and write the file again; do not change the verdict" in said,
      r.stderr)
ev = last_event()
check("no PyYAML: same tag in the ledger",
      ev.get("blocked") == "unreadable_proof", str(ev))
unreadable_lines = r.stderr
r = run("lines", verdict="Unproven")
check("no PyYAML, `Unproven`: told it cannot be checked",
      "declares verdict: unproven but PyYAML" in r.stderr, r.stderr)
r = run("lines", content="verdict: maybe\n")
said = " ".join(r.stderr.split())
check("no PyYAML, no unproven: names the problem and the standard form",
      "PyYAML could not load and the `verdict:` value" in said
      and "Standard form:" in said and "(proven or needs-human)" in said and "restore the plugin's `_vendor/yaml`" in said
      and "declares verdict: unproven" not in said, r.stderr)
for name, text in (("unreadable YAML", unreadable_yaml),
                   ("no PyYAML, unproven", unreadable_lines),
                   ("no PyYAML, other", r.stderr)):
    check(f"{name}: shows the example and the accepted values",
          "unproven_reasons: [surviving-perturbation]" in text
          and all(v in text.partition("Accepted values:")[2] for v in VALUES),
          text)

r = run("yaml", rel="docs/proof/ui-x.yaml")
check("unproven ui proof (its own hook and schema) -> allowed",
      r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")

# CS-8: a `proven` file must not carry `unproven_reasons`, whatever its value
ON_PROVEN = {
    "valid flow list": "unproven_reasons: [vacuous-test]\n",
    "block list": "unproven_reasons:\n  - vacuous-test\n",
    "empty list": "unproven_reasons: []\n",
    "no value": "unproven_reasons:\nlevels: {}\n",
    "no value at end of file": "unproven_reasons:\n",
    "null": "unproven_reasons: null\n",
    "scalar": "unproven_reasons: vacuous-test\n",
}


def on_proven(r):
    """Refused for the field on a `proven` file, naming both ways out."""
    said = " ".join(r.stderr.split())
    return r.returncode == 2 \
        and "declares verdict: proven and carries `unproven_reasons`" in said \
        and "A `proven` file must not carry it" in said \
        and "remove the field" in said \
        and "if the proof was in fact refused, write `verdict: unproven`" in said


def ledger_on_proven():
    ev = last_event()
    return ev.get("event") == "proof_verdict" and ev.get("card") == "X" \
        and ev.get("verdict") == "proven" \
        and ev.get("blocked") == "reasons_on_proven"


for parser in PARSERS:
    for case, extra in ON_PROVEN.items():
        r = run(parser, extra, verdict="proven")
        check(f"[{parser}] proven with the field, {case} -> blocked",
              on_proven(r), f"rc={r.returncode} {r.stderr[:300]}")
        check(f"[{parser}] proven with the field, {case} -> ledger",
              ledger_on_proven(), str(last_event()))
    for verdict in ("'Proven'", "PROVEN", '"proven"  # why'):
        r = run(parser, "unproven_reasons: [vacuous-test]\n", verdict=verdict)
        check(f"[{parser}] {verdict} with the field -> blocked",
              on_proven(r) and ledger_on_proven(),
              f"rc={r.returncode} {r.stderr[:300]} {last_event()}")
    for case, content in {
            "field above the verdict, byte order mark":
                "\ufeffunproven_reasons: []\nverdict: proven\n",
            "CRLF": "verdict: proven\r\nunproven_reasons:\r\n- other\r\n",
            "lone CR": "verdict: proven\runproven_reasons:\r- other\r"}.items():
        r = run(parser, content=content)
        check(f"[{parser}] proven with the field, {case} -> blocked",
              on_proven(r), f"rc={r.returncode} {r.stderr[:300]}")
    # a nested key is not the field
    r = run(parser, "scope:\n  unproven_reasons: [vacuous-test]\n",
            verdict="proven")
    check(f"[{parser}] proven, `unproven_reasons` nested -> allowed",
          r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")
    # not part of CS-8: `needs-human` with the field keeps passing
    r = run(parser, "unproven_reasons: [vacuous-test]\n", verdict="needs-human")
    check(f"[{parser}] needs-human with the field -> allowed",
          r.returncode == 0, f"rc={r.returncode} {r.stderr[:300]}")

r = run("yaml", "unproven_reasons: [vacuous-test]\n", verdict="proven",
        rel="docs/proof/ui-x.yaml")
check("proven ui proof with the field -> left alone", r.returncode == 0,
      f"rc={r.returncode} {r.stderr[:300]}")
# without PyYAML: says what cannot be done there
r = run("lines", "unproven_reasons: [other]\n", verdict="proven")
said = " ".join(r.stderr.split())
check("no PyYAML, proven with the field: says an `unproven` needs the library",
      "An `unproven` is only accepted once you restore the plugin's "
      "`_vendor/yaml` copy" in said, r.stderr)
r = run("yaml", "unproven_reasons: [other]\n", verdict="proven")
check("with PyYAML, proven with the field: no talk of restoring it",
      "_vendor" not in r.stderr, r.stderr)
# a key that only starts like the field is not it
r = run("lines", "unproven_reasons_x: 1\n", verdict="proven")
check("no PyYAML, a longer key -> not reported as the field",
      "carries `unproven_reasons`" not in r.stderr, r.stderr)

# CS-9: the `proof_verdict` event of an accepted `unproven` carries `reasons`.
# Each case writes its own card, unique to this run, so a line left by another
# case or another run never passes for the one under test.
def written(card, extra="", verdict="unproven", prefix=""):
    card = f"{prefix}{card}-{TMP.name}"
    r = run("yaml", extra, verdict=verdict, rel=f"docs/proof/{card}.yaml")
    ev = last_event()
    mine = ev.get("event") == "proof_verdict" and ev.get("card") == card
    return r, mine, ev


r, mine, ev = written("cs9-red", "unproven_reasons: "
                      "[surviving-perturbation, vacuous-test]\n")
check("accepted unproven -> the event carries `reasons`",
      r.returncode == 0 and mine
      and ev.get("reasons") == ["surviving-perturbation", "vacuous-test"],
      f"rc={r.returncode} {ev}")
check("the event keeps card, verdict and level",
      mine and ev.get("verdict") == "unproven" and ev.get("level") == "full"
      and "blocked" not in ev, str(ev))

TEXT = "the run died halfway"
# case: (verdict, file lines, the `reasons` the event must carry)
CARRIES = {
    "order and repeats as written":
        ("unproven", "unproven_reasons: [zero-tests-run, vacuous-test, "
         "zero-tests-run, uncovered-line]\n",
         ["zero-tests-run", "vacuous-test", "zero-tests-run",
          "uncovered-line"]),
    "block list": ("unproven", "unproven_reasons:\n- vacuous-test\n"
                   "- surviving-perturbation\n",
                   ["vacuous-test", "surviving-perturbation"]),
    "one reason": ("unproven", "unproven_reasons: [uncovered-line]\n",
                   ["uncovered-line"]),
    "`other` with its text":
        ("unproven", f"unproven_reasons: [other]\n"
         f"unproven_reason_text: {TEXT}\n", ["other"]),
    "capitalised verdict":
        ("Unproven", "unproven_reasons: [vacuous-test]\n", ["vacuous-test"]),
    "quoted, padded verdict":
        ('" UNPROVEN "  # why', "unproven_reasons: [vacuous-test]\n",
         ["vacuous-test"]),
}
for i, (case, (verdict, extra, reasons)) in enumerate(CARRIES.items()):
    r, mine, ev = written(f"cs9-carries-{i}", extra, verdict=verdict)
    check(f"accepted unproven, {case} -> `reasons`",
          r.returncode == 0 and mine and ev.get("verdict") == "unproven"
          and ev.get("reasons") == reasons, f"rc={r.returncode} {ev}")
    check(f"{case}: the free text stays out of the ledger",
          TEXT not in json.dumps(ev) and "unproven_reason_text" not in ev,
          str(ev))

FIELD = "unproven_reasons: [vacuous-test]\n"
# case: (verdict, file lines, exit code, ledger `blocked`, card prefix)
WITHOUT = {
    "field missing": ("unproven", "", 2, "unproven_without_reasons", ""),
    "unknown value": ("unproven", "unproven_reasons: [flaky]\n", 2,
                      "unknown_unproven_reason", ""),
    "`other` without text": ("unproven", "unproven_reasons: [other]\n", 2,
                             "other_without_reason_text", ""),
    "the field on proven": ("proven", FIELD, 2, "reasons_on_proven", ""),
    "refused for a level name":
        ("unproven", FIELD + "levels: {l9: {status: pass}}\n", 2,
         "unknown_level_name", ""),
    "refused for the proof level":
        ("unproven", FIELD + "proof_level: half\n", 2,
         "unknown_proof_level", ""),
    "proven": ("proven", "", 0, None, ""),
    "needs-human with the field": ("needs-human", FIELD, 0, None, ""),
    "odd verdict `unproven.`": ("unproven.", FIELD, 0, None, ""),
    "odd verdict `[unproven]`": ("[unproven]", FIELD, 0, None, ""),
    "ui file": ("unproven", FIELD, 0, None, "ui-"),
    "ui file without the field": ("unproven", "", 0, None, "ui-"),
}
for i, (case, (verdict, extra, code, tag, prefix)) in \
        enumerate(WITHOUT.items()):
    r, mine, ev = written(f"cs9-without-{i}", extra, verdict=verdict,
                          prefix=prefix)
    check(f"{case} -> event without `reasons`",
          r.returncode == code and mine and ev.get("blocked") == tag
          and "reasons" not in ev, f"rc={r.returncode} {r.stderr[:200]} {ev}")

# both ends: the ledger line the hook writes is what `cepa metrics` counts
previous = os.environ["CEPA_TELEMETRY_DIR"]
os.environ["CEPA_TELEMETRY_DIR"] = str(TMP / "ledger")
run("yaml", "unproven_reasons: [surviving-perturbation, vacuous-test]\n")
r = subprocess.run([sys.executable, str(REPO / "common/bin/cepa-metrics")],
                   capture_output=True, text=True)
os.environ["CEPA_TELEMETRY_DIR"] = previous
said = [line.strip() for line in r.stdout.splitlines()]
check("`cepa metrics` counts the reasons of the hook's own event",
      r.returncode == 0 and "surviving-perturbation 1" in said
      and "vacuous-test 1" in said and "unrecorded 1" not in said,
      f"rc={r.returncode} {r.stdout[-900:]} {r.stderr[:300]}")

# CS-10: the agent file and the hook speak the same vocabulary. A reason is
# recognised as cited in these ways:
# - YAML model: any word on the `unproven_reasons:` line and on the comment
#   lines right below it (up to `unproven_reason_text`), so no prose goes there;
# - "Verdict routing": the marked-up name after an arrow. Every arrow of the
#   section must be followed by one. Without an arrow, any backticked lowercase
#   kebab-case name of the section counts too: it must be a value of the hook or
#   one of NOT_REASONS (so a new hyphenated name there goes into that set). A
#   one-word invented name without an arrow is not seen.
# The rules themselves (which condition gives which reason, when the field is
# due) are pinned as exact sentences, whitespace collapsed.
AGENT = (REPO / "build-hex" / "agents" / "proof-reviewer.md").read_text(
    encoding="utf-8")


def section(title):
    found = re.search(rf"^## {title}\n(.*?)(?=^## |\Z)", AGENT, re.M | re.S)
    return found.group(1) if found else ""


fence = re.search(r"^```yaml\n(.*?)^```", section("Write the artifact"),
                  re.M | re.S)
MODEL = fence.group(1) if fence else ""
ROUTING = section("Verdict routing")

field = re.search(r"^.*\bunproven_reasons:.*\n"
                  r"(?:[ \t]*#(?!.*unproven_reason_text).*\n)*", MODEL, re.M)
in_model = re.findall(r"[\w-]+", field.group(0).replace(
    "unproven_reasons:", "")) if field else []
in_routing = re.findall(r"→\s*`([^`]*)`", ROUTING)

for where, text, cited in (("YAML model", MODEL, in_model),
                           ("Verdict routing", ROUTING, in_routing)):
    for name in ("unproven_reasons", "unproven_reason_text"):
        check(f"agent, {where}: names `{name}`",
              re.search(rf"\b{name}\b", text) is not None)
    check(f"agent, {where}: cites reasons", bool(cited), "none found")
    missing = [v for v in guard.UNPROVEN_REASONS if v not in cited]
    check(f"agent, {where}: cites every value of the hook", not missing,
          f"missing: {missing}")
    outside = [v for v in cited if v not in guard.UNPROVEN_REASONS]
    check(f"agent, {where}: cites no value outside the hook's", not outside,
          f"outside: {outside}")
check("agent, Verdict routing: every arrow is followed by a marked-up name",
      ROUTING.count("→") == len(in_routing),
      f"{ROUTING.count('→')} arrows, {len(in_routing)} names")

NOT_REASONS = {"needs-human", "capture-build-result", "green-at-base"}
kebab = re.findall(r"`([a-z]+(?:-[a-z]+)+)`", ROUTING)
stray = [t for t in kebab
         if t not in guard.UNPROVEN_REASONS and t not in NOT_REASONS]
check("agent, Verdict routing: no other hyphenated name", not stray,
      f"stray: {stray}")

PINNED = {
    "Verdict routing": (ROUTING, (
        ("surviving mutant reason",
         "- surviving perturbation or surviving PIT mutant → "
         "`surviving-perturbation`"),
        ("uncovered line reason",
         "- hard-uncovered changed line → `uncovered-line`"),
        ("regression reason",
         "- bug regression green at base → `regression-green-at-base`"),
        ("zero tests reason",
         "- green run with zero tests → `zero-tests-run`"),
        ("vacuous test reason",
         "- the perturbation survived because the test never exercises the "
         "changed branch or asserts nothing about it (add it to the list) → "
         "`vacuous-test`"),
        ("other reason",
         "- anything else → `other`, and say what it is in "
         "`unproven_reason_text`"),
        ("list of every reason, closed",
         "a list of every reason that applies, from a closed vocabulary"),
        ("when the field is due",
         "It is required on `unproven`, refused on `proven` and not required "
         "on `needs-human`."),
    )),
    "YAML model": (MODEL, (
        ("fields only when unproven",
         "# Only when `unproven` (see Verdict routing), uncomment:"),
        ("text due with other",
         '# unproven_reason_text: "" # required with `other`: what the reason '
         "is"),
    )),
    "Write the artifact": (section("Write the artifact"), (
        ("what the guard blocks",
         "It also blocks an `unproven` without valid `unproven_reasons`, and a "
         "`proven` that carries the field."),
    )),
}
for where, (text, sentences) in PINNED.items():
    flat = " ".join(text.split())
    for label, sentence in sentences:
        check(f"agent, {where}: {label}", sentence in flat,
              f"missing: {sentence}")

# the model is YAML as written, and filled in as `unproven` the hook takes it
try:
    parsed = yaml.safe_load(MODEL)
except yaml.YAMLError as exc:
    parsed = str(exc)
check("agent, YAML model: parses", isinstance(parsed, dict), str(parsed))
r = run("yaml", content=MODEL)
check("agent, YAML model as written -> allowed", r.returncode == 0,
      f"rc={r.returncode} {r.stderr[:300]}")
filled, hits = MODEL, []
for pattern, new in (
        (r"^verdict: needs-human", "verdict: unproven"),
        (r"^# unproven_reasons: \[[^\]]*\]",
         f"unproven_reasons: [{', '.join(guard.UNPROVEN_REASONS)}]"),
        (r'^# unproven_reason_text: ""', 'unproven_reason_text: "why"')):
    filled, n = re.subn(pattern, new, filled, flags=re.M)
    hits.append(n)
check("agent, YAML model: the three lines to fill are there", hits == [1, 1, 1],
      str(hits))
r = run("yaml", content=filled)
check("agent, YAML model filled as `unproven` -> allowed", r.returncode == 0,
      f"rc={r.returncode} {r.stderr[:300]}")

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof verdict-reasons tests passed")
