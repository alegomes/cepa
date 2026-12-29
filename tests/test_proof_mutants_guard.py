#!/usr/bin/env python3
"""`proof-verdict-guard` against `docs/proof/<item>.mutants.yaml`
(docs/spec/mechanical-mutation-before-the-agent.md, CS-10).

A `proven` that cites the mechanical mutation (`technique: mechanical+
perturbation`) must name, in the perturbation results, every break that is not
`killed` (by its id) and every `not_mutated` line (as `file:line` or
`file:first-last`). The result file has the shape `cepa mutate` writes.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate

isolate()
TMP = Path(tempfile.mkdtemp(prefix="proof-mutants-guard-")).resolve()
TELE = TMP / "tele"

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"
HEAD = "[build-hex proof-verdict-guard] BLOCKED: "
TAG = "mutants_not_treated"
UNREADABLE = "mutants_unreadable"
FAILURES = []


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def mutant(ident, state, line):
    return {"id": ident, "file": "lib/x.py", "line": line, "operator": "return-none",
            "original": "return total", "mutated": "return None",
            "tests": ["tests/test_x.py"], "state": state, "seconds": 0.1,
            "limit_seconds": 30}


def left(file, line, reason="no-operator"):
    return {"file": file, "line": line, "reason": reason}


# M3 survived, M5 timed out, one line without a break; M1, M13 and M30 are killed
MUTANTS = [mutant("M1", "killed", 1), mutant("M3", "survived", 3),
           mutant("M5", "timeout", 5), mutant("M13", "killed", 13),
           mutant("M30", "killed", 30)]
LINES = [left("lib/x.py", 7)]
THREE = ["M3: equivalent", "M5: manual break, red", "lib/x.py:7 is a constant"]


def repo(name, mutants=MUTANTS, not_mutated=LINES, raw=None):
    """A tree with `docs/proof/CS-1.mutants.yaml` (JSON is YAML)."""
    folder = TMP / name / "docs" / "proof"
    folder.mkdir(parents=True)
    if raw is None:
        raw = json.dumps({"schema_version": 1, "card": "CS-1",
                          "mutants": mutants, "not_mutated": not_mutated})
    (folder / "CS-1.mutants.yaml").write_text(raw, encoding="utf-8")
    return TMP / name


def artifact(results, verdict="proven", technique="mechanical+perturbation",
             head="", tail=""):
    listed = "".join(f"        - {json.dumps(r)}\n" for r in results)
    reasons = ("unproven_reasons: [surviving-perturbation]\n"
               if verdict == "unproven" else "")
    return (f"{head}schema_version: 2\ncard: CS-1\nverdict: {verdict}\n{reasons}"
            "levels:\n"
            "  l3_load_bearing:\n"
            f"    technique: {technique}\n"
            "    perturbation:\n"
            "      status: pass\n"
            "      results:\n"
            f"{listed or '        []' + chr(10)}"
            f"{tail}")


def ledger():
    return [json.loads(line) for f in sorted(TELE.glob("events-*.jsonl"))
            for line in f.read_text().splitlines()]


def run(root, content, file_path=None, hook=HOOK, cwd=None, path=None,
        timeout=None, extra_env=None):
    """`cwd` is the payload's; `path` is a `PYTHONPATH` for the hook."""
    payload = json.dumps({
        "tool_name": "Write", "cwd": str(cwd or root),
        "tool_input": {"file_path": file_path or str(root / "docs/proof/CS-1.yaml"),
                       "content": content}})
    env = dict(os.environ, CEPA_TELEMETRY_DIR=str(TELE), **(extra_env or {}))
    if path:
        env["PYTHONPATH"] = str(path)
    shutil.rmtree(TELE, ignore_errors=True)
    (TMP / "elsewhere").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(hook)], input=payload, env=env,
                          capture_output=True, text=True, cwd=str(TMP / "elsewhere"),
                          timeout=timeout)


def tags():
    return [(e.get("event"), e.get("verdict"), e.get("blocked")) for e in ledger()]


def refused(name, r, named=(), not_named=(), tag=TAG):
    check(f"{name}: refused", r.returncode == 2 and r.stderr.startswith(HEAD),
          f"rc={r.returncode} err={r.stderr[-800:]!r}")
    # what is missing is listed one per line, as `    - <citation> ...`
    listed = [line.split()[1] for line in r.stderr.splitlines()
              if line.startswith("    - ")]
    if tag == TAG:
        check(f"{name}: lists exactly {list(named)}", listed == list(named), listed)
    else:
        for piece in named:
            check(f"{name}: says {piece!r}", piece in r.stderr, r.stderr[-800:])
    for piece in not_named:
        check(f"{name}: does not say {piece!r}", piece not in r.stderr, r.stderr[-800:])
    check(f"{name}: telemetry", tags() == [("proof_verdict", "proven", tag)], tags())


