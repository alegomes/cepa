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


def run(root, content, file_path=None, hook=HOOK):
    payload = json.dumps({
        "tool_name": "Write", "cwd": str(root),
        "tool_input": {"file_path": file_path or str(root / "docs/proof/CS-1.yaml"),
                       "content": content}})
    env = dict(os.environ, CEPA_TELEMETRY_DIR=str(TELE))
    shutil.rmtree(TELE, ignore_errors=True)
    (TMP / "elsewhere").mkdir(exist_ok=True)
    return subprocess.run([sys.executable, str(hook)], input=payload, env=env,
                          capture_output=True, text=True, cwd=str(TMP / "elsewhere"))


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
for text in ("M30 broken by hand", "M13 too", "xM3", "M3a", "m3"):
    refused(f"`{text}` does not cite M3", run(root, artifact([text, *others])), ["M3"])
for text in ("lib/x.py:70", "other/lib/x.py:7", "_lib/x.py:7", "lib/x.py line 7",
             "lib/x.py:17", "lib/x.py:1-6", "lib/x.py:8-9", "lib/x.py:7a"):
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

# an error inside the check never ends in exit 1, which would let the write pass:
# the result file's name is too long to be looked up
long_name = run(root, artifact([]),
                file_path=str(root / "docs" / "proof" / ("x" * 250 + ".yaml")))
check("name too long for the result file: exit 2, or 0 where Python says absent",
      long_name.returncode == (2 if sys.version_info < (3, 14) else 0),
      f"rc={long_name.returncode} err={long_name.stderr[-400:]!r}")

# ── the proof file itself cannot be read ─────────────────────────────────────
broken = artifact(THREE) + "note: a: b\n"
refused("unreadable proof", run(root, broken),
        ["could not be read as YAML"], tag=UNREADABLE)
allowed("unreadable proof, no mutants file",
        run(root, broken, file_path=str(root / "docs/proof/CS-2.yaml")))
allowed("unreadable proof without mechanical",
        run(root, artifact([], technique="perturbation") + "note: a: b\n"))

# ── many missing: each one is listed ─────────────────────────────────────────
many = repo("many", mutants=[], not_mutated=[left("a.sh", n, "unsupported-language")
                                             for n in range(1, 61)])
refused("sixty lines", run(many, artifact([])), [f"a.sh:{n}" for n in range(1, 61)])
allowed("sixty lines as one range", run(many, artifact(["a.sh:1-60: shell"])))

shutil.rmtree(TMP, ignore_errors=True)
print()
if FAILURES:
    print(f"{len(FAILURES)} failure(s): {FAILURES}")
    sys.exit(1)
print("all proof mutants guard tests passed")
