#!/usr/bin/env python3
"""`verdict: unproven` must say why, in `unproven_reasons`
(docs/spec/unproven-reasons-reach-the-builder.md, CS-6).

build-hex/hooks/proof-verdict-guard.py reads the file with PyYAML, and with
`shape_problem`, a closed list of accepted shapes, when PyYAML cannot load. The
cases run under both. The fallback is reached for real: a copy of the hook with
no `_vendor/` beside it, run with `python3 -S` (no site-packages). Without PyYAML
no `unproven` passes.

Run with `tests/run-all.sh --quick test_proof_verdict_reasons`.
"""

import importlib.util
import json
import random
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
        "unproven_reasons: [ vacuous-test , other ]  # why\n",
    "block list": "unproven_reasons:\n  - surviving-perturbation\n",
    "block list of two": "unproven_reasons:\n- other\n- vacuous-test\n",
    "block list, unindented": "unproven_reasons:\n- surviving-perturbation\n",
    "block list, comment on the item":
        "unproven_reasons:\n  - other  # why\n",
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
        "unproven_reasons: [other]\nlevels:\n  l2_coverage:\n    status: pass\n",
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
        r = run(parser, "unproven_reasons: [other]\n", verdict=verdict)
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

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof verdict-reasons tests passed")