def allowed(name, r, verdict="proven"):
    check(f"{name}: allowed", r.returncode == 0 and not r.stderr,
          f"rc={r.returncode} err={r.stderr[-800:]!r}")
    check(f"{name}: telemetry", tags() == [("proof_verdict", verdict, None)], tags())


# ── the red test of CS-10 ────────────────────────────────────────────────────
root = repo("base")
r = run(root, artifact([]))
refused("nothing cited", r, ["M3", "M5", "lib/x.py:7"], not_named=["M13", "M30"])
for piece in ("CS-1.mutants.yaml", "survived", "timeout", "no-operator",
              "levels.l3_load_bearing.perturbation.results"):
    check(f"nothing cited: says {piece!r}", piece in r.stderr, r.stderr[-800:])

for skipped, name in enumerate(["M3", "M5", "lib/x.py:7"]):
    cited = [c for i, c in enumerate(THREE) if i != skipped]
    refused(f"only {name} missing", run(root, artifact(cited)), [name])

allowed("all three cited", run(root, artifact(THREE)))
allowed("all three in one result",
        run(root, artifact(["M3, M5 and (lib/x.py:7): treated"])))

# ── no accidental citation ───────────────────────────────────────────────────
others = ["M5", "lib/x.py:7"]
for text in ("M30 broken by hand", "M13 too", "xM3", "M3a", "m3", "_M3", "M3_"):
    refused(f"`{text}` does not cite M3", run(root, artifact([text, *others])), ["M3"])
for text in ("lib/x.py:70", "other/lib/x.py:7", "_lib/x.py:7", "lib/x.py line 7",
             "lib/x.py:17", "lib/x.py:1-6", "lib/x.py:8-9", "lib/x.py:7a",
             "lib/x.py:7_", "2lib/x.py:7", "lib/x.py7", "lib/x.py: 7",
             "lib/x.py:1-6-9"):
    refused(f"`{text}` does not cite the line",
            run(root, artifact(["M3", "M5", text])), ["lib/x.py:7"])
for text in ("lib/x.py:5-9", "lib/x.py:7-9", "lib/x.py:5-7", "lib/x.py:7."):
    allowed(f"`{text}` cites line 7", run(root, artifact(["M3", "M5", text])))

# outside the perturbation results, nothing counts
all_three = "M3 M5 lib/x.py:7"
refused("cited only in a comment",
        run(root, artifact([], head=f"# {all_three}\n")), ["M3", "M5", "lib/x.py:7"])
refused("cited only in other fields",
        run(root, artifact([], tail=f"      run: {all_three}\n"
                                    "  l2_coverage:\n    status: pass\n"
                                    f"    results: [\"{all_three}\"]\n"
                                    f"routing_reason: {all_three}\n")),
        ["M3", "M5", "lib/x.py:7"])

# results written as mappings, or as one block of text
allowed("results as mappings", run(root, artifact(
    [{"M3": "equivalent"}, {"id": "M5", "where": ["lib/x.py:7"]}])))
block = artifact([]).replace("      results:\n        []\n",
                             f"      results: |\n        {all_three}\n")
allowed("results as a block text", run(root, block))

# ── when the check applies ───────────────────────────────────────────────────
allowed("technique without mechanical",
        run(root, artifact([], technique="perturbation")))
allowed("technique pit+perturbation",
        run(root, artifact([], technique="pit+perturbation")))
refused("technique in another case",
        run(root, artifact([], technique="Mechanical+Perturbation")),
        ["M3", "M5", "lib/x.py:7"])
for where, content in (
        ("on the perturbation", artifact([], technique="perturbation").replace(
            "      status: pass\n",
            "      status: pass\n      technique: mechanical+perturbation\n")),
        ("at the top", artifact([], technique="perturbation",
                                head="technique: mechanical+perturbation\n")),
        ("as a list", artifact([], technique="[mechanical, perturbation]"))):
    refused(f"technique {where}", run(root, content), ["M3", "M5", "lib/x.py:7"])
for verdict in ("unproven", "needs-human"):
    allowed(f"verdict {verdict}", run(root, artifact([], verdict=verdict)),
            verdict=verdict)

# nothing left to treat
allowed("all killed", run(repo("killed", mutants=[mutant("M1", "killed", 1)],
                               not_mutated=[]), artifact([])))
# an unknown state is not `killed`
refused("unknown state", run(repo("odd", mutants=[mutant("M1", "skipped", 1)],
                                  not_mutated=[]), artifact([])), ["M1"])

# ── where the result file is looked for ──────────────────────────────────────
refused("relative file_path", run(root, artifact([]), file_path="docs/proof/CS-1.yaml"),
        ["M3", "M5", "lib/x.py:7"])
refused("proof under .claude/proof",
        run(root, artifact([]), file_path=str(root / ".claude/proof/CS-1.yaml")),
        ["M3", "M5", "lib/x.py:7"])
# without the file, judged as before (refusing that is CS-11)
allowed("no mutants file",
        run(root, artifact([]), file_path=str(root / "docs/proof/CS-2.yaml")))

# ── a result file that cannot be judged ──────────────────────────────────────
for name, raw in (
        ("not-yaml", "mutants: [\n"),
        ("not-a-mapping", "- M1\n"),
        ("no-lists", "schema_version: 1\n"),
        ("no-not-mutated", "mutants: []\n"),
        ("mutant-without-id", "mutants: [{state: survived}]\nnot_mutated: []\n"),
        ("mutant-without-state", "mutants: [{id: M1}]\nnot_mutated: []\n"),
        ("line-without-file", "mutants: []\nnot_mutated: [{line: 3}]\n"),
        ("line-as-text", "mutants: []\nnot_mutated: [{file: a.py, line: x}]\n")):
    refused(name, run(repo(name, raw=raw), artifact([])),
            ["CS-1.mutants.yaml", "could not be checked"], tag=UNREADABLE)

# ── the proof file itself cannot be read ─────────────────────────────────────
broken = artifact(THREE) + "note: a: b\n"
refused("unreadable proof", run(root, broken),
        ["could not be read as YAML"], tag=UNREADABLE)
allowed("unreadable proof, no mutants file",
        run(root, broken, file_path=str(root / "docs/proof/CS-2.yaml")))
allowed("unreadable proof without mechanical",
        run(root, artifact([], technique="perturbation") + "note: a: b\n"))

# ── an error inside the check never ends in exit 1, which lets the write pass ─
(TMP / "inject").mkdir()
(TMP / "inject" / "sitecustomize.py").write_text(
    "import pathlib\n"
    "_exists = pathlib.Path.exists\n"
    "def exists(self, *args, **kwargs):\n"
    "    if self.name.endswith('.mutants.yaml'):\n"
    "        raise PermissionError('injected')\n"
    "    return _exists(self, *args, **kwargs)\n"
    "pathlib.Path.exists = exists\n", encoding="utf-8")
refused("error inside the check", run(root, artifact(THREE), path=TMP / "inject"),
        ["could not be checked against the mechanical mutation",
         "PermissionError: injected"], tag=UNREADABLE)

# ── the result file is next to the proof, not under the payload's cwd ────────
(TMP / "other-cwd").mkdir()
refused("cwd outside the proof's tree",
        run(root, artifact([]), cwd=TMP / "other-cwd"), ["M3", "M5", "lib/x.py:7"])

# ── aliases: each container is read once ─────────────────────────────────────
bomb = "z0: &z0 [" + ", ".join(["x"] * 10) + "]\n" + "".join(
    f"z{n}: &z{n} [" + ", ".join([f"*z{n - 1}"] * 10) + "]\n" for n in range(1, 12))
try:
    allowed("alias bomb under `technique`", run(root, artifact(
        [], technique="perturbation", head=bomb + "technique: *z11\n"), timeout=20))
except subprocess.TimeoutExpired:
    check("alias bomb under `technique`: ends", False, "no answer in 20s")

# ── the line read when the proof is not YAML ─────────────────────────────────
for name, line in (("capital", "technique: Mechanical"),
                   ("quoted key", '"technique": mechanical')):
    content = artifact([]).replace("technique: mechanical+perturbation", line)
    refused(f"unreadable proof, {name}", run(root, content + "note: a: b\n"),
            ["could not be read as YAML"], tag=UNREADABLE)
allowed("unreadable proof, `mechanical` only in a comment", run(
    root, artifact([], technique="perturbation  # not mechanical") + "note: a: b\n"))
allowed("unreadable proof, `mechanical` on another line", run(
    root, artifact([], technique="perturbation",
                   tail="routing_reason: not mechanical\n") + "note: a: b\n"))
for name, line in (("space before the colon", "technique : mechanical"),
                   ("space and tab before the colon", "technique \t: mechanical"),
                   ("colon on the next line", "? technique\n    : mechanical"),
                   ("single-quoted key", "'technique': mechanical"),
                   ("no space after the colon", "technique:mechanical"),
                   ("`mechanical` last", "technique: perturbation+mechanical")):
    content = artifact([]).replace("technique: mechanical+perturbation", line)
    refused(f"unreadable proof, {name}", run(root, content + "note: a: b\n"),
            ["could not be read as YAML"], tag=UNREADABLE)
for name, line in (("no colon", "technique was not mechanical"),
                   ("two quotes after the key", 'technique"": mechanical'),
                   ("`mechanic`", "technique: mechanic"),
                   ("`echanical`", "technique: echanical"),
                   ("`echnique`", "echnique: mechanical")):
    content = artifact([], technique="perturbation", tail=f"{line}\n")
    allowed(f"unreadable proof, {name}", run(root, content + "note: a: b\n"))

# ── shapes and spellings ─────────────────────────────────────────────────────
allowed("perturbation written as text", run(root, artifact(
    [], technique="perturbation").split("    perturbation:\n")[0]
    + "    perturbation: done\n"))
allowed("block text, one citation per line", run(root, artifact([]).replace(
    "      results:\n        []\n",
    "      results: |\n        M3\n        M5\n        lib/x.py:7\n")))
allowed("one result with several lines",
        run(root, artifact(["M3\nM5\nlib/x.py:7"])))

dotted = repo("dotted", mutants=[mutant("M.3", "survived", 3)])
refused("an id is not a pattern", run(dotted, artifact(["Mx3", "lib/x.py:7"])),
        ["M.3"])
allowed("an id with a dot, cited", run(dotted, artifact(["M.3 lib/x.py:7"])))
for text in ("lib/xapy:7", "a.lib/x.py:7", "a-lib/x.py:7"):
    refused(f"`{text}` does not cite lib/x.py",
            run(root, artifact(["M3", "M5", text])), ["lib/x.py:7"])

refused("says where the break is", run(root, artifact(["M5", "lib/x.py:7"])), ["M3"])
r = run(root, artifact(["M5", "lib/x.py:7"]))
check("says where the break is: id, state, file:line",
      "    - M3 (survived lib/x.py:3)\n" in r.stderr, r.stderr[-800:])

# a value from the result file cannot add lines to the refusal
forged = "\n    - FORGED"
for field in ("id", "state", "file", "line"):
    entry = dict(mutant("M3", "survived", 3), **{field: f"v{forged}"})
    r = run(repo(f"forged-{field}", mutants=[entry], not_mutated=[]), artifact([]))
    check(f"newline in a break's {field}: refused on one line",
          r.returncode == 2 and "FORGED" in r.stderr and forged not in r.stderr,
          r.stderr[-800:])
for field in ("file", "reason"):
    entry = dict(left("a.py", 3), **{field: f"v{forged}"})
    r = run(repo(f"forged-left-{field}", mutants=[], not_mutated=[entry]), artifact([]))
    check(f"newline in an unbroken line's {field}: refused on one line",
          r.returncode == 2 and "FORGED" in r.stderr and forged not in r.stderr,
          r.stderr[-800:])

for name, raw in (("result-as-list", "- M1\n"),
                  ("mutants-as-mapping", "mutants: {}\nnot_mutated: []\n"),
                  ("not-mutated-as-mapping", "mutants: []\nnot_mutated: {}\n")):
    refused(name, run(repo(name, raw=raw), artifact([])),
            ["ValueError: no `mutants` and `not_mutated` lists"], tag=UNREADABLE)
refused("empty id", run(repo("empty-id", mutants=[mutant("", "killed", 1)]),
                        artifact(THREE)),
        ["ValueError: a `mutants` entry without `id` or `state`"], tag=UNREADABLE)
# the cause is said, and cut
r = run(repo("long-cause", raw="mutants: *" + "a" * 300 + "\n"), artifact([]))
refused("long cause", r, ["ComposerError: found undefined alias"],
        not_named=["a" * 100], tag=UNREADABLE)

# ── many missing: each one is listed ─────────────────────────────────────────
many = repo("many", mutants=[], not_mutated=[left("a.sh", n, "unsupported-language")
                                             for n in range(1, 61)])
refused("sixty lines", run(many, artifact([])), [f"a.sh:{n}" for n in range(1, 61)])
allowed("sixty lines as one range", run(many, artifact(["a.sh:1-60: shell"])))
allowed("two lines of one file, cited apart", run(
    repo("two-lines", mutants=[],
         not_mutated=[left("lib/x.py", 7), left("lib/x.py", 9)]),
    artifact(["lib/x.py:7", "lib/x.py:9"])))
allowed("a line with three digits, cited alone", run(
    repo("long-file", mutants=[], not_mutated=[left("lib/x.py", 120)]),
    artifact(["lib/x.py:120"])))
allowed("an id between brackets", run(root, artifact(["(M3) M5 lib/x.py:7"])))

# ── each shape check names the list that is wrong ────────────────────────────
for name, raw, cause in (
        ("mutant-as-text", "mutants: [M1]\nnot_mutated: []\n", "`mutants`"),
        ("id-as-number", "mutants: [{id: 3, state: killed}]\nnot_mutated: []\n",
         "`mutants`"),
        ("state-null", "mutants: [{id: M1, state: null}]\nnot_mutated: []\n",
         "`mutants`"),
        ("line-entry-as-text", "mutants: []\nnot_mutated: [a.py]\n",
         "`not_mutated`"),
        ("line-without-file, cause", "mutants: []\nnot_mutated: [{line: 3}]\n",
         "`not_mutated`")):
    refused(name, run(repo(f"shape-{name}", raw=raw), artifact(["M1"])),
            [f"ValueError: a {cause} entry"], tag=UNREADABLE)

# ── the cause of an error stays on one line ──────────────────────────────────
r = run(repo("multi-line-cause", raw="mutants: [\n"), artifact([]))
check("cause of a broken result file: on one line",
      r.returncode == 2 and "could not be checked" in r.stderr
      and "\\n" not in r.stderr, r.stderr[-800:])
(TMP / "inject-lines").mkdir()
(TMP / "inject-lines" / "sitecustomize.py").write_text(
    (TMP / "inject" / "sitecustomize.py").read_text(encoding="utf-8").replace(
        "'injected'", "'injected\\n    - FORGED'"), encoding="utf-8")
r = run(root, artifact(THREE), path=TMP / "inject-lines")
check("cause of an error inside the check: on one line",
      r.returncode == 2 and "FORGED" in r.stderr
      and "\n    - FORGED" not in r.stderr, r.stderr[-800:])

# ── finer spellings, from the fourth proof ───────────────────────────────────
# Each case is here because a small change to the guard left the ones above green.
for name, line, cites in (
        ("quoted value", 'technique: "mechanical"', True),
        ("flow list", "technique: [mechanical, perturbation]", True),
        ("long value", "technique: pit-and-mutation-and-a-long-tail-of-words-"
                       "mechanical", True),
        ("suffix glued", "technique: mechanically", True),
        ("prefix glued", "technique: semimechanical", True),
        ("dot after the key", "technique.: mechanical", False),
        ("backtick after the key", "technique`: mechanical", False),
        ("equals sign", "technique= mechanical", False),
        ("`mechanica`", "technique: mechanica", False)):
    r = run(root, artifact([]).replace("technique: mechanical+perturbation", line)
            + "note: a: b\n")
    if cites:
        refused(f"unreadable proof, {name}", r, ["could not be read as YAML"],
                tag=UNREADABLE)
    else:
        allowed(f"unreadable proof, {name}", r)
allowed("technique `mechanic`, readable proof",
        run(root, artifact([], technique="mechanic+perturbation")))

only_m3 = repo("only-m3", mutants=[mutant("M3", "survived", 3)], not_mutated=[])
for text in ("M3.", "`M3`.", ".M3", "-M3", "M3-", ":M3", ",M3", ")M3", "M3("):
    allowed(f"`{text}` cites M3", run(only_m3, artifact([text])))
for text in ("éM3", "M3é", "1M3"):
    refused(f"`{text}` does not cite M3", run(only_m3, artifact([text])), ["M3"])

for text in ("`lib/x.py:7`", ",lib/x.py:7", ":lib/x.py:7", ")lib/x.py:7",
             "lib/x.py:7-", "lib/x.py:7(", "lib/x.py:7/", "lib/x.py:7-only",
             "lib/x.py:7`", "lib/x.py:7, done", "lib/x.py:\uff17",
             "lib/x.py:5-\uff19"):
    allowed(f"`{text}` cites line 7", run(root, artifact(["M3", "M5", text])))
for text in ("élib/x.py:7", "lib/x.py:7é", "lib/x.py:70a", "LIB/X.PY:7",
             "lib/x.py.7", "lib/x.py:5.9", "lib/x.py:5 9", "lib/x.py:5 -9",
             "lib/x.py:5- 9", "lib/x.py:5 - 9", "lib/x.py:5,9", "lib/x.py:5:9",
             "lib/x.py:5--9"):
    refused(f"`{text}` does not cite the line",
            run(root, artifact(["M3", "M5", text])), ["lib/x.py:7"])
for line, text in ((1100, "lib/x.py:1000-1200"), (110, "lib/x.py:100-120"),
                   (1200, "lib/x.py:1200")):
    allowed(f"`{text}` cites line {line}", run(
        repo(f"line-{line}", mutants=[], not_mutated=[left("lib/x.py", line)]),
        artifact([text])))
r = run(repo("spaced-path", mutants=[], not_mutated=[left("a b.py", 3)]),
        artifact(["b.py:3", "see a"]))
check("a path split over two results is not cited",
      r.returncode == 2 and "    - a b.py:3 " in r.stderr, r.stderr[-800:])

# only the exact `killed` is killed
for state in ("KILLED", "killed-late"):
    refused(f"state {state}", run(
        repo(f"state-{state}", mutants=[mutant("M1", state, 1)], not_mutated=[]),
        artifact([])), ["M1"])

# an entry without the fields that are only shown is still listed
entry = mutant("M3", "survived", 3)
del entry["file"]
refused("a break without file", run(
    repo("break-without-file", mutants=[entry], not_mutated=[]), artifact([])), ["M3"])
entry = left("a.py", 3)
del entry["reason"]
refused("a line without reason", run(
    repo("line-without-reason", mutants=[], not_mutated=[entry]), artifact([])),
    ["a.py:3"])
refused("file as a number", run(
    repo("file-as-number", raw="mutants: []\nnot_mutated: [{file: 3, line: 1}]\n"),
    artifact([])), ["ValueError: a `not_mutated` entry"], tag=UNREADABLE)
refused("no `not_mutated`, cause", run(
    repo("no-not-mutated-cause", raw="mutants: []\n"), artifact([])),
    ["ValueError: no `mutants` and `not_mutated` lists"], tag=UNREADABLE)
refused("sixty-one lines", run(
    repo("sixty-one", mutants=[], not_mutated=[left("a.sh", n) for n in range(1, 62)]),
    artifact([])), [f"a.sh:{n}" for n in range(1, 62)])

# each refusal names the proof file and says what to do
r = run(root, artifact([]))
check("refusal names the proof file",
      r.stderr.startswith(f"{HEAD}{root / 'docs/proof/CS-1.yaml'} "), r.stderr[:300])
check("refusal says how to treat", "Treat each one" in r.stderr, r.stderr[-300:])
r = run(root, broken)
check("unreadable proof: names the result file and the fix",
      "CS-1.mutants.yaml" in r.stderr and "Fix the YAML" in r.stderr, r.stderr[-400:])
r = run(repo("run-again", raw="mutants: [\n"), artifact([]))
check("unreadable result file: says to run again",
      "Run `cepa mutate` again" in r.stderr, r.stderr[-400:])

# the result file is UTF-8 whatever the locale (written raw: json.dumps escapes)
allowed("non-ASCII path under a latin-1 locale", run(
    repo("latin-1", raw='{"mutants": [], "not_mutated": '
                        '[{"file": "ção.py", "line": 3, "reason": "x"}]}'),
    artifact(["ção.py:3"]),
    extra_env={"LC_ALL": "en_US.ISO8859-1", "PYTHONUTF8": "0",
               "PYTHONCOERCECLOCALE": "0"}))

# nor can the folder's name add lines to the refusal
for name, raw, content in (("untreated", None, artifact([])),
                           ("unreadable result", "mutants: [\n", artifact([])),
                           ("unreadable proof", None, broken)):
    r = run(repo(f"folder {name}{forged}", raw=raw), content,
            file_path="docs/proof/CS-1.yaml")
    check(f"newline in the tree's path, {name}: refused on one line",
          r.returncode == 2 and "FORGED" in r.stderr and forged not in r.stderr,
          r.stderr[-800:])

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof mutants guard tests passed")
