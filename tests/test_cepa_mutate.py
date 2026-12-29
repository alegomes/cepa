#!/usr/bin/env python3
"""`cepa mutate <item>` (common/bin/cepa-mutate, CS-1 of
docs/spec/mechanical-mutation-before-the-agent.md): breaks the changed Python
lines of a queue item one at a time, runs the tests tied to the file and writes
docs/proof/<item>.mutants.yaml.

Every run is against a fake git repo with a queue item that has `base_commit`.
The real `cepa isolate` is used, except where a copy of `common/` with a fake
`cepa-isolate` records or refuses the calls.

No dependencies besides pytest (for the pytest family) — run with
`python3 tests/test_cepa_mutate.py`.
"""

import argparse
import difflib
import hashlib
import importlib.machinery
import importlib.util
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "common" / "_vendor"))
import yaml  # noqa: E402

BIN = REPO / "common" / "bin" / "cepa-mutate"
LAUNCHER = REPO / "common" / "bin" / "cepa"
GUARD = REPO / "build-hex" / "hooks" / "proof-verdict-guard.py"
FIELDS = ("id", "file", "line", "operator", "original", "mutated", "tests",
          "state", "seconds", "limit_seconds")

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True).stdout


def put(repo, files):
    for rel, text in files.items():
        p = repo / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(text if isinstance(text, bytes) else text.encode("utf-8"))


def commit(repo, files, message):
    put(repo, files)
    git(repo, "add", "-A", "--", *files)
    git(repo, "commit", "-qm", message)
    return git(repo, "rev-parse", "HEAD").strip()


def make_repo(tmp, base, head, claimed=None, name="proj", queues=("q",)):
    """A repo whose item IT-1 reserved the `base` commit and delivered `head`."""
    repo = tmp / name
    repo.mkdir(parents=True)
    git(repo, "init", "-q")
    git(repo, "config", "user.email", "t@t")
    git(repo, "config", "user.name", "t")
    base_id = commit(repo, dict({"README.md": "x\n"}, **base), "base")
    head_id = commit(repo, head, "head")
    owner = {"session_id": "s", "cwd": str(repo), "base_commit": base_id}
    owner.update(claimed or {})
    owner = {k: v for k, v in owner.items() if v is not None}
    for q in queues:
        put(repo, {f".claude/queues/{q}/queue.yaml": yaml.safe_dump({
            "schema_version": 2, "mode": "single-track", "queue": q,
            "items": [{"id": "IT-1", "title": "t", "why": "w",
                       "status": "in_progress", "blocked_by": [],
                       "human_pending": None, "claimed_by": owner}]})})
    return repo, base_id, head_id


def run(repo, *args, binary=None, item="IT-1", env=None, python=None,
        launcher=False):
    if launcher:  # with `binary`, the launcher of the same copy of `common/`
        cmd = [str(Path(binary).with_name("cepa") if binary else LAUNCHER), "mutate"]
    else:
        cmd = [python or sys.executable, str(binary or BIN)]
    return subprocess.run(cmd + [item, "--repo", str(repo), *args],
                          capture_output=True, text=True, timeout=300,
                          env=dict(os.environ, **(env or {})))


def result(repo):
    p = repo / "docs" / "proof" / "IT-1.mutants.yaml"
    return yaml.safe_load(p.read_text(encoding="utf-8")) if p.exists() else None


def states(doc):
    return [(m["line"], m["operator"], m["state"]) for m in doc["mutants"]]


def refused(label, repo, r, needle, code):
    check(f"{label}: exit {code}", r.returncode == code,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    check(f"{label}: stderr says {needle!r}", needle in r.stderr, f"err={r.stderr!r}")
    check(f"{label}: nothing written",
          not (repo / "docs" / "proof" / "IT-1.mutants.yaml").is_file())
    check(f"{label}: no throwaway worktree left",
          git(repo, "worktree", "list").count("\n") == 1,
          git(repo, "worktree", "list"))


def script(body):
    return ("import os, sys\n"
            "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
            "def main():\n" + "".join(f"    {l}\n" for l in body.splitlines())
            + "if __name__ == '__main__':\n    main()\n")


X_BASE = """def f(a, b):
    total = 1
    if a < b:
        total = a - b
    return None
"""
X_HEAD = """def f(a, b):
    total = 1
    if a > b:
        total = a - b
    return total
"""
X_TEST = script("from x import f\n"
                "assert f(3, 1) == 2\nassert f(1, 3) == 1\nassert f(2, 2) == 1")
X_REPO = ({"lib/x.py": X_BASE}, {"lib/x.py": X_HEAD, "tests/test_x.py": X_TEST})


def test_cs1(tmp):
    repo, base_id, head_id = make_repo(tmp, *X_REPO)
    r = run(repo, launcher=True)
    check("CS-1: `cepa mutate` exits 0", r.returncode == 0,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    doc = result(repo)
    check("CS-1: the result file exists", doc is not None)
    if doc is None:
        return
    lines = {m["line"] for m in doc["mutants"]}
    check("CS-1: at least one break per changed line, none elsewhere",
          lines == {3, 5}, states(doc))
    check("CS-1: every break has every field",
          all(tuple(m) == FIELDS for m in doc["mutants"]),
          [tuple(m) for m in doc["mutants"]])
    check("CS-1: ids are M1, M2...",
          [m["id"] for m in doc["mutants"]]
          == [f"M{i + 1}" for i in range(len(doc["mutants"]))])
    check("CS-1: every break is killed",
          doc["mutants"] and all(m["state"] == "killed" for m in doc["mutants"]),
          states(doc))
    first = doc["mutants"][0]
    check("CS-1: file, operator, texts, tests, seconds, limit of a break",
          (first["file"], first["operator"], first["original"], first["mutated"],
           first["tests"], first["limit_seconds"])
          == ("lib/x.py", "negate-condition", "if a > b:", "if not (a > b):",
              ["tests/test_x.py"], 30)
          and isinstance(first["seconds"], float), first)
    check("CS-1: header of the result",
          (doc["schema_version"], doc["card"], doc["queue"], doc["base_commit"],
           doc["head_commit"]) == (1, "IT-1", "q", base_id, head_id), doc)
    body, _, last = (repo / "docs/proof/IT-1.mutants.yaml").read_bytes().rpartition(
        b"digest: ")
    digest = "sha256:" + hashlib.sha256(body).hexdigest()
    check("CS-11: the last line is the digest of the text above it",
          body.endswith(b"\n") and last == digest.encode() + b"\n", last)
    check("CS-11: the digest is in the document", doc.get("digest") == digest, doc)
    n = len(doc["mutants"])
    check("CS-1: summary counts",
          doc["summary"] == {"total": n, "killed": n, "survived": 0, "timeout": 0,
                             "not_mutated": 0},
          doc["summary"])
    check("CS-1: the human output gives the counts",
          f"{n} break(s): {n} killed, 0 survived, 0 timeout" in r.stdout, r.stdout)
    check("CS-8: with every changed line broken, the output says none is left",
          "0 line(s) not mutated" in r.stdout.splitlines(), r.stdout)
    check("real tree: only the result file is new",
          git(repo, "status", "--porcelain", "--untracked-files=all").split()
          == ["??", ".claude/queues/q/queue.yaml", "??",
              "docs/proof/IT-1.mutants.yaml"],
          git(repo, "status", "--porcelain", "--untracked-files=all"))
    check("real tree: same commit, same content, worktree gone",
          git(repo, "rev-parse", "HEAD").strip() == head_id
          and (repo / "lib" / "x.py").read_text() == X_HEAD
          and git(repo, "worktree", "list").count("\n") == 1)
    # The result of the last run is not "uncommitted work".
    r = run(repo, "--json")
    check("rerun with the result on disk exits 0, --json prints the document",
          r.returncode == 0 and json.loads(r.stdout or "{}").get("card") == "IT-1",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    check("CS-11: --json gives the digest of the file it wrote",
          json.loads(r.stdout or "{}").get("digest") == result(repo).get("digest")
          is not None, r.stdout)


def guard(repo, head_commit):
    """The real proof guard over a `proven` proof of IT-1 that cites the mutation."""
    proof = ("schema_version: 2\ncard: IT-1\nverdict: proven\n"
             f"head_commit: {head_commit}\n"
             "levels:\n  l3_load_bearing:\n"
             "    technique: mechanical+perturbation\n"
             "    perturbation:\n      status: pass\n      results: []\n")
    payload = {"tool_name": "Write", "cwd": str(repo), "tool_input": {
        "file_path": str(repo / "docs/proof/IT-1.yaml"), "content": proof}}
    return subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload),
                          capture_output=True, text=True, timeout=60)


def test_cs11(tmp):
    """The writer and the guard agree on the digest and on the head."""
    head = {"lib/x.py": X_HEAD.replace("return total", "return total  # ção"),
            "tests/test_x.py": X_TEST}
    repo, _, head_id = make_repo(tmp, X_REPO[0], head)
    r = run(repo)
    path = repo / "docs" / "proof" / "IT-1.mutants.yaml"
    written = path.read_text(encoding="utf-8") if r.returncode == 0 else ""
    check("CS-11: the run wrote a result with non-ASCII text, all killed",
          "ção" in written and result(repo)["summary"]["killed"]
          == result(repo)["summary"]["total"] > 0, f"rc={r.returncode} {r.stderr!r}")
    r = guard(repo, head_id[:7])
    check("CS-11: the guard accepts the file as written",
          r.returncode == 0 and not r.stderr, f"rc={r.returncode} {r.stderr!r}")
    path.write_text(written.replace("ção", "çao", 1), encoding="utf-8")
    r = guard(repo, head_id[:7])
    check("CS-11: one character edited is refused",
          r.returncode == 2 and "`digest`" in r.stderr, f"rc={r.returncode} {r.stderr!r}")
    path.write_text(written, encoding="utf-8")
    later = commit(repo, {"README.md": "y\n"}, "later")
    r = guard(repo, later)
    check("CS-11: a proof of a newer head is refused",
          r.returncode == 2 and "head_commit" in r.stderr and later in r.stderr,
          f"rc={r.returncode} {r.stderr!r}")


CS2_BASE = """seen = []
def f(a, b):
    total = 1
    if a < b:
        seen.append(a)
    return None
"""
CS2_HEAD = """seen = []
def f(a, b):
    total = 1
    if a > b:
        seen.append(a)
    return total
"""
# Pins the condition through `seen`; never looks at what `f` returns.
CS2_TEST = script("import x\n"
                  "x.f(3, 1)\nx.f(1, 3)\nx.f(2, 2)\nassert x.seen == [3]")


def test_cs2(tmp):
    repo, _, _ = make_repo(
        tmp, {"lib/x.py": CS2_BASE},
        {"lib/x.py": CS2_HEAD, "tests/test_x.py": CS2_TEST,
         "tests/test_x_more.py": script("import x\nx.f(3, 1)")})
    r = run(repo)
    doc = result(repo)
    check("CS-2: exit 0 with a survivor", r.returncode == 0 and doc,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    if not doc:
        return
    survived = [m for m in doc["mutants"] if m["state"] == "survived"]
    check("CS-2: only the break of `return total` survives",
          [(m["line"], m["operator"], m["original"], m["mutated"])
           for m in survived]
          == [(6, "return-none", "return total", "return None")], states(doc))
    rest = [m for m in doc["mutants"] if m not in survived]
    check("CS-2: every other break is killed",
          rest and all(m["state"] == "killed" for m in rest), states(doc))
    n = len(doc["mutants"])
    check("CS-2: the summary has survived: 1",
          doc["summary"] == {"total": n, "killed": n - 1, "survived": 1,
                             "timeout": 0, "not_mutated": 0}, doc["summary"])
    check("CS-2: the human output gives the counts",
          f"{n} break(s): {n - 1} killed, 1 survived, 0 timeout" in r.stdout,
          r.stdout)
    if len(survived) != 1:
        return
    m = survived[0]
    check("CS-2: survived means every tied test ran and passed",
          m["tests"] == ["tests/test_x.py", "tests/test_x_more.py"], m["tests"])
    check("CS-2: the human output names the survivor",
          f"  {m['id']} survived lib/x.py:6 return-none: return None"
          in r.stdout.splitlines(), r.stdout)

    # The same source, with an assertion on the returned value.
    repo, _, _ = make_repo(
        tmp, {"lib/x.py": CS2_BASE},
        {"lib/x.py": CS2_HEAD,
         "tests/test_x.py": CS2_TEST.replace("x.f(3, 1)\n",
                                             "assert x.f(3, 1) == 1\n")},
        name="asserted")
    r = run(repo)
    doc = result(repo)
    check("CS-2: with the assertion nothing survives",
          r.returncode == 0 and doc and doc["summary"]["survived"] == 0
          and (6, "return-none", "killed") in states(doc),
          f"rc={r.returncode} err={r.stderr!r} "
          f"states={doc and states(doc)}")


CS3_TOP = """def before(a, b, log):
    if a == b:
        log.append("before")
    return a


def mixed(a, b, log):
    low = a < 10
    if a > b:
        log.append("hi")
    both = a and low
    either = a or b
    log.append(
        either)
    log.append(both)
    return either


def partly(a, b, log):
    log.append((a > 9,
        a < b,
        0))
    if (a == 1 or
            b == 2 or
            a == 3):
        pass
    note = """ + '"""' + """one
two
three""" + '"""' + """
    text = """ + '"""' + """four
five
six""" + '"""' + """
    if (a is b and
            a >= 4):
        pass
    return (a > 8,
            b > 1)


"""
CS3_FULL = """def full(a, b, log):
    log.append(
        a != b)
    if (a <= 5 and
            b in log):
        pass
    note = """ + '"""' + """seven
eight""" + '"""' + """
    return (note,
            a)


"""
CS3_BOTTOM = """def after(a, b, log):
    if a not in b:
        log.append(a is not None)
    return True
"""
CS3_HEAD = CS3_TOP + CS3_FULL + CS3_BOTTOM
# The lines the head commit rewrites, as they were before; `full` did not exist.
CS3_OLD = {
    "    if a > b:": "    if a > log:",
    '        log.append("hi")': '        log.append("yo")',
    "    either = a or b": "    either = b",
    "    log.append(": "    print(",
    "        either)": "        b)",
    "    return either": "    return b",
    "    log.append((a > 9,": "    log.extend((a > 9,",
    "    if (a == 1 or": "    if (b == 1 or",
    "            a == 3):": "            b == 3):",
    '    note = """one': '    note = """uno',
    'six"""': 'seis"""',
    "            a >= 4):": "            a >= 5):",
    "    return (a > 8,": "    return (b > 8,",
}
CS3_BASE = "".join(CS3_OLD.get(line, line) + "\n"
                   for line in (CS3_TOP + CS3_BOTTOM).splitlines())
CS3_SMALL = "def h(a):\n    return a > 1\n"
CS3_OPERATORS = {"negate-condition", "swap-comparison", "swap-boolean-operator",
                 "return-none", "drop-call", "swap-constant"}


def test_cs3(tmp):
    head_lines = CS3_HEAD.splitlines()
    # The diff, worked out here and not by the command under test.
    matcher = difflib.SequenceMatcher(None, CS3_BASE.splitlines(), head_lines,
                                      autojunk=False)
    changed = {n + 1 for tag, _, _, j1, j2 in matcher.get_opcodes()
               if tag != "equal" for n in range(j1, j2)}

    def ln(text, after="def before"):
        start = next(i for i, l in enumerate(head_lines) if l.startswith(after))
        return head_lines.index(text, start) + 1

    base = {"lib/calc.py": CS3_BASE,
            "tests/support/helper.py": "def h(a):\n    return a > 0\n",
            "tests/test_helper.py": "x = 1\n",
            "lib/twin.py": "def h(a):\n    return a > 0\n",
            "tests/test_twin.py": "x = 1\n"}
    head = {"lib/calc.py": CS3_HEAD, "lib/twin.py": CS3_SMALL,
            "tests/support/helper.py": CS3_SMALL,
            "tests/test_calc.py": "def ok(a):\n    return a > 0\nassert ok(1)\n"}
    repo, _, _ = make_repo(tmp, base, head)
    # More breaks than the cap: these cases are about which lines can be broken.
    r = run(repo, "--max", "1000")
    doc = result(repo)
    check("CS-3: exit 0", r.returncode == 0 and doc, f"err={r.stderr!r}")
    # The same head with every line new: what there is to leave out.
    control, _, _ = make_repo(tmp, {"lib/calc.py": "x = 0\n"},
                              {"lib/calc.py": CS3_HEAD,
                               "tests/test_calc.py": "x = 1\n"}, name="control")
    r = run(control, "--max", "1000")
    every = result(control)
    check("CS-3: control exits 0", r.returncode == 0 and every, f"err={r.stderr!r}")
    if not doc or not every:
        return

    calc = [m for m in doc["mutants"] if m["file"] == "lib/calc.py"]

    def ops(line, mutants=calc):
        return sorted(m["operator"] for m in mutants if m["line"] == line)

    check("CS-3: the operators are the six of the closed list, each one present",
          {m["operator"] for m in doc["mutants"]} == CS3_OPERATORS,
          sorted({m["operator"] for m in doc["mutants"]}))
    check("CS-3: no file of tests/ has a break, the changed test and helper "
          "included", {m["file"] for m in doc["mutants"]}
          == {"lib/calc.py", "lib/twin.py"},
          sorted({m["file"] for m in doc["mutants"]}))

    outside = []
    for m in calc:
        span = range(m["line"], m["line"] + m["original"].count("\n") + 1)
        source = "\n".join(head_lines[span.start - 1:span.stop - 1]).strip()
        if source != m["original"] or not set(span) <= changed:
            outside.append((m["line"], m["operator"], m["original"]))
    check("CS-3: every line of every break is a line of the diff",
          calc and not outside, outside)

    untouched = [ln("    if a == b:"), ln('        log.append("before")'),
                 ln("    return a"), ln("    low = a < 10"),
                 ln("    both = a and low"), ln("    log.append(both)"),
                 ln("    if a not in b:"), ln("        log.append(a is not None)"),
                 ln("    return True")]
    check("CS-3: breakable lines before, between and after the changed ones "
          "stay whole",
          all(n not in changed and ops(n, every["mutants"]) and not ops(n)
              for n in untouched),
          [(n, ops(n, every["mutants"]), ops(n)) for n in untouched])

    both_ops = ["swap-comparison", "swap-constant"]
    partly = [
        ("call", "    log.append((a > 9,", "drop-call", both_ops),
        ("condition", "    if (a == 1 or", "negate-condition",
         ["swap-boolean-operator", *both_ops]),
        ("string", '    note = """one', "swap-constant", []),
        ("return", "    return (a > 8,", "return-none", both_ops),
    ]
    for label, text, whole, inner in partly:
        n = ln(text)
        check(f"CS-3: a {label} changed only in part has no whole break, and "
              "keeps the inner ones",
              n in changed and whole in ops(n, every["mutants"])
              and ops(n) == inner, (ops(n, every["mutants"]), ops(n)))
    check("CS-3: the changed last line of a condition keeps its breaks",
          ops(ln("            a == 3):")) == both_ops
          and ops(ln("            a >= 4):")) == both_ops,
          (ops(ln("            a == 3):")), ops(ln("            a >= 4):"))))
    for label, text in [("string", '    text = """four'),
                        ("condition", "    if (a is b and")]:
        n = ln(text)
        check(f"CS-3: a {label} with only its last line changed has no break "
              "on its first",
              n not in changed and ops(n, every["mutants"]) and not ops(n), ops(n))

    for label, text, after, whole in [
            ("call between unchanged lines", "    log.append(", "def mixed",
             "drop-call"),
            ("call", "    log.append(", "def full", "drop-call"),
            ("condition", "    if (a <= 5 and", "def full", "negate-condition"),
            ("string", '    note = """seven', "def full", "swap-constant"),
            ("return", "    return (note,", "def full", "return-none")]:
        n = ln(text, after)
        check(f"CS-3: a {label} changed in every line has its whole break",
              whole in ops(n), ops(n))


def test_cs3_lines(tmp):
    """Only the lines git counts as added or changed, whatever the bytes of the
    file or the user's git settings."""
    def case(name, base, head, expected, config=(), env=None):
        repo, _, _ = make_repo(
            tmp, {"lib/x.py": base, "tests/test_x.py": "x = 0\n"},
            {"lib/x.py": head, "tests/test_x.py": "x = 1\n"}, name=name)
        for key, value in config:
            git(repo, "config", key, value)
        r = run(repo, env=env)
        doc = result(repo)
        got = sorted((m["line"], m["mutated"])
                     for m in (doc or {}).get("mutants", []))
        check(f"CS-3: {name}: breaks on the changed lines and on no other",
              r.returncode == 0 and got == expected, f"{got} err={r.stderr!r}")

    # A lone `\r` ends a line for Python, not for git.
    old = "# c\r# d\ndef f(a):\n    x = a > 1\n    y = a > 1\n    return x\n"
    case("lone-cr", old, old.replace("y = a > 1", "y = a > 2"),
         [(4, "y = a > 3"), (4, "y = a >= 2")])

    # Content that reads as a hunk header once `\r` is taken for a line end.
    old = "def f(a):\n    x = a > 1\n    return x\n"
    case("forged-header", old, old.replace(
        "    return x\n", '    s = """\r@@ -1 +2 @@\n"""\n    return x\n'),
        [(3, 's = ""')])

    old = "def f(a):\n    x = a > 1\n    y = a > 1\n    z = a > 1\n"
    new = old.replace("x = a > 1", "x = a > 2").replace("z = a > 1", "z = a > 2")
    both = [(2, "x = a > 3"), (2, "x = a >= 2"), (4, "z = a > 3"),
            (4, "z = a >= 2")]
    case("inter-hunk-context", old, new, both,
         config=[("diff.interHunkContext", "5")])
    case("diff-opts-in-the-environment", old, new, both,
         env={"GIT_DIFF_OPTS": "--unified=3"})

    # The removed line, which the diff shows, is not UTF-8; the head is.
    case("non-utf8-removed-line",
         b"def f(a):\n    x = a > 1  # \xe9\n    return x\n",
         "def f(a):\n    x = a > 2\n    return x\n",
         [(2, "x = a > 3"), (2, "x = a >= 2")])


def test_cs3_moved(tmp):
    """Renames are not detected: a file moved without edits counts as new."""
    repo, _, _ = make_repo(
        tmp, {"lib/a.py": "def h(a):\n    x = a > 1\n    return x\n"},
        {"tests/test_b.py": "import os\n"})
    git(repo, "mv", "lib/a.py", "lib/b.py")
    git(repo, "commit", "-qm", "moved")
    r = run(repo)
    got = sorted((m["file"], m["line"], m["mutated"])
                 for m in (result(repo) or {}).get("mutants", []))
    check("CS-3: a moved file has the breaks of all its lines",
          r.returncode == 0 and got == [("lib/b.py", 2, "x = a > 2"),
                                        ("lib/b.py", 2, "x = a >= 1"),
                                        ("lib/b.py", 3, "return None")],
          f"{got} err={r.stderr!r}")


CHECKOUT_BASE = "def f(a):\n    x = a > 1\n    y = a > 1\n    return x\n"
CHECKOUT_HEAD = CHECKOUT_BASE.replace("y = a > 1", "y = a > 2")
CHECKOUT_BREAKS = [(3, "y = a > 3"), (3, "y = a >= 2")]


def breaks_in(repo, path):
    return sorted((m["line"], m["mutated"])
                  for m in (result(repo) or {}).get("mutants", [])
                  if m["file"] == path)


def test_cs3_smudge(tmp):
    """A checkout that rewrites a file would number its lines apart from the
    diff: that file gets no break, the others keep theirs."""
    repo, _, _ = make_repo(
        tmp, {"lib/x.py": CHECKOUT_BASE, "lib/y.py": CHECKOUT_BASE},
        {"lib/x.py": CHECKOUT_HEAD, "lib/y.py": CHECKOUT_HEAD,
         "tests/test_x.py": "x = 1\n", "tests/test_y.py": "x = 1\n"})
    put(repo, {".git/info/attributes": "lib/x.py filter=pad\n"})
    git(repo, "config", "filter.pad.smudge", "echo '# pad'; cat")
    r = run(repo)
    check("CS-3: smudge: exit 0", r.returncode == 0, f"err={r.stderr!r}")
    check("CS-3: smudge: no break in the rewritten file",
          result(repo) is not None and breaks_in(repo, "lib/x.py") == [],
          breaks_in(repo, "lib/x.py"))
    check("CS-3: smudge: a warning names the file, and only that one",
          "lib/x.py: the checkout differs from the commit" in r.stderr
          and "lib/y.py" not in r.stderr, f"err={r.stderr!r}")
    check("CS-3: smudge: the untouched file is still broken",
          breaks_in(repo, "lib/y.py") == CHECKOUT_BREAKS,
          breaks_in(repo, "lib/y.py"))


def test_cs3_smudge_warns(tmp):
    """The warning does not depend on what the rewritten bytes hold: no changed
    line left among them, or no Python at all."""
    untied = {"lib/z.py": CHECKOUT_BASE}
    for name, smudge in [("shifted", "echo; cat"),
                         ("broken", "cat >/dev/null; echo '('")]:
        repo, _, _ = make_repo(
            tmp, {"lib/x.py": "b = 1\n", **untied},
            {"lib/x.py": "b = 2\n", "tests/test_x.py": "x = 1\n",
             "lib/z.py": CHECKOUT_HEAD}, name=name)
        put(repo, {".git/info/attributes": "lib/x.py filter=odd\n"})
        git(repo, "config", "filter.odd.smudge", smudge)
        r = run(repo)
        check(f"CS-3: smudge {name}: exit 0, no break in the rewritten file",
              r.returncode == 0 and result(repo) is not None
              and breaks_in(repo, "lib/x.py") == [], f"err={r.stderr!r}")
        check(f"CS-3: smudge {name}: one warning, the filter one, and no other",
              r.stderr.count("lib/x.py") == 1
              and "lib/x.py: the checkout differs from the commit" in r.stderr
              and "not parsable" not in r.stderr, f"err={r.stderr!r}")
        check(f"CS-3: smudge {name}: no warning on an unfiltered, untied file",
              "lib/z.py" not in r.stderr, f"err={r.stderr!r}")


def test_cs3_line_endings(tmp):
    """A checkout that differs from the commit in `\\r\\n` alone is broken."""
    # The test file is red unless the file it runs against has `\r\n`.
    probe = ("import os\n"
             "p = os.path.join(os.path.dirname(__file__), '..', 'lib', 'x.py')\n"
             "assert b'\\r\\n' in open(p, 'rb').read()\n")

    def crlf(text):
        return text.replace("\n", "\r\n")

    for name, config, attributes, convert in [
            ("eol=crlf", (), "lib/x.py text eol=crlf\n", str),
            ("autocrlf", [("core.autocrlf", "true")], "", str),
            ("committed-crlf", (), "", crlf)]:
        repo, _, _ = make_repo(
            tmp, {"lib/x.py": convert(CHECKOUT_BASE)},
            {"lib/x.py": convert(CHECKOUT_HEAD), "tests/test_x.py": probe},
            name=name)
        put(repo, {".git/info/attributes": attributes})
        for key, value in config:
            git(repo, "config", key, value)
        r = run(repo)
        check(f"CS-3: {name}: breaks on the changed line only, no warning",
              r.returncode == 0 and breaks_in(repo, "lib/x.py") == CHECKOUT_BREAKS
              and "no break" not in r.stderr,
              f"{breaks_in(repo, 'lib/x.py')} err={r.stderr!r}")


def test_cs3_no_diff_attribute(tmp):
    """A `.py` marked `binary` or `-diff` is broken like any other."""
    for name, attribute in [("minus-diff", "-diff"), ("binary", "binary")]:
        repo, _, _ = make_repo(
            tmp, {".gitattributes": f"*.py {attribute}\n",
                  "lib/x.py": CHECKOUT_BASE},
            {"lib/x.py": CHECKOUT_HEAD, "tests/test_x.py": "x = 1\n"}, name=name)
        r = run(repo)
        check(f"CS-3: {name}: breaks on the changed line",
              r.returncode == 0 and breaks_in(repo, "lib/x.py") == CHECKOUT_BREAKS,
              f"{breaks_in(repo, 'lib/x.py')} err={r.stderr!r}")


def test_cs3_unreadable_diff(tmp):
    """git failing, hanging or missing when asked for the lines refuses."""
    real = shutil.which("git")

    def shim(name, body, word="-U0"):
        folder = tmp / name
        put(folder, {"git": f'#!/bin/sh\ncase " $* " in *" {word} "*) ' + body
                            + f';; esac\nexec "{real}" "$@"\n'})
        (folder / "git").chmod(0o755)
        return f"{folder}{os.pathsep}{os.environ['PATH']}"

    blob, _, _ = make_repo(tmp, *X_REPO, name="blob")
    r = run(blob, env={"PATH": shim("no-blob", "echo boom >&2; exit 9",
                                    "cat-file blob")})
    refused("CS-3: git failing on the committed content", blob, r,
            "cannot read the committed content of lib/x.py: boom", 2)

    repo, base, head = make_repo(tmp, *X_REPO)
    # The message holds a byte that is not UTF-8.
    r = run(repo, env={"PATH": shim("fails", "printf 'boom \\351\\n' >&2; exit 9")})
    refused("CS-3: git failing on the diff", repo, r,
            "cannot read the diff of lib/x.py: boom \ufffd", 2)

    mod = load_mutate()
    mod.DIFF_LIMIT = 0.5
    before = os.environ["PATH"]
    for label, path, needle in [
            ("hanging", shim("hangs", "exec sleep 5"), "timed out"),
            ("missing", str(tmp / "nothing"), "No such file")]:
        os.environ["PATH"] = path
        try:
            got = stopped(lambda: mod.changed_lines(repo, base, head, "lib/x.py"))
        finally:
            os.environ["PATH"] = before
        check(f"CS-3: git {label} on the diff refuses",
              got and got[0] == 2 and needle in got[1], got)


OPS = """def cmp(a, b, s, n):
    r = [a == b, a != b, a < b, a <= b, a > b, a >= b]
    r += [a is b, a is not b, a in s, a not in s, a < b < n]
    r += [a and b or n]
    r += [True, False, 5, "hi", '', b"z", f"v{a}"]
    r += [x for x in s if x]
    while not a:
        break
    print(a)
    y = (1 if a else
         2)
    if (a  # a == comment with or
            ==
            b):
        pass
    if not (a or
            b):
        pass
    return a, b
    return None
    return
    if(a):
        pass

async def h(a: "int", *, b: "str" = None) -> "int":
    '''docstring'''
    await a()
    x = [1e400, 1e17, 2.5, 3j, b"", None]
    match a:
        case {1: _, 2: _}:
            pass
    f'v{a:>4}'
"""


def test_operators(tmp):
    repo, _, _ = make_repo(
        tmp, {"lib/ops.py": "x = 0\n"},
        {"lib/ops.py": OPS,
         "tests/test_ops.py": "import os\n"})  # asserts nothing: all survive
    r = run(repo)
    doc = result(repo)
    check("operators: exit 0", r.returncode == 0 and doc, f"err={r.stderr!r}")
    if not doc:
        return

    def of(op, line):
        return [m["mutated"] for m in doc["mutants"]
                if m["operator"] == op and m["line"] == line]

    def has(op, line, *texts):
        got = of(op, line)
        check(f"operators: {op} at line {line}",
              all(any(t in g for g in got) for t in texts) and len(got) == len(texts),
              got)

    has("swap-comparison", 2, "[a != b, a != b,", "a == b, a == b,",
        "a != b, a <= b,", "a < b, a < b,", "a <= b, a >= b,", "a > b, a > b]")
    has("swap-comparison", 3, "a is not b, a is not b", "a is b, a is b,",
        "a not in s, a not in s", "a in s, a in s,", "a <= b < n", "a < b <= n")
    has("swap-boolean-operator", 4, "a or b or n", "a and b and n")
    has("swap-constant", 5, "[False, False,", "[True, True,", "False, 6,",
        '5, "", \'\'', '"hi", "x", b', "'', b\"\", f\"v{a}\"")
    has("negate-condition", 6, "if not (x)]")
    has("negate-condition", 7, "while (a):")
    has("drop-call", 9, "pass")
    has("negate-condition", 10, "not (a)")
    has("negate-condition", 12, "if (not (a  # a == comment with or")
    has("swap-comparison", 13, "!=")
    has("negate-condition", 16, "if (a or\n            b):")
    has("swap-boolean-operator", 16, "and")
    has("return-none", 19, "return None")
    check("operators: no return-none on `return None` or a bare `return`",
          not of("return-none", 20) and not of("return-none", 21))
    has("negate-condition", 22, "if(not (a)):")
    has("drop-call", 27, "pass")
    has("swap-constant", 28, "3.5", "1+3j", 'b"x"')
    check("operators: docstrings and annotations are not constants to swap",
          not of("swap-constant", 25) and not of("swap-constant", 26), states(doc))
    check("operators: a break that does not compile is not listed",
          not any("{2: _, 2: _}" in m["mutated"] for m in doc["mutants"])
          and len(of("swap-constant", 30)) == 1, of("swap-constant", 30))
    check("operators: the pieces of an f-string are not constants to swap",
          not of("swap-constant", 32), of("swap-constant", 32))
    check("operators: only the closed list",
          {m["operator"] for m in doc["mutants"]}
          <= {"negate-condition", "swap-comparison", "swap-boolean-operator",
              "return-none", "drop-call", "swap-constant"})
    check("survived: a break no test notices is `survived`, and counted",
          all(m["state"] == "survived" for m in doc["mutants"])
          and doc["summary"]["survived"] == len(doc["mutants"])
          and doc["summary"]["killed"] == 0, doc["summary"])
    check("survived: the human output names it",
          "M1 survived lib/ops.py:2 swap-comparison" in r.stdout, r.stdout)


def test_tied_tests(tmp):
    flag = "def g():\n    return 1\n"
    old = "def g():\n    return 0\n"
    head = {
        "lib/a-b.py": flag,
        "lib/lone.py": flag,
        "lib/notes.txt": "x = 1\n",
        # Valid, breakable Python: only the suffix keeps it from being broken.
        "lib/run.sh": flag,
        "bin/tool": "#!/usr/bin/env python3\n" + flag,
        # Valid Python too, with a constant to swap: only the shebang keeps
        # it from being broken.
        "bin/sh-tool": "#!/bin/sh\nx=1\n",
        "tests/helper.py": flag,
        "tests/test_a_b_edges.py": script("assert os.path.exists(__file__)"),
        "tests/test_a_bc.py": script("assert True"),
        "tests/test_tool.py": script("assert True"),
        "tests/test_other.py": script("assert True"),
        "tests/test_a_b_real.py": "# real-claude check\nraise SystemExit(1)\n",
    }
    base = {"lib/a-b.py": old, "lib/lone.py": old,
            "bin/tool": "#!/usr/bin/env python3\n" + old,
            "bin/sh-tool": "#!/bin/sh\nx=0\n", "lib/run.sh": old}
    repo, _, _ = make_repo(tmp, base, head)
    # test_a_b.py is older than the item: tied by name alone.
    repo2, _, _ = make_repo(
        tmp, {"lib/a-b.py": old, "tests/test_a_b.py": script("assert True")},
        {"lib/a-b.py": flag}, name="byname")
    r = run(repo2)
    doc = result(repo2)
    check("tied: a `-` in the file name reads as `_`",
          r.returncode == 0 and doc and doc["mutants"]
          and doc["mutants"][0]["tests"] == ["tests/test_a_b.py"],
          f"doc={doc} err={r.stderr!r}")

    # A changed test file is tied to every file: without it `lone.py` has none.
    r = run(repo)
    doc = result(repo)
    check("tied: exit 0", r.returncode == 0 and doc, f"err={r.stderr!r}")
    if doc:
        by_file = {m["file"]: m["tests"] for m in doc["mutants"]}
        check("tied: python files and python scripts are broken; shell, tests/ "
              "are not", set(by_file) == {"lib/a-b.py", "lib/lone.py", "bin/tool"},
              by_file)
        changed = {"tests/test_a_b_edges.py", "tests/test_a_bc.py",
                   "tests/test_tool.py", "tests/test_other.py"}
        check("tied: the item's test files are tied, the real-claude one is not",
              set(by_file.get("lib/lone.py", [])) <= changed, by_file)

    repo3, _, _ = make_repo(
        tmp, {"lib/lone.py": old, "lib/a-b.py": old, "lib/h.py": old,
              "tests/test_a_b_edges.py": script("assert os.path.exists(__file__)"),
              "tests/test_a_bc.py": script("raise SystemExit(1)")},
        {"lib/lone.py": flag, "lib/a-b.py": flag}, name="suffix")
    r = run(repo3)
    doc = result(repo3)
    check("tied: test_<stem>_*.py matches, test_<stem>x.py does not, a file "
          "with no tied test yields no break",
          r.returncode == 0 and doc
          and {(m["file"], tuple(m["tests"])) for m in doc["mutants"]}
          == {("lib/a-b.py", ("tests/test_a_b_edges.py",))},
          f"doc={doc} err={r.stderr!r}")


def test_symlinked_source(tmp):
    outside = tmp / "outside.py"
    outside.write_text("x = 1\n")
    repo, _, _ = make_repo(tmp, {"tests/test_l.py": "import os\n"},
                           {"lib/keep.md": "x\n"})
    os.symlink(outside, repo / "lib" / "l.py")
    git(repo, "add", "lib/l.py")
    git(repo, "commit", "-qm", "link")
    r = run(repo)
    doc = result(repo)
    check("a symlinked .py is never written through",
          r.returncode == 0 and doc and doc["mutants"] == []
          and outside.read_text() == "x = 1\n",
          f"doc={doc} err={r.stderr!r}")


def test_bytes_and_lines(tmp):
    """`ast` counts columns in UTF-8 bytes; BOM and CRLF are kept; the path of a
    removed file is left alone."""
    head = ('\ufeffdef g():\r\n'
            '    return "é é é" == "é é é" and 1 < 2\r\n')
    body = ("from x import g\n"
            "raw = open(sys.path[0] + '/x.py', 'rb').read()\n"
            "assert raw.startswith(b'\\xef\\xbb\\xbf') and b'\\r\\n' in raw\n"
            "assert g() is True")
    repo, _, _ = make_repo(tmp, {"lib/gone.py": "x = 1\n"}, {
        "tests/test_x.py": script(body)})
    (repo / "lib" / "x.py").write_bytes(head.encode("utf-8"))
    git(repo, "rm", "-q", "lib/gone.py")
    git(repo, "add", "lib/x.py")
    git(repo, "commit", "-qm", "bytes")
    r = run(repo)
    doc = result(repo)
    got = sorted(m["mutated"] for m in (doc or {}).get("mutants", []))
    check("bytes: a comparison after accented text is edited in place",
          r.returncode == 0 and 'return "é é é" != "é é é" and 1 < 2' in got
          and 'return "é é é" == "é é é" and 1 <= 2' in got
          and 'return "é é é" == "é é é" or 1 < 2' in got
          and 'return "é é é" == "é é é" and 2 < 2' in got,
          f"{got} err={r.stderr!r}")

    repo, _, _ = make_repo(tmp, {}, {"tests/test_x.py": script(
        "raw = open(os.path.join(os.path.dirname(__file__), '..', 'lib', 'x.py'),"
        " 'rb').read()\n"
        "assert raw.startswith(b'\\xef\\xbb\\xbf') and b'\\r\\n' in raw")},
        name="kept")
    put(repo, {"lib/x.py": ""})
    (repo / "lib" / "x.py").write_bytes(head.encode("utf-8"))
    git(repo, "add", "lib/x.py")
    git(repo, "commit", "-qm", "bom")
    r = run(repo)
    doc = result(repo)
    check("bytes: the broken file keeps its BOM and CRLF",
          r.returncode == 0 and doc and doc["mutants"]
          and {m["state"] for m in doc["mutants"]} == {"survived"},
          f"doc={doc} err={r.stderr!r}")


def test_between_breaks(tmp):
    old, new = "def g():\n    return 0\n", "def g():\n    return 1\n"
    repo, _, _ = make_repo(tmp, {
        "lib/a.py": old, "lib/b.py": old,
        "tests/test_a.py": script("from a import g\nassert g() == 1"),
        "tests/test_a_x.py": script("assert True"),
        # Looks at `a` only: it fails if the break of `a` is still on disk.
        "tests/test_b.py": script("from a import g\nassert g() == 1")},
        {"lib/a.py": new, "lib/b.py": new})
    r = run(repo)
    doc = result(repo)
    got = [(m["file"], m["state"], m["tests"]) for m in (doc or {}).get("mutants", [])]
    check("a break stops at the first failing test",
          r.returncode == 0 and got and all(
              g == ("lib/a.py", "killed", ["tests/test_a.py"])
              for g in got if g[0] == "lib/a.py"), f"{got} err={r.stderr!r}")
    check("each file is restored before the next break",
          [g[1] for g in got if g[0] == "lib/b.py"] == ["survived", "survived"], got)


def test_unparsable(tmp):
    repo, _, _ = make_repo(tmp, {}, {"lib/bad.py": "def (:\n",
                                     "tests/test_bad.py": "import os\n"})
    r = run(repo)
    check("a file that does not parse is skipped and said so",
          r.returncode == 0 and "lib/bad.py: not parsable" in r.stderr
          and result(repo)["mutants"] == [], f"rc={r.returncode} err={r.stderr!r}")

    # The accent sits on an unchanged line, which the diff never shows.
    repo, _, _ = make_repo(tmp, {}, {"tests/test_bad.py": "import os\n"},
                           name="latin")
    bad = repo / "lib" / "bad.py"
    bad.parent.mkdir()
    for value, extra in ((b"0", {}), (b"1", {"claim": True})):
        bad.write_bytes(b"# coding: latin-1\n# \xe9\nx = " + value + b"\n")
        git(repo, "add", "lib/bad.py")
        git(repo, "commit", "-qm", "latin")
        if not extra:
            queue = repo / ".claude" / "queues" / "q" / "queue.yaml"
            plan = yaml.safe_load(queue.read_text())
            plan["items"][0]["claimed_by"]["base_commit"] = git(
                repo, "rev-parse", "HEAD").strip()
            queue.write_text(yaml.safe_dump(plan))
    put(repo, {"tests/test_bad.py": "import sys\n"})
    git(repo, "commit", "-qam", "test")
    r = run(repo)
    check("a file that is not UTF-8 is skipped and said so",
          r.returncode == 0 and "lib/bad.py: not parsable" in r.stderr
          and result(repo)["mutants"] == [], f"rc={r.returncode} err={r.stderr!r}")


def test_environment_and_families(tmp):
    session = ("CEPA_RUN", "CLAUDECODE", "CLAUDE_SESSION_ID", "CEPA_UNTIL_RUN")
    body = ("from x import g\n"
            f"assert not [v for v in {session!r} if v in os.environ]\n"
            "assert os.environ['PYTHONDONTWRITEBYTECODE'] == '1'\n"
            "assert os.environ['CEPA_TELEMETRY_DIR'] != os.environ.get('OUTER')\n"
            "assert g() == 1")
    repo, _, _ = make_repo(tmp, {"lib/x.py": "def g():\n    return 0\n"},
                           {"lib/x.py": "def g():\n    return 1\n",
                            "tests/test_x.py": script(body)})
    env = {v: "1" for v in session}
    env.update(CEPA_TELEMETRY_DIR="/x/ledger", OUTER="/x/ledger",
               PYTHONDONTWRITEBYTECODE="")
    r = run(repo, env=env)
    check("test env: session variables removed, no bytecode, own ledger",
          r.returncode == 0 and states(result(repo))[0][2] == "killed",
          f"rc={r.returncode} err={r.stderr!r}")

    head = "def g():\n    return 1\n"
    head_path = ("import os, sys\n"
                 "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
                 "from x import g\n")
    families = {
        "bare test functions": head_path + "def test_g():\n    assert g() == 1\n",
        "import pytest with a __main__ guard":
            head_path + "import pytest\ndef test_g():\n    assert g() == 1\n"
            "if __name__ == '__main__':\n    pass\n",
        "from pytest import": head_path + "from pytest import approx\n"
            "def test_g():\n    assert g() == approx(1)\n"
            "if __name__ == '__main__':\n    pass\n",
        "Test class": head_path + "class TestG:\n    def test_g(self):\n"
            "        assert g() == 1\n",
        "TestCase class": head_path + "import unittest\n"
            "class Case(unittest.TestCase):\n    def test_g(self):\n"
            "        self.assertEqual(g(), 1)\n",
        "plain top-level asserts": head_path + "assert g() == 1\n",
        # pytest would pass this one: its check only counts in `__main__`.
        "soft check in a def test_ with a __main__ block":
            head_path + "bad = []\ndef test_a():\n    if g() != 1:\n"
            "        bad.append(1)\n"
            "if __name__ == '__main__':\n    test_a()\n    sys.exit(len(bad))\n",
    }
    for i, (label, text) in enumerate(families.items()):
        repo, _, _ = make_repo(tmp, {"lib/x.py": "def g():\n    return 0\n"},
                               {"lib/x.py": head, "tests/test_x.py": text},
                               name=f"fam{i}")
        r = run(repo)
        doc = result(repo)
        check(f"family: {label} really runs",
              r.returncode == 0 and doc
              and {m["state"] for m in doc["mutants"]} == {"killed"},
              f"doc={doc} err={r.stderr!r}")

    venv = tmp / "venv"
    subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(venv)],
                   check=True)
    repo, _, _ = make_repo(tmp, {"lib/x.py": "def g():\n    return 0\n"},
                           {"lib/x.py": head,
                            "tests/test_x.py": families["bare test functions"]},
                           name="nopytest")
    r = run(repo, python=str(venv / "bin" / "python3"))
    refused("pytest missing", repo, r, "pytest is not installed", 3)


def test_baseline_red(tmp):
    repo, _, _ = make_repo(tmp, {"lib/x.py": X_BASE},
                           {"lib/x.py": X_HEAD,
                            "tests/test_x.py": script("raise SystemExit('boom-xyz')")})
    r = run(repo)
    refused("baseline-red", repo, r, "baseline-red", 1)
    check("baseline-red: shows the end of the test output", "boom-xyz" in r.stderr,
          r.stderr)


def fake_common(tmp, name, isolate_body):
    """A copy of `common/` whose `cepa-isolate` is `isolate_body` (sh)."""
    root = tmp / name / "common"
    for sub in ("bin", "hooks", "_vendor"):
        shutil.copytree(REPO / "common" / sub, root / sub,
                        ignore=shutil.ignore_patterns("__pycache__"))
    real = root / "bin" / "cepa-isolate"
    real.rename(root / "bin" / "real-isolate")
    real.write_text("#!/bin/sh\n" + isolate_body)
    real.chmod(0o755)
    return root / "bin" / "cepa-mutate"


def test_isolate(tmp):
    log = tmp / "calls.log"
    binary = fake_common(tmp, "record", f'echo "$*" >> "{log}"\n'
                         'exec "$(dirname "$0")/real-isolate" "$@"\n')
    repo, _, _ = make_repo(tmp, *X_REPO)
    r = run(repo, binary=binary)
    doc = result(repo)
    calls = [l for l in (log.read_text().splitlines() if log.exists() else [])
             if l.endswith("tests/test_x.py")]
    check("isolate: the baseline, every break and every re-check run under `cepa isolate`",
          r.returncode == 0 and doc
          and len(calls) == 1 + len(doc["mutants"]) + doc["summary"]["killed"]
          and all(c.startswith("-- ") for c in calls), f"{calls} err={r.stderr!r}")

    for code in (126, 127, 71):
        repo, _, _ = make_repo(tmp, *X_REPO, name=f"refuse{code}")
        binary = fake_common(tmp, f"no{code}", f"echo why-{code} >&2\nexit {code}\n")
        r = run(repo, binary=binary)
        refused(f"isolate exits {code}", repo, r, "cepa isolate", 3)
        check(f"isolate exits {code}: its reason is shown", f"why-{code}" in r.stderr,
              r.stderr)

    repo, _, _ = make_repo(tmp, *X_REPO, name="laterun")
    binary = fake_common(tmp, "late", 'case "$*" in *tests/*) '
                         'echo "✗ cepa isolate: cannot run it" >&2; exit 126;; esac\n'
                         'exec "$(dirname "$0")/real-isolate" "$@"\n')
    r = run(repo, binary=binary)
    refused("isolate refuses a later run", repo, r, "cepa isolate", 3)


def test_isolate_unavailable(tmp):
    """No `cepa isolate` that can be started is a refusal, not a traceback."""
    def not_executable(wrapper):
        wrapper.chmod(0o644)

    def no_interpreter(wrapper):
        wrapper.write_text("#!/nonexistent/interpreter\n")

    cases = (("gone", Path.unlink, "No such file"),
             ("not executable", not_executable, "Permission denied"),
             ("no interpreter", no_interpreter, "No such file"),
             # It passes the probe and cannot be started again.
             ("lost after the probe", None, "Permission denied"))
    for i, (label, damage, reason) in enumerate(cases):
        label = f"isolate {label}"
        repo, _, _ = make_repo(tmp, *X_REPO, name=f"repo{i}")
        binary = fake_common(tmp, f"copy{i}",
                             'chmod 644 "$0"\n'
                             'exec "$(dirname "$0")/real-isolate" "$@"\n')
        if damage:
            damage(binary.parent / "cepa-isolate")
        r = run(repo, binary=binary)
        refused(label, repo, r, "cepa isolate", 3)
        check(f"{label}: the refusal is the command's own, with the OS reason",
              r.stderr.startswith("✗ cepa mutate:") and reason in r.stderr
              and "Traceback" not in r.stderr, f"err={r.stderr!r}")


def test_cs5(tmp):
    """Every test runs under `cepa isolate`, and without it the command refuses."""
    runs = tmp / "runs.log"
    calls = tmp / "calls.log"

    def lines(log):
        return log.read_text().splitlines() if log.exists() else []

    # Each tied test notes, at every execution, whether it is under the wrapper.
    def note(name):
        return (f"with open({str(runs)!r}, 'a') as log:\n"
                f"    log.write('{name} ' + os.environ.get('UNDER', 'no') + '\\n')\n")

    tied = {"tests/test_x.py": script("from x import f\nassert f(1, 3) == 1"),
            "tests/test_x_more.py": script("from x import f\nassert f(3, 1) == 2")}
    tied = {t: "import os\n" + note(t) + text for t, text in tied.items()}
    with_pytest = importlib.util.find_spec("pytest") is not None
    if with_pytest:
        t = "tests/test_x_pytest.py"
        tied[t] = ("import os, sys\n"
                   "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
                   + note(t) + "from x import f\n"
                   "def test_f():\n    assert f(2, 2) == 1\n")
    else:
        print("  skip  CS-5, a pytest-run tied test: no pytest")
    binary = fake_common(tmp, "record", f'echo "$*" >> "{calls}"\n'
                         'UNDER=yes exec "$(dirname "$0")/real-isolate" "$@"\n')
    repo, _, _ = make_repo(tmp, {"lib/x.py": X_BASE},
                           dict({"lib/x.py": X_HEAD}, **tied))
    r = run(repo, binary=binary, launcher=True)
    doc = result(repo)
    check("CS-5: with `cepa isolate` the run succeeds, with killed breaks",
          r.returncode == 0 and doc and doc["summary"]["killed"],
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    if not doc:
        return
    # What the result file says ran: baseline, each break, each re-check.
    expected = sorted(tied)
    for m in doc["mutants"]:
        expected += m["tests"] + (m["tests"][-1:] if m["state"] == "killed" else [])
    recorded = [c.split()[-1] for c in lines(calls) if c.split()[-1] in tied]
    check("CS-5: every test run of the result is in the record of `cepa isolate`",
          recorded == expected, f"recorded={recorded} expected={expected}")
    executed = [l.split() for l in lines(runs)]
    check("CS-5: every execution of a test was under `cepa isolate`",
          [t for t, _ in executed] == expected
          and {under for _, under in executed} == {"yes"}, executed)
    if with_pytest:
        check("CS-5: pytest is probed and run through `cepa isolate`",
              any(c.endswith("-m pytest --version") for c in lines(calls))
              and any(c.endswith("-m pytest -q tests/test_x_pytest.py")
                      for c in lines(calls)), lines(calls))

    runs.unlink()
    repo, _, _ = make_repo(tmp, {"lib/x.py": X_BASE},
                           dict({"lib/x.py": X_HEAD}, **tied), name="refusing")
    binary = fake_common(tmp, "refuse", "exit 71\n")
    r = run(repo, binary=binary, launcher=True)
    refused("CS-5, `cepa isolate` refuses", repo, r, "cepa isolate", 3)
    check("CS-5, `cepa isolate` refuses: no test ran", lines(runs) == [], lines(runs))


def test_cs6(tmp):
    """Tied tests that are red on unbroken code stop the command before any break."""
    runs = tmp / "runs.log"

    def executed():
        done = runs.read_text().split() if runs.exists() else []
        runs.unlink(missing_ok=True)
        return done

    # Each tied test notes every execution in a file outside the tree.
    def tied(name, assertion):
        return (f"import os\nwith open({str(runs)!r}, 'a') as log:\n"
                f"    log.write('{name}\\n')\n"
                + script("from x import f\n" + assertion))

    def repo_with(name, tests):
        repo, _, _ = make_repo(tmp, {"lib/x.py": X_BASE},
                               dict({"lib/x.py": X_HEAD}, **tests), name=name)
        with (repo / ".git" / "info" / "exclude").open("a") as f:
            f.write(".claude/queues/q/\n")
        return repo

    def status(repo):
        return git(repo, "status", "--porcelain", "--untracked-files=all")

    def stopped_red(label, repo, r, red, ran):
        refused(label, repo, r, "baseline-red", 1)
        check(f"{label}: stderr names {red}", f"baseline-red: {red} " in r.stderr,
              r.stderr)
        got = executed()
        check(f"{label}: no break ran, each test once up to the red one",
              got == ran, got)
        check(f"{label}: the repo stays clean", status(repo) == "", status(repo))

    x, more = "tests/test_x.py", "tests/test_x_more.py"
    red = {x: tied(x, "assert f(1, 3) == 99")}
    green = {x: tied(x, "assert f(1, 3) == 1")}
    repo = repo_with("red", red)
    stopped_red("CS-6", repo, run(repo, launcher=True), x, [x])
    r = run(repo, "--json", launcher=True)
    stopped_red("CS-6, --json", repo, r, x, [x])
    check("CS-6, --json: no result document on stdout", r.stdout == "", r.stdout)

    # Contrast: only the test changes, and the same repo gets its result.
    commit(repo, green, "green")
    r = run(repo, launcher=True)
    doc = result(repo)
    check("CS-6: with the test green the run succeeds and writes the result",
          r.returncode == 0 and doc and doc["summary"]["total"],
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    executed()

    # The result of that run is on disk when the test turns red again.
    own = repo / "docs" / "proof" / "IT-1.mutants.yaml"
    before = own.read_bytes() if own.is_file() else None
    commit(repo, red, "red again")
    r = run(repo, launcher=True)
    check("CS-6, earlier result: still exit 1, baseline-red",
          r.returncode == 1 and "baseline-red" in r.stderr,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    check("CS-6, earlier result: the file is left byte for byte",
          before is not None and own.is_file() and own.read_bytes() == before)

    executed()
    repo = repo_with("second", dict(green, **{more: tied(more, "assert f(3, 1) == 99")}))
    stopped_red("CS-6, second tied test red", repo, run(repo, launcher=True),
                more, [x, more])

    if importlib.util.find_spec("pytest") is None:
        print("  skip  CS-6, a red pytest-run tied test: no pytest")
        return
    t = "tests/test_x_pytest.py"
    text = ("import os, sys\n"
            "sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'lib'))\n"
            f"with open({str(runs)!r}, 'a') as log:\n    log.write('{t}\\n')\n"
            "from x import f\ndef test_f():\n    assert f(2, 2) == 99\n")
    repo = repo_with("pytest", dict(green, **{t: text}))
    stopped_red("CS-6, red pytest test", repo, run(repo, launcher=True), t, [x, t])


def test_cs7(tmp):
    """A break that runs past the limit is `timeout`, never `killed`."""
    # `f(True)` loops forever when the condition of `f` is inverted; `g` is an
    # ordinary break, really killed.
    def lib(condition, otherwise, g):
        return (f"def f(flag):\n    if {condition}:\n        return 1\n"
                f"    {otherwise}\n\n\ndef g():\n    return {g}\n")

    tests = script("from x import f, g\nassert f(True) == 1\nassert g() == 1")

    def repo_with(name, otherwise, test=tests):
        repo, _, _ = make_repo(
            tmp, {"lib/x.py": lib("flag is True", otherwise, 0)},
            {"lib/x.py": lib("flag", otherwise, 1), "tests/test_x.py": test},
            name=name)
        return repo

    def of(doc):
        return {m["line"]: m for m in doc["mutants"]}

    loop = "while True:\n        pass"
    # One break of `f` (line 2) and two of the `return` of `g` (line 9).
    apart = {"total": 3, "killed": 2, "survived": 0, "timeout": 1,
             "not_mutated": 0}

    # The real constant: 3x this baseline is far below 30 s.
    repo = repo_with("floor", loop)
    r = run(repo, launcher=True)
    doc = result(repo)
    check("CS-7: a timeout break leaves the exit code 0",
          r.returncode == 0 and doc,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    if not doc:
        return
    looping = of(doc)[2]
    others = [m for m in doc["mutants"] if m["line"] != 2]
    check("CS-7: the looping break is `timeout` with the 30 s limit it ran to",
          (looping["state"], looping["limit_seconds"]) == ("timeout", 30)
          and 29 < looping["seconds"] < 45, looping)
    check("CS-7: the other breaks of the same run are `killed`",
          [(m["line"], m["state"]) for m in others] == [(9, "killed")] * 2, others)
    check("CS-7: the summary of the file does not add the timeout to `killed`",
          doc["summary"] == apart, doc["summary"])
    check("CS-7: the human counts keep the two apart",
          "3 break(s): 2 killed, 0 survived, 1 timeout" in r.stdout, r.stdout)
    check("CS-7: the human output names the timeout break and no killed one",
          f"  {looping['id']} timeout lib/x.py:2 {looping['operator']}: "
          f"{looping['mutated']}\n" in r.stdout
          and not any(f"  {m['id']} " in r.stdout for m in others), r.stdout)

    # A copy whose floor is 3 s instead of 30, to keep the runs below short.
    binary = fake_common(tmp, "short", 'exec "$(dirname "$0")/real-isolate" "$@"\n')
    text = binary.read_text()
    assert "MIN_LIMIT = 30 " in text
    binary.write_text(text.replace("MIN_LIMIT = 30 ", "MIN_LIMIT = 3 "))

    r = run(repo, "--json", binary=binary, launcher=True)
    printed = json.loads(r.stdout) if r.returncode == 0 else {}
    check("CS-7, --json: `timeout` with the limit, not added to `killed`",
          printed.get("summary") == apart
          and (of(printed)[2]["state"], of(printed)[2]["limit_seconds"])
          == ("timeout", 3), f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")

    # Contrast: the same code and test, with a return where the loop was.
    repo = repo_with("noloop", "return 2")
    r = run(repo, binary=binary, launcher=True)
    doc = result(repo)
    check("CS-7: with no loop to enter, the same break is `killed`, no `timeout`",
          r.returncode == 0 and doc and of(doc)[2]["state"] == "killed"
          and doc["summary"]["timeout"] == 0,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")

    # The other side of "the larger of": the unbroken test takes 2 s, so 3x the
    # baseline is over the floor. The break loops before reaching the sleep.
    slow = script("import time\nfrom x import f, g\nassert f(True) == 1\n"
                  "time.sleep(2)")
    repo = repo_with("baseline", loop, slow)
    r = run(repo, binary=binary, launcher=True)
    doc = result(repo)
    m = of(doc)[2] if doc else {}
    check("CS-7: 3x the baseline over the floor is the limit of the break",
          r.returncode == 0 and m and m["state"] == "timeout"
          and 6 <= m["limit_seconds"] <= 12,
          f"rc={r.returncode} m={m} err={r.stderr!r}")
    check("CS-7: the break is cut at that limit, not at the floor",
          bool(m) and m["limit_seconds"] - 1 < m["seconds"]
          < m["limit_seconds"] + 10, m)


def entries_of(doc):
    return [(e["file"], e["line"], e["reason"])
            for e in (doc or {}).get("not_mutated", [])]


def test_cs8(tmp):
    """Every changed line the command does not break is listed with the reason."""
    x = ("def f(a, b):\n"
         "    total = a\n"
         "    if a > b:\n"
         "        total = a - b\n"
         "    return total\n")
    # The test of `x` is older than the item: a test the item changed would be
    # tied to `w.py` too.
    repo, _, _ = make_repo(
        tmp,
        {"tests/test_x.py": script("from x import f\n"
                                   "assert f(3, 1) == 2\nassert f(1, 3) == 1")},
        {"lib/x.py": x, "lib/w.py": "def g():\n    return 1\n",
         "hooks/y.sh": "#!/bin/sh\n# greet\necho hi\n",
         "agents/z.md": "# Z\n\nDo it.\n"})
    expected = ([("agents/z.md", n, "unsupported-language") for n in (1, 3)]
                + [("hooks/y.sh", n, "unsupported-language") for n in (1, 2, 3)]
                + [("lib/w.py", n, "no-test") for n in (1, 2)]
                + [("lib/x.py", n, "no-operator") for n in (1, 2, 4)])
    r = run(repo, launcher=True)
    doc = result(repo)
    check("CS-8: exit 0", r.returncode == 0 and doc,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
    if not doc:
        return
    check("CS-8: the file lists each line not broken, with its reason, in diff order",
          entries_of(doc) == expected, entries_of(doc))
    check("CS-8: an entry is file, line, reason",
          all(tuple(e) == ("file", "line", "reason")
              for e in doc.get("not_mutated", [])), doc.get("not_mutated"))
    broken = {(m["file"], m["line"]) for m in doc["mutants"]}
    check("CS-8: the breakable lines are broken and not listed",
          broken == {("lib/x.py", 3), ("lib/x.py", 5)}
          and not broken & {(f, n) for f, n, _ in entries_of(doc)}, broken)
    check("CS-8: the summary counts them",
          doc["summary"].get("not_mutated") == 10, doc["summary"])
    lines = r.stdout.splitlines()
    check("CS-8: the human output says the count and lists the lines",
          lines[lines.index("10 line(s) not mutated:") + 1:-1]
          == ["  agents/z.md:1 unsupported-language",
              "  agents/z.md:3 unsupported-language",
              "  hooks/y.sh:1-3 unsupported-language",
              "  lib/w.py:1-2 no-test",
              "  lib/x.py:1-2 no-operator",
              "  lib/x.py:4 no-operator"]
          if "10 line(s) not mutated:" in lines else False, r.stdout)
    r = run(repo, "--json", launcher=True)
    printed = json.loads(r.stdout) if r.returncode == 0 else {}
    check("CS-8, --json: one entry per line, and the count",
          entries_of(printed) == expected
          and printed["summary"].get("not_mutated") == 10,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")


def test_cs8_left_out(tmp):
    """What has no behaviour to break gets no entry."""
    py = ("# head\n"                  # 1 comment
          "\n"                        # 2 blank
          "def f():\n"                # 3
          "    # indented\n"          # 4 comment
          "  \t\n"                    # 5 blank
          "    s = \"\"\"\n"            # 6
          "# inside a string\n"       # 7 text of the string, not a comment
          "\"\"\"\n"                    # 8
          "    # a\r    # b\n"        # 9 two comments, one line for git
          "    # c\r    y = s\n"      # 10 code after a lone `\r`
          "    z = y  # trailing\n")  # 11
    repo, _, _ = make_repo(
        tmp, {"lib/gone.py": "x = 1\n", "lib/gone.sh": "echo\n"},
        {"lib/a.py": py, "tests/helper.py": "x = 1\n",
         "tests/data.txt": "x\n", "lib/blob.bin": b"a\0b\nc\n",
         "lib/bom.py": b"\xef\xbb\xbf# head\nx = 1\n",
         "docs/proof/IT-0.mutants.yaml": "x: 1\n"})
    os.symlink("a.py", repo / "lib" / "link.py")
    os.symlink("a.py", repo / "lib" / "link.sh")
    git(repo, "rm", "-q", "lib/gone.py", "lib/gone.sh")
    git(repo, "add", "lib/link.py", "lib/link.sh")
    git(repo, "commit", "-qm", "more")
    r = run(repo)
    got = entries_of(result(repo))
    check("CS-8: no entry for blank or comment-only Python lines, tests/, "
          "deleted, symlink, binary, or a result of this command",
          r.returncode == 0
          and got == ([("lib/a.py", n, "no-test") for n in (3, 6, 7, 8, 10, 11)]
                      + [("lib/bom.py", 2, "no-test")]),
          f"{got} err={r.stderr!r}")


def test_cs8_warned(tmp):
    """A file that gets a warning instead of breaks still lists its lines."""
    code = "# c\n\nx = 1\n"
    repo, _, _ = make_repo(
        tmp, {}, {"lib/bad.py": "# c\n\ndef (:\n", "lib/x.py": code,
                  "lib/latin.py": b"# coding: latin-1\nx = '\xe9'\n",
                  # Sources `tokenize` cannot read, one per way it fails.
                  "lib/dedent.py": "if 1:\n        a = 1\n    b = 2\n",
                  "lib/open.py": 'if 1:\n    # c\n    s = """\n',
                  "lib/rot13.py": "# coding: rot13\n# c\nx = 1\n",
                  "lib/undef.py": "# coding: undefined\n# c\nx = 1\n",
                  "tests/test_x.py": "x = 1\n"})
    put(repo, {".git/info/attributes": "lib/x.py filter=pad\n"})
    git(repo, "config", "filter.pad.smudge", "echo '# pad'; cat")
    r = run(repo)
    got = entries_of(result(repo))
    check("CS-8: not-parsable and checkout-differs list the changed lines",
          r.returncode == 0
          and got == [("lib/bad.py", 3, "not-parsable"),
                      *[("lib/dedent.py", n, "not-parsable") for n in (1, 2, 3)],
                      ("lib/latin.py", 2, "not-parsable"),
                      ("lib/open.py", 1, "not-parsable"),
                      ("lib/open.py", 3, "not-parsable"),
                      ("lib/rot13.py", 3, "not-parsable"),
                      ("lib/undef.py", 3, "not-parsable"),
                      ("lib/x.py", 3, "checkout-differs")],
          f"{got} err={r.stderr!r}")
    check("CS-8: the warnings stay on stderr",
          "lib/bad.py: not parsable" in r.stderr
          and "lib/latin.py: not parsable" in r.stderr
          and "lib/x.py: the checkout differs from the commit" in r.stderr,
          r.stderr)


def test_cs8_spanned(tmp):
    """A line inside the code a break replaces counts as broken."""
    head = ("def f(a, b):\n"
            "    if (a or\n"
            "            b):\n"
            "        return 1\n")
    repo, _, _ = make_repo(tmp, {}, {"lib/x.py": head,
                                     "tests/test_x.py": "x = 1\n"})
    r = run(repo)
    got = entries_of(result(repo))
    check("CS-8: the second line of a broken condition is not listed",
          r.returncode == 0 and got == [("lib/x.py", 1, "no-operator")],
          f"{got} err={r.stderr!r}")


def test_cs8_runs(tmp):
    """A range of the human output never goes from one file into the next."""
    repo, _, _ = make_repo(tmp, {"lib/b.sh": "echo 1\necho 2\n"},
                           {"lib/a.sh": "echo 1\necho 2\n",
                            "lib/b.sh": "echo 1\necho 2\necho 3\n"})
    r = run(repo, launcher=True)
    printed = [line for line in r.stdout.splitlines() if "unsupported" in line]
    check("CS-8: consecutive line numbers of two files are two ranges",
          r.returncode == 0
          and printed == ["  lib/a.sh:1-2 unsupported-language",
                          "  lib/b.sh:3 unsupported-language"],
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")


def test_cs8_comments(tmp):
    """A comment alone is left out wherever it is; a `#` inside a string is
    text of the string, and its line is listed."""
    files = {
        # Without its blank line this valid file would not tokenize.
        "lib/blank.py": ('if 1:\n        b = 1; b \\\n\nif b:\n'
                         '    s = """\n# text\n"""\n'),
        "lib/bytes.py": 's = b"""\n# text\n"""\n',
        "lib/crlf.py": b"# c\r\nx = 1\r\n# d\r\r\n",
        "lib/fstr.py": 's = f"""{1}\n# text\n"""\n',
        "lib/joined.py": 's = (\n    "a"\n    # why\n    "b"\n)\n',
        "lib/latin.py": b"# coding: latin-1\n# \xe9\nx = '\xe9'\n",
        "lib/tail.py": 's = """\n# text"""  # why\n',
        "lib/trail.py": "# c  \nx = 1\n",
    }
    repo, _, _ = make_repo(tmp, {}, files)
    r = run(repo)
    got = entries_of(result(repo))
    for name, lines, reason in (
            ("blank", (1, 2, 4, 5, 6, 7), "no-test"),
            ("bytes", (1, 2, 3), "no-test"),
            ("crlf", (2,), "no-test"),
            ("fstr", (1, 2, 3), "no-test"),
            ("joined", (1, 2, 4, 5), "no-test"),
            ("latin", (3,), "not-parsable"),
            ("tail", (1, 2), "no-test"),
            ("trail", (2,), "no-test")):
        path = f"lib/{name}.py"
        mine = [e for e in got if e[0] == path]
        check(f"CS-8: comment lines of {path}",
              r.returncode == 0 and mine == [(path, n, reason) for n in lines],
              f"{mine} err={r.stderr!r}")


# Sixty lines, one break each (the constant).
SIXTY = "".join(f"a{n} = 0\n" for n in range(1, 61))


def cut_lines(doc, reason="over-cap", path="lib/x.py"):
    return [n for f, n, why in entries_of(doc) if (f, why) == (path, reason)]


def test_cs9(tmp):
    """At most 40 breaks (`--max N`), on the first lines in diff order."""
    repo, _, _ = make_repo(tmp, {}, {"lib/x.py": SIXTY,
                                     "tests/test_x.py": "import os\n"})
    for args, cap in (((), 40), (("--max", "10"), 10)):
        label = f"CS-9, cap {cap}"
        r = run(repo, *args, launcher=True)
        doc = result(repo)
        check(f"{label}: exit 0", r.returncode == 0 and doc,
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr!r}")
        if not doc:
            return
        check(f"{label}: one break on each of the first {cap} lines, in diff order",
              [(m["id"], m["line"]) for m in doc["mutants"]]
              == [(f"M{n}", n) for n in range(1, cap + 1)], states(doc))
        check(f"{label}: the other lines are `over-cap`",
              entries_of(doc) == [("lib/x.py", n, "over-cap")
                                  for n in range(cap + 1, 61)], entries_of(doc))
        check(f"{label}: the summary and `max`",
              (doc["summary"]["total"], doc["summary"]["not_mutated"], doc.get("max"))
              == (cap, 60 - cap, cap), (doc["summary"], doc.get("max")))
        check(f"{label}: the human output shows the run",
              f"  lib/x.py:{cap + 1}-60 over-cap" in r.stdout.splitlines(), r.stdout)


def test_cs9_spread(tmp):
    """No line gets a second break while another line that has one has none."""
    # Three candidates per `if`: condition, comparison, constant.
    head = "a = 0\n" + "if a == 1:\n    pass\n" * 3
    repo, _, _ = make_repo(tmp, {"lib/x.py": "a = 0\n"},
                           {"lib/x.py": head, "tests/test_x.py": "import os\n"})
    r = run(repo, "--max", "5")
    doc = result(repo)
    got = [(m["line"], m["operator"]) for m in (doc or {}).get("mutants", [])]
    check("CS-9, spread: every line once, then the earliest lines again, in file "
          "order", r.returncode == 0 and got == [
              (2, "negate-condition"), (2, "swap-comparison"),
              (4, "negate-condition"), (4, "swap-comparison"),
              (6, "negate-condition")], f"{got} err={r.stderr!r}")
    check("CS-9, spread: a line with a break is not `over-cap`",
          entries_of(doc) == [("lib/x.py", n, "no-operator") for n in (3, 5, 7)],
          entries_of(doc))


def test_cs9_files(tmp):
    """The cap is one for the item, and a file it empties runs no test."""
    # The tests are older than the item, so each is tied by name alone.
    repo, _, _ = make_repo(
        tmp, {"tests/test_a.py": "import os\n",
              "tests/test_b.py": "raise SystemExit(1)\n"},
        {"lib/a.py": "x = 0\ny = 0\nz = 0\n",
         "lib/b.py": "u = 0\npass\nv = 0\n"})
    r = run(repo, "--max", "3")
    doc = result(repo)
    check("CS-9, two files: the test of the file left with no break does not run",
          r.returncode == 0 and doc, f"rc={r.returncode} err={r.stderr!r}")
    if doc:
        check("CS-9, two files: the breaks are of the first file",
              [(m["file"], m["line"]) for m in doc["mutants"]]
              == [("lib/a.py", n) for n in (1, 2, 3)], states(doc))
        check("CS-9, two files: the second is `over-cap`, `no-operator` stays, "
              "all in line order",
              entries_of(doc) == [("lib/b.py", 1, "over-cap"),
                                  ("lib/b.py", 2, "no-operator"),
                                  ("lib/b.py", 3, "over-cap")], entries_of(doc))

    # A line of the second file comes before a second break in the first.
    repo, _, _ = make_repo(
        tmp, {"tests/test_a.py": "import os\n", "tests/test_b.py": "import os\n"},
        {"lib/a.py": "x = 1 == 2\ny = 0\n", "lib/b.py": "u = 0\n"}, name="across")
    r = run(repo, "--max", "3")
    doc = result(repo)
    got = [(m["file"], m["line"]) for m in (doc or {}).get("mutants", [])]
    check("CS-9, two files: every line of both before any line again",
          r.returncode == 0
          and got == [("lib/a.py", 1), ("lib/a.py", 2), ("lib/b.py", 1)]
          and entries_of(doc) == [], f"{got} {entries_of(doc)} err={r.stderr!r}")

    # Diff order between a file cut by the cap and one listed before the cut.
    repo, _, _ = make_repo(
        tmp, {"tests/test_a.py": "import os\n"},
        {"lib/a.py": "x = 0\ny = 0\n", "lib/c.sh": "echo\n"}, name="order")
    r = run(repo, "--max", "1")
    got = entries_of(result(repo))
    check("CS-9: `not_mutated` keeps the order of the diff",
          r.returncode == 0 and got == [("lib/a.py", 2, "over-cap"),
                                        ("lib/c.sh", 1, "unsupported-language")],
          f"{got} err={r.stderr!r}")


def test_cs9_multiline(tmp):
    """Each code line of a break the cap left out is `over-cap`."""
    head = ("def f(a):\n"
            "    x = 1\n"
            "    return (\n"
            "        a,\n"
            "        # why\n"
            "\n"
            "        a)\n")
    repo, _, _ = make_repo(tmp, {}, {"lib/x.py": head,
                                     "tests/test_x.py": "import os\n"})
    r = run(repo, "--max", "1")
    doc = result(repo)
    check("CS-9, multi-line: its code lines are `over-cap`",
          r.returncode == 0 and cut_lines(doc) == [3, 4, 7]
          and cut_lines(doc, "no-operator") == [1],
          f"{entries_of(doc)} err={r.stderr!r}")
    r = run(repo, "--max", "2")
    doc = result(repo)
    check("CS-9, cap not reached: every break, nothing `over-cap`",
          r.returncode == 0 and doc
          and [(m["line"], m["operator"]) for m in doc["mutants"]]
          == [(2, "swap-constant"), (3, "return-none")]
          and cut_lines(doc) == [] and doc.get("max") == 2,
          f"{entries_of(doc)} err={r.stderr!r}")


def test_cs9_bad_max(tmp):
    repo, _, _ = make_repo(tmp, *X_REPO)
    for value in ("0", "-1", "x"):
        refused(f"CS-9, --max {value}", repo, run(repo, "--max", value),
                "--max", 2)


# The tree a test script runs in.
HERE_ = "root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))\n"
G0, G1 = "def g():\n    return 0\n", "def g():\n    return 1\n"


def test_leftovers(tmp):
    """A test that leaves files behind must not make the next run fail."""
    leave = (HERE_ +
             "open(os.path.join(root, 'marker'), 'x')\n"
             "open(os.path.join(root, 'ignored.log'), 'x')\n"
             "os.mkdir(os.path.join(root, 'nested'))\n"
             "os.system('git init -q ' + os.path.join(root, 'nested'))\n")
    repo, _, _ = make_repo(
        tmp, {"lib/a.py": G0, ".gitignore": "*.log\n"},
        {"lib/a.py": G1 + "\n\ndef h():\n    return 2\n",
         "tests/test_a.py": script(leave),
         "tests/test_a_x.py": script(leave + "from a import g\nassert g() == 1")})
    r = run(repo)
    doc = result(repo)
    got = [(m["line"], m["state"], m["tests"]) for m in (doc or {}).get("mutants", [])]
    both = ["tests/test_a.py", "tests/test_a_x.py"]
    check("leftovers: what nothing asserts survives; the break stays in place "
          "while cleaning between two test files",
          r.returncode == 0 and got
          and {g[1] for g in got if g[0] == 2} == {"killed"}
          and {g[1] for g in got if g[0] == 6} == {"survived"}
          and all(g[2] == both for g in got), f"{got} err={r.stderr!r}")


def victim_repo(path):
    """A repo with uncommitted work that a stray reset or clean would destroy."""
    path.mkdir()
    git(path, "init", "-q")
    git(path, "config", "user.email", "t@t")
    git(path, "config", "user.name", "t")
    commit(path, {"kept.txt": "committed\n"}, "victim")
    put(path, {"kept.txt": "uncommitted\n", "untracked.txt": "x\n"})


def intact(path):
    return ((path / "kept.txt").is_file()
            and (path / "kept.txt").read_text() == "uncommitted\n"
            and (path / "untracked.txt").is_file())


def test_cleaning_stays_in_the_throwaway(tmp):
    # The throwaway sits inside another repo, and a test deletes its `.git`.
    victim = tmp / "victim"
    victim_repo(victim)
    body = (HERE_ +
            "assert os.path.isfile(os.path.join(root, '.git'))\n"
            "os.remove(os.path.join(root, '.git'))\n"
            "from x import g\nassert g() == 1")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1, "tests/test_x.py": script(body)})
    r = run(repo, env={"TMPDIR": str(victim)})
    doc = result(repo)
    check("cleaning: a deleted `.git` is put back, the repo above is not touched",
          r.returncode == 0 and doc
          and {m["state"] for m in doc["mutants"]} == {"killed"} and intact(victim),
          f"rc={r.returncode} err={r.stderr!r}")

    # A test points the throwaway's own git config at another directory.
    other = tmp / "other"
    victim_repo(other)
    body = (HERE_ +
            "os.system('git -C %s config extensions.worktreeConfig true' % root)\n"
            f"os.system('git -C %s config --worktree core.worktree {other}' % root)\n")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1, "tests/test_x.py": script(body)},
                           name="config")
    r = run(repo)
    check("cleaning: a work tree set in the git config is not followed",
          r.returncode == 0 and intact(other) and not (other / "lib").exists(),
          f"rc={r.returncode} err={r.stderr!r} {sorted(os.listdir(other))}")

    # A test checks a branch out in the throwaway: the reset must not move it.
    body = (HERE_ + "os.system('git -C %s checkout -q side' % root)\n")
    repo, base_id, _ = make_repo(tmp, {"lib/x.py": G0},
                                 {"lib/x.py": G1, "tests/test_x.py": script(body)},
                                 name="branch")
    git(repo, "branch", "side", base_id)
    r = run(repo)
    check("cleaning: a branch checked out by a test does not move",
          r.returncode == 0
          and git(repo, "rev-parse", "side").strip() == base_id,
          f"rc={r.returncode} side={git(repo, 'rev-parse', 'side')} {r.stderr!r}")

    # A test swaps the throwaway for a link to the session's tree.
    real = tmp / "swap"
    body = (HERE_ + "os.rename(root, root + '.old')\n"
            f"os.symlink({str(real)!r}, root)\n")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0, ".gitignore": "*.log\n"},
                           {"lib/x.py": G1, "tests/test_x.py": script(body),
                            "tests/test_x_2.py": script("assert True")},
                           name="swap")
    put(repo, {"keep.log": "x\n"})
    r = run(repo)
    refused("throwaway swapped for a link", repo, r, "cannot clean", 3)
    check("throwaway swapped for a link: the session's tree is untouched",
          (repo / "keep.log").is_file() and (repo / "lib" / "x.py").read_text() == G1)

    # What cannot be removed stops the command.
    body = (HERE_ + "d = os.path.join(root, 'locked')\nos.mkdir(d)\n"
            "open(os.path.join(d, 'f'), 'w').close()\nos.chmod(d, 0o500)\n")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1, "tests/test_x.py": script(body)},
                           name="locked")
    scratch = tmp / "scratch"
    scratch.mkdir()
    r = run(repo, env={"TMPDIR": str(scratch)})
    refused("cleaning fails", repo, r, "cannot clean", 3)
    check("cleaning fails: the locked folder is removed all the same",
          list(scratch.iterdir()) == [], list(scratch.iterdir()))


def load_mutate():
    loader = importlib.machinery.SourceFileLoader("cepa_mutate_mod", str(BIN))
    mod = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("cepa_mutate_mod", loader))
    loader.exec_module(mod)
    return mod


def throwaway(tmp, name):
    """A tree with its git dir apart, as `clean` receives them, with no worktree."""
    wt, gitdir = tmp / name, tmp / f"{name}.git"
    subprocess.run(["git", "init", "-q", f"--separate-git-dir={gitdir}", str(wt)],
                   check=True)
    git(wt, "config", "user.email", "t@t")
    git(wt, "config", "user.name", "t")
    head = commit(wt, {"kept.txt": "committed\n"}, "base")
    put(wt, {"kept.txt": "changed\n", "untracked.txt": "x\n"})
    return wt, gitdir, head


def cleaned(mod, wt, gitdir, head):
    """What stopped `clean`, or None when the tree is back to `head`."""
    try:
        mod.clean(wt, str(gitdir), head)
    except mod.Stop as e:
        return str(e)
    if ((wt / "kept.txt").read_text() != "committed\n"
            or (wt / "untracked.txt").exists()):
        return "the tree is not back to HEAD"
    return None


def test_clean_ignores_outside_settings(tmp):
    """`clean` called directly: an exported GIT_* or a repo setting would
    already act on `worktree add`, before the command ever cleans."""
    mod = load_mutate()

    wt, gitdir, head = throwaway(tmp, "env")
    index = tmp / "exported-index"
    before = os.environ.get("GIT_INDEX_FILE")
    os.environ["GIT_INDEX_FILE"] = str(index)
    try:
        why = cleaned(mod, wt, gitdir, head)
    finally:
        if before is None:
            del os.environ["GIT_INDEX_FILE"]
        else:
            os.environ["GIT_INDEX_FILE"] = before
    check("clean: an exported GIT_INDEX_FILE is not used",
          why is None and not index.exists(), f"{why} index={index.exists()}")

    wt, gitdir, head = throwaway(tmp, "hook")
    ran = tmp / "hook-ran"
    hook = gitdir / "hooks" / "post-index-change"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    hook.chmod(0o755)
    why = cleaned(mod, wt, gitdir, head)
    check("clean: no git hook runs", why is None and not ran.exists(),
          f"{why} ran={ran.exists()}")

    # A hook configured after the command started, as a tied test may do.
    wt, gitdir, head = throwaway(tmp, "config-hook")
    ran = tmp / "config-hook-ran"
    git(wt, "config", "hook.late.event", "post-index-change")
    git(wt, "config", "hook.late.command", f"touch '{ran}'; true")
    why = cleaned(mod, wt, gitdir, head)
    check("clean: no hook from config runs", why is None and not ran.exists(),
          f"{why} ran={ran.exists()}")

    wt, gitdir, head = throwaway(tmp, "bad-config")
    (gitdir / "config").write_text("[broken\n")
    try:
        mod.no_hooks(["git", f"--git-dir={gitdir}"])
        why = "no refusal"
    except mod.Stop as e:
        why = str(e)
    check("hooks: a config that cannot be read is refused",
          why.startswith("cannot read the hooks"), why)

    # `clean` drops GIT_*, so its git reads the global config that an exported
    # GIT_CONFIG_GLOBAL hides: the hook names have to be read the same way.
    wt, gitdir, head = throwaway(tmp, "global-hook")
    ran = tmp / "global-hook-ran"
    home = tmp / "home"
    put(home, {".gitconfig": '[hook "global"]\n\tevent = post-index-change\n'
                             f'\tcommand = "touch \'{ran}\'; true"\n'})
    before = {k: os.environ.get(k) for k in ("HOME", "GIT_CONFIG_GLOBAL")}
    os.environ.update(HOME=str(home), GIT_CONFIG_GLOBAL=os.devnull)
    try:
        # The premise: git as `clean` runs it, with no hook settings, fires it.
        subprocess.run(
            ["git", f"--git-dir={gitdir}", f"--work-tree={wt}", "reset",
             "--hard", "--quiet", head], cwd=str(wt), check=True,
            capture_output=True,
            env={k: v for k, v in os.environ.items()
                 if not k.startswith("GIT_")})
        if ran.exists():
            ran.unlink()
            put(wt, {"kept.txt": "changed\n"})
            why = cleaned(mod, wt, gitdir, head)
            check("clean: no hook from the global config runs",
                  why is None and not ran.exists(), f"{why} ran={ran.exists()}")
        else:
            print("  skip  clean, hook in global config: this git has no config hooks")
    finally:
        for key, value in before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    # With `submodule.recurse`, `reset` follows the submodule's `.git`, here
    # pointed by a test at another repo.
    wt, gitdir, _ = throwaway(tmp, "sub")
    for name in ("lib", "victim"):
        victim_repo(tmp / name)
    git(wt, "-c", "protocol.file.allow=always", "submodule", "add", "-q",
        str(tmp / "lib"), "sm")
    git(wt, "commit", "-qm", "submodule", "--", ".gitmodules", "sm")
    head = git(wt, "rev-parse", "HEAD").strip()
    git(wt, "config", "submodule.recurse", "true")
    put(wt, {"kept.txt": "changed\n", "untracked.txt": "x\n"})
    (wt / "sm" / ".git").write_text(f"gitdir: {tmp / 'victim' / '.git'}\n")
    why = cleaned(mod, wt, gitdir, head)
    check("clean: submodules are not recursed into",
          why is None and intact(tmp / "victim"), why)


def test_link_out_of_the_throwaway(tmp):
    """A link that survives the cleaning (`skip-worktree`) is not written through."""
    outside = tmp / "outside.py"
    outside.write_text(G1)
    body = (HERE_ + "f = os.path.join(root, 'lib', 'x.py')\n"
            "if not os.path.islink(f):\n"
            "    os.system('git -C %s update-index --skip-worktree lib/x.py' % root)\n"
            "    os.remove(f)\n"
            f"    os.symlink({str(outside)!r}, f)\n")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1, "tests/test_x.py": script(body)})
    r = run(repo)
    refused("link out of the throwaway", repo, r, "leads out of it", 3)
    check("link out of the throwaway: the target is not written",
          outside.read_text() == G1, outside.read_text())


def test_green_does_not_repeat(tmp):
    """State left outside the tree: `killed` is only kept if the same test is
    green again on the unbroken code."""
    flag = str(tmp / "outside-flag")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1,
                            "tests/test_x.py": script(f"open({flag!r}, 'x')")})
    r = run(repo)
    refused("green does not repeat", repo, r, "does not repeat its own green", 1)
    check("green does not repeat: the test is named",
          "tests/test_x.py" in r.stderr, r.stderr)

    # The re-check is bounded by the break's limit (shortened in this copy).
    binary = fake_common(tmp, "short", 'exec "$(dirname "$0")/real-isolate" "$@"\n')
    text = binary.read_text()
    assert "MIN_LIMIT = 30 " in text
    binary.write_text(text.replace("MIN_LIMIT = 30 ", "MIN_LIMIT = 3 "))
    log = str(tmp / "runs")
    body = (f"with open({log!r}, 'a') as f:\n    f.write('r')\n"
            f"n = len(open({log!r}).read())\n"
            "if n == 2:\n    sys.exit(1)\n"
            "if n > 2:\n    import time\n    time.sleep(60)")
    repo, _, _ = make_repo(tmp, {"lib/x.py": G0},
                           {"lib/x.py": G1, "tests/test_x.py": script(body)},
                           name="hang")
    r = run(repo, binary=binary)
    refused("re-check past the limit", repo, r, "does not repeat its own green", 1)


def test_wrapper_codes_from_the_test(tmp):
    for code in (126, 127):
        repo, _, _ = make_repo(
            tmp, {"lib/x.py": G0},
            {"lib/x.py": G1, "tests/test_x.py": script(
                f"from x import g\nif g() != 1:\n    raise SystemExit({code})")},
            name=f"own{code}")
        r = run(repo)
        doc = result(repo)
        check(f"a test that exits {code} on broken code is a kill, not a refusal",
              r.returncode == 0 and doc
              and {m["state"] for m in doc["mutants"]} == {"killed"},
              f"rc={r.returncode} err={r.stderr!r}")


def test_refusals(tmp):
    repo, _, _ = make_repo(tmp, *X_REPO, name="nobase",
                           claimed={"base_commit": None})
    refused("no base commit", repo, run(repo), "no base commit", 2)
    repo, _, _ = make_repo(tmp, *X_REPO, name="badbase",
                           claimed={"base_commit": "f" * 40})
    refused("unknown base commit", repo, run(repo), "not a commit", 2)
    repo, _, _ = make_repo(tmp, *X_REPO, name="other",
                           claimed={"cwd": str(tmp)})
    refused("another tree", repo, run(repo), "another tree", 2)
    repo, _, _ = make_repo(tmp, *X_REPO, name="dirty")
    put(repo, {"lib/x.py": X_BASE})
    refused("uncommitted work", repo, run(repo), "uncommitted work", 2)
    repo, _, _ = make_repo(tmp, *X_REPO, name="ids")
    refused("id with path parts", repo, run(repo, item="../IT-1"),
            "path separator", 2)
    refused("unknown item", repo, run(repo, item="NOPE"), "no open queue", 2)
    plain = tmp / "plain"
    plain.mkdir()
    r = run(plain)
    check("not a git repository: exit 2", r.returncode == 2
          and "not a git repository" in r.stderr, f"rc={r.returncode} {r.stderr!r}")

    repo, _, _ = make_repo(tmp, *X_REPO, name="two", queues=("q", "r"),
                           claimed={"cwd": None})
    r = run(repo)
    refused("item in two queues", repo, r, "--queue", 2)
    repo, _, _ = make_repo(tmp, *X_REPO, name="named", queues=("q", "r"))
    with (repo / ".git" / "info" / "exclude").open("a") as f:
        f.write(".claude/queues/q/\n")
    r = run(repo, "--queue", "r")
    check("--queue names the queue", r.returncode == 0
          and result(repo)["queue"] == "r", f"rc={r.returncode} {r.stderr!r}")

    repo, _, _ = make_repo(tmp, *X_REPO, name="hook")
    put(repo, {".git/info/attributes": "lib/x.py filter=boom\n"})
    git(repo, "config", "filter.boom.smudge", "echo smudge-boom >&2; exit 1")
    git(repo, "config", "filter.boom.clean", "cat")
    git(repo, "config", "filter.boom.required", "true")
    refused("worktree cannot be created", repo, run(repo), "smudge-boom", 2)

    repo, _, _ = make_repo(tmp, *X_REPO, name="nocwd", claimed={"cwd": None})
    refused("reservation without cwd", repo, run(repo), "held by another tree", 2)

    repo, _, _ = make_repo(tmp, *X_REPO, name="link")
    target = tmp / "stolen.yaml"
    (repo / "docs" / "proof").mkdir(parents=True)
    os.symlink(target, repo / "docs" / "proof" / "IT-1.mutants.yaml")
    r = run(repo)
    check("symlinked destination: refused, not written through",
          r.returncode == 2 and not target.exists() and "symlink" in r.stderr,
          f"rc={r.returncode} {r.stderr!r}")


def test_timeout(tmp):
    pidfile = tmp / "child.pid"
    loop = ("def f(flag):\n"
            "    if {}:\n"
            "        return 1\n"
            "    while True:\n"
            "        pass\n")
    body = ("import subprocess\nfrom x import f\n"
            "c = subprocess.Popen(['sleep', '300'])\n"
            f"open({str(pidfile)!r}, 'w').write(str(c.pid))\n"
            "assert f(True) == 1\n"
            "c.kill()")
    repo, _, _ = make_repo(tmp, {"lib/x.py": loop.format("flag is True")},
                           {"lib/x.py": loop.format("flag"),
                            "tests/test_x.py": script(body)})
    r = run(repo)
    doc = result(repo)
    check("timeout: exit 0", r.returncode == 0 and doc, f"err={r.stderr!r}")
    if not doc:
        return
    m = doc["mutants"][0]
    check("timeout: the looping break is `timeout` with the limit, not `killed`",
          (m["state"], m["limit_seconds"]) == ("timeout", 30)
          and 29 < m["seconds"] < 40
          and doc["summary"] == {"total": 1, "killed": 0, "survived": 0,
                                 "timeout": 1, "not_mutated": 0}, doc)
    gone = subprocess.run(["ps", "-p", pidfile.read_text(), "-o", "stat="],
                          capture_output=True, text=True).stdout.strip()
    check("timeout: the whole process group is killed", gone in ("", "Z"), gone)

    loader = importlib.machinery.SourceFileLoader("cepa_mutate_mod", str(BIN))
    mod = importlib.util.module_from_spec(
        importlib.util.spec_from_loader("cepa_mutate_mod", loader))
    loader.exec_module(mod)
    check("time limit: the larger of 30 s and 3x the baseline",
          (mod.time_limit(2.0), mod.time_limit(10.0), mod.time_limit(25.0))
          == (30, 30, 75))


def stopped(call):
    """`(code, message)` of the `Stop` that `call` raised, or None."""
    try:
        call()
    except Exception as e:  # noqa: BLE001 — each load has its own `Stop`
        if type(e).__name__ == "Stop":
            return e.code, str(e)
        return None, repr(e)
    return None


def test_git_settings(tmp):
    """The changed lines are the same whatever git is set to show."""
    mod = load_mutate()
    old, new = "a = 0\nb = 0\nc = 0\n", "a = 0\nb = 1\nc = 0\n"
    settings = {
        "color.ui=always": [("color.ui", "always")],
        "diff.external": [("diff.external", "true")],
        "textconv": [("diff.blank.textconv", "true")],
    }
    for i, (label, config) in enumerate(settings.items()):
        repo, base, head = make_repo(tmp, {"x.py": old}, {"x.py": new},
                                     name=f"set{i}")
        put(repo, {".gitattributes": "*.py diff=blank\n"})
        for key, value in config:
            git(repo, "config", key, value)
        got = mod.changed_lines(repo, base, head, "x.py")
        check(f"changed lines: {label} is ignored", got == {2}, got)

    # As a glob, `a[1].py` also matches `a1.py`, changed on another line.
    repo, base, head = make_repo(
        tmp, {"a[1].py": old, "a1.py": old},
        {"a[1].py": new, "a1.py": "a = 0\nb = 0\nc = 1\n"}, name="brackets")
    got = mod.changed_lines(repo, base, head, "a[1].py")
    check("changed lines: brackets in a file name are not a glob", got == {2}, got)


def test_which_is_what(tmp):
    """Line numbers, scripts and test file names, by direct call."""
    mod = load_mutate()
    got = [(b["line"], b["operator"])
           for b in mod.breaks_of(b"x = 0\nprint(x)\n", {2})]
    check("lines: a statement at column 0 is on its own line",
          got == [(2, "drop-call")], got)

    put(tmp, {"tool": "#!/bin/sh\ntrue\n"})
    check("python: a sh script is not, even if it parses as Python",
          mod.is_python(tmp / "tool") is False)

    put(tmp, {"tests/a_test.py": "import os\n"})
    got = mod.tied_tests(tmp, "lib/zzz.py", {"tests/a_test.py"})
    check("tied: a changed *_test.py is a test", got == ["tests/a_test.py"], got)

    check("pytest: an async test function needs it",
          mod.needs_pytest(b"async def test_a():\n    pass\n") is True)


def test_running(tmp):
    """stdin, a refusal and the shared limit, by direct call."""
    mod = load_mutate()
    env = dict(os.environ)

    read, write = os.pipe()
    os.write(write, b"typed")
    os.close(write)
    saved = os.dup(0)
    os.dup2(read, 0)
    try:
        got = mod.isolated([sys.executable, "-c",
                            "import sys; print(repr(sys.stdin.read()))"], tmp, env)
    finally:
        os.dup2(saved, 0)
        os.close(saved)
        os.close(read)
    check("running: stdin is not inherited", got == (0, "''\n"), got)

    # Each fits in the limit alone, not the two together. Fake runner and clock,
    # so that the load of the machine does not count: each run "takes" 2 s.
    clock, limits = [0.0], []

    def two_seconds(command, cwd, env, timeout=None):
        limits.append(timeout)
        clock[0] += 2
        return (None if timeout < 2 else 0), ""

    real = mod.isolated, mod.time
    mod.isolated = two_seconds
    mod.time = argparse.Namespace(monotonic=lambda: clock[0])
    try:
        runners = {t: [sys.executable] for t in ("a.py", "b.py")}
        state, ran, _ = mod.run_tests(tmp, env, ["a.py", "b.py"], runners, 3.5,
                                      lambda: None)
    finally:
        mod.isolated, mod.time = real
    check("running: tied tests share one limit",
          (state, ran, limits) == ("timeout", ["a.py", "b.py"], [3.5, 1.5]),
          (state, ran, limits))

    for code in (126, 127):
        fake = tmp / f"isolate{code}"
        fake.write_text("#!/bin/sh\necho '✗ cepa isolate: cannot run it' >&2\n"
                        f"exit {code}\n", encoding="utf-8")
        fake.chmod(0o755)
        mod.ISOLATE = str(fake)
        got = stopped(lambda: mod.isolated(["true"], tmp, env))
        check(f"running: a wrapper refusal with {code} stops the command",
              got and got[0] == 3, got)


def test_baseline_and_bom(tmp):
    """`mutate` with a fake runner and clock: each run "takes" 20 s."""
    mod = load_mutate()
    source = b"\xef\xbb\xbfx = 1 == 2\n"
    put(tmp, {"tests/test_x.py": "import os\n", "tests/test_x_2.py": "import os\n",
              "lib/x.py": ""})
    (tmp / "lib" / "x.py").write_bytes(source)
    clock, written = [0.0], []

    def fake(command, cwd, env, timeout=None):
        clock[0] += 20
        written.append((tmp / "lib" / "x.py").read_bytes())
        return 0, ""

    mod.isolated = fake
    mod.time = argparse.Namespace(monotonic=lambda: clock[0])
    mutants, _ = mod.mutate(None, tmp, ["lib/x.py"], lambda p: {1},
                            lambda p: source, {}, lambda: None)
    got = [m["mutated"] for m in mutants]
    check("BOM: a break on line 1 is edited in place",
          "x = 1 != 2" in got and "x = 2 == 2" in got, got)
    check("BOM: it stays in the broken file",
          b"\xef\xbb\xbfx = 1 != 2\n" in written, written)
    check("time limit: 3x the baseline of the tied tests",
          {m["limit_seconds"] for m in mutants} == {120},
          [m["limit_seconds"] for m in mutants])


def snapshot(repo, tree, scratch):
    """Everything of the real repo that the command could touch, and the temp
    dir it works in. `tree` is the session's tree, `repo` the main clone."""
    seen = {}
    for name, t in (("main", repo), ("session", tree)):
        seen[name] = {
            "status": git(t, "status", "--porcelain",
                          "--untracked-files=all").splitlines(),
            "commit": git(t, "rev-parse", "HEAD"),
            "branch": git(t, "rev-parse", "--symbolic-full-name", "HEAD"),
            "index": git(t, "ls-files", "--stage"),
            "sources": {f: (t / f).read_bytes()
                        for f in git(t, "ls-files").splitlines()},
        }
    seen["refs"] = git(repo, "for-each-ref")
    seen["config"] = (repo / ".git" / "config").read_bytes()
    seen["worktrees"] = git(repo, "worktree", "list", "--porcelain")
    seen["entries"] = entries(repo)
    seen["temp"] = sorted(os.listdir(scratch))
    return seen


def untouched(label, before, after, result_of=None):
    """Nothing changed, but for the result file in the status of `result_of`."""
    if result_of:
        line = "?? docs/proof/IT-1.mutants.yaml"
        for name in ({"main", "session"} if result_of == "both" else {"session"}):
            before[name]["status"] = sorted(before[name]["status"] + [line])
            after[name]["status"] = sorted(after[name]["status"])
    for key in before:
        check(f"{label}: {key} as before", after[key] == before[key],
              f"before={before[key]} after={after[key]}")


def session_repo(tmp, name, linked, base, head):
    """`(main clone, session's tree)`, the tree on a branch of its own."""
    tree = tmp / f"{name}-linked"
    repo, _, head_id = make_repo(tmp, base, head, name=name,
                                 claimed={"cwd": str(tree)} if linked else None)
    if not linked:
        return repo, repo
    git(repo, "worktree", "add", "--quiet", "-b", "feat", str(tree), head_id)
    return repo, tree


def test_cs4(tmp):
    """The real repo is never touched and the throwaway copy is gone at the end."""
    for linked in (False, True):
        label = f"CS-4, {'linked worktree' if linked else 'main clone'}"
        name = "linked" if linked else "plain"
        repo, tree = session_repo(
            tmp, name, linked, {"lib/x.py": CS2_BASE},
            {"lib/x.py": CS2_HEAD, "tests/test_x.py": CS2_TEST})
        scratch = tmp / f"{name}-scratch"
        scratch.mkdir()
        before = snapshot(repo, tree, scratch)
        r = run(tree, launcher=True, env={"TMPDIR": str(scratch)})
        doc = result(tree)
        check(f"{label}: exit 0, with killed and survived breaks",
              r.returncode == 0 and doc and doc["summary"]["killed"]
              and doc["summary"]["survived"],
              (r.returncode, doc and doc["summary"], r.stderr[-800:]))
        untouched(f"{label}, finished", before, snapshot(repo, tree, scratch),
                  result_of="session" if linked else "both")

        signalled(tmp, f"{label}, SIGINT on broken code", signal.SIGINT,
                  name=f"{name}-int", linked=linked, whole=True)


HOOK_EVENTS = ("post-checkout", "post-index-change", "reference-transaction")


def gits():
    """`(label, PATH)` for each git to try config hooks with: the one on PATH
    and macOS's own, when that is another one."""
    found, seen = [], set()
    for exe in (shutil.which("git"), "/usr/bin/git"):
        if not exe or not os.path.exists(exe):
            continue
        done = subprocess.run([exe, "--version"], capture_output=True, text=True)
        version = done.stdout.strip()
        if done.returncode == 0 and version not in seen:
            seen.add(version)
            found.append((version, os.path.dirname(exe) + os.pathsep
                          + os.environ["PATH"]))
    return found


# Names `-c hook.<name>.enabled=false` could trip on: `=` is where it splits.
HOOK_NAMES = dict(zip(HOOK_EVENTS, ("a space", "a.dot", "an=equals")))


def test_cs4_hooks(tmp):
    """No hook of the repo runs: in a folder, in config (the repo's, or a file
    included only in linked worktrees) or the fsmonitor one."""
    cases = [(w, w, None) for w in (".git/hooks", "githooks", "fsmonitor")]
    cases += [(where, f"{where}, {version}", path) for version, path in gits()
              for where in ("config", "includeIf")]
    for n, (where, label, path) in enumerate(cases):
        name = f"hooks-{n}"
        env = {"PATH": path} if path else {}
        repo, _, _ = make_repo(tmp, *X_REPO, name=name)
        ran = repo / "written-by-hook"
        # A stale stat in the index: a `status` that may write it would.
        stale = lambda t: os.utime(repo / "README.md", (t, t))
        by_name = where in ("config", "includeIf")
        if by_name:
            into = []
            if where == "includeIf":  # the main tree never reads these names
                included = tmp / f"{name}-included"
                into = ["-f", str(included)]
                git(repo, "config", "includeIf.gitdir:**/worktrees/**.path",
                    str(included))
            for event, hook in HOOK_NAMES.items():
                git(repo, "config", *into, f"hook.{hook}.event", event)
                git(repo, "config", *into, f"hook.{hook}.command",
                    f"echo {event} >> '{ran}'; true")  # git adds arguments
        else:
            folder = repo / where if where == ".git/hooks" else tmp / f"{name}-folder"
            folder.mkdir(exist_ok=True)
            if where == "githooks":
                git(repo, "config", "core.hooksPath", str(folder))
            for hook in (("fsmonitor",) if where == "fsmonitor" else HOOK_EVENTS):
                (folder / hook).write_text(f"#!/bin/sh\necho {hook} >> '{ran}'\n")
                (folder / hook).chmod(0o755)
            if where == "fsmonitor":
                git(repo, "config", "core.fsmonitor", str(folder / "fsmonitor"))
        # The premise: without the command's settings, these hooks do fire.
        stale(1)
        probe = tmp / f"{name}-probe"
        for args in (["worktree", "add", "--quiet", "--detach", str(probe)],
                     ["status", "--porcelain"]):
            subprocess.run(["git", "-C", str(repo), *args], check=True,
                           capture_output=True, env=dict(os.environ, **env))
        fired = set(ran.read_text().split()) if ran.exists() else set()
        git(repo, "-c", "core.hooksPath=/dev/null", "worktree", "remove",
            "--force", str(probe))
        if by_name and not fired:
            print(f"  skip  CS-4, hooks in {label}: this git has no config hooks")
            continue
        expected = {"fsmonitor"} if where == "fsmonitor" else set(HOOK_EVENTS)
        if where == "includeIf":  # `worktree add` runs it from the main tree
            expected -= {"post-checkout"}
        check(f"CS-4, hooks in {label}: they fire in this git", fired == expected,
              fired)
        if where == "config":
            # Left without a command, a hook makes git abort: the command has to
            # switch it off too. Set after the probe, which it would stop.
            bare, _, at = throwaway(tmp, f"{name}-bare")
            git(bare, "config", "hook.no command.event", "post-checkout")
            done = subprocess.run(
                ["git", "-C", str(bare), "worktree", "add", "--detach",
                 str(tmp / f"{name}-bare-probe"), at], capture_output=True,
                text=True, env=dict(os.environ, **env))
            check(f"CS-4, hooks in {label}: one with no command aborts git",
                  done.returncode != 0 and "must be configured" in done.stderr,
                  (done.returncode, done.stderr))
            git(repo, "config", "hook.no command.event", "post-checkout")
        stale(2)  # a new time: the probe's `status` has recorded the other
        ran.unlink(missing_ok=True)
        index = (repo / ".git" / "index").read_bytes()
        r = run(repo, env=env)
        check(f"CS-4, hooks in {label}: exit 0", r.returncode == 0,
              (r.returncode, r.stderr[-800:]))
        check(f"CS-4, hooks in {label}: no hook wrote in the repo",
              not ran.exists(), ran.exists() and ran.read_text().split())
        check(f"CS-4, hooks in {label}: the index is not rewritten",
              (repo / ".git" / "index").read_bytes() == index)


def test_cs4_git_variables(tmp):
    """Started from a git hook: the inherited git-location variables reach
    neither the command's own git calls nor the tied tests."""
    names = subprocess.run(["git", "rev-parse", "--local-env-vars"], check=True,
                           capture_output=True, text=True).stdout.split()
    kept = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "cepa.kept",
            "GIT_CONFIG_VALUE_0": "yes", "GIT_CONFIG_PARAMETERS": "'cepa.p=1'",
            "GIT_AUTHOR_NAME": "A U Thor", "GIT_COMMITTER_NAME": "C O Mitter"}
    gone = [v for v in names if v not in kept]
    body = ("import subprocess, tempfile\n"
            "from x import g\n"
            f"assert not [v for v in {gone!r} if v in os.environ]\n"
            f"assert {{k: os.environ.get(k) for k in {sorted(kept)!r}}} == {kept!r}\n"
            "with tempfile.TemporaryDirectory() as d:\n"
            "    def git(*a):\n"
            "        return subprocess.run(['git', '-C', d, *a], check=True,\n"
            "                              capture_output=True, text=True).stdout\n"
            "    git('init', '-q')\n"
            "    git('config', 'user.email', 'u@u')\n"
            "    git('commit', '-q', '--allow-empty', '-m', 'from a tied test')\n"
            "    assert git('rev-list', '--count', 'HEAD').strip() == '1'\n"
            "assert g() == 1")
    head = {"lib/x.py": G1, "tests/test_x.py": script(body)}
    for target in ("this repo", "another repo"):
        name = target.split()[0]
        repo, _, _ = make_repo(tmp, {"lib/x.py": G0}, head, name=name)
        other = repo
        if target == "another repo":
            other = tmp / "victim"
            victim_repo(other)
        scratch = tmp / f"{name}-scratch"
        scratch.mkdir()
        dot = other / ".git"
        env = dict(kept, TMPDIR=str(scratch), GIT_DIR=str(dot),
                   GIT_WORK_TREE=str(other), GIT_INDEX_FILE=str(dot / "index"),
                   GIT_COMMON_DIR=str(dot),
                   GIT_OBJECT_DIRECTORY=str(dot / "objects"), GIT_PREFIX="")
        before = snapshot(repo, repo, scratch)
        count = git(other, "rev-list", "--all", "--count")
        r = run(repo, env=env)
        label = f"CS-4, git variables of {target}"
        doc = result(repo)
        check(f"{label}: exit 0, the break is killed",
              r.returncode == 0 and doc
              and doc["summary"]["killed"] == doc["summary"]["total"] > 0,
              (r.returncode, doc, r.stderr[-800:]))
        check(f"{label}: no commit in that repo",
              git(other, "rev-list", "--all", "--count") == count)
        untouched(label, before, snapshot(repo, repo, scratch), result_of="both")
        if other != repo:
            check(f"{label}: its uncommitted work is intact", intact(other))


def signalled(tmp, label, sig, broken=True, ignored=False, again=False,
              name=None, linked=False, whole=False):
    """Sends `sig` while a tied test runs: on broken code, or in the baseline.
    `ignored`: the command inherits `sig` ignored. `again`: a second SIGTERM
    arrives before the final cleanup, as the running test is being killed.
    `whole`: through the launcher, and the whole repo is compared (CS-4)."""
    pidfile, go = tmp / f"{label}.pid", tmp / f"{label}.go"
    body = ("import time\n"
            "from x import g\n"
            f"if {'g() != 1' if broken else 'True'}:\n"
            f"    with open({str(pidfile) + '.tmp'!r}, 'w') as f:\n"
            "        f.write(str(os.getpid()))\n"
            f"    os.rename({str(pidfile) + '.tmp'!r}, {str(pidfile)!r})\n"
            "    until = time.monotonic() + 20\n"
            f"    while not os.path.exists({str(go)!r}) and time.monotonic() < until:\n"
            "        time.sleep(0.05)\n"
            "assert g() == 1")
    repo, tree = session_repo(tmp, name or label, linked, {"lib/x.py": G0},
                              {"lib/x.py": G1, "tests/test_x.py": script(body)})
    command = ([sys.executable, str(signalling(tmp, label, "os.killpg", signal.SIGTERM))]
               if again else [str(LAUNCHER), "mutate"] if whole
               else [sys.executable, str(BIN)])
    scratch = tmp / f"{name or label}-temp"
    scratch.mkdir()
    before = snapshot(repo, tree, scratch) if whole else None

    def dispositions():
        # A background parent (tests/run-all.sh) leaves SIGINT ignored.
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(s, signal.SIG_IGN if ignored and s == sig
                          else signal.SIG_DFL)

    proc = subprocess.Popen(
        [*command, "IT-1", "--repo", str(tree)],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        preexec_fn=dispositions, env={**os.environ, "TMPDIR": str(scratch)})
    try:
        until = time.monotonic() + 60
        while (not pidfile.exists() and proc.poll() is None
               and time.monotonic() < until):
            time.sleep(0.05)
        check(f"{label}: the tied test started", pidfile.exists())
        proc.send_signal(sig)
        if ignored:
            time.sleep(0.5)
            go.touch()
        try:
            proc.wait(timeout=60)
        except subprocess.TimeoutExpired:
            pass
        code = 0 if ignored else 128 + sig
        check(f"{label}: exit {code}", proc.returncode == code, proc.returncode)
        check(f"{label}: a result only if the signal was ignored",
              (result(tree) is not None) == ignored, result(tree))
        if pidfile.exists():
            left = subprocess.run(
                ["ps", "-p", pidfile.read_text(), "-o", "stat="],
                capture_output=True, text=True).stdout.strip()
            check(f"{label}: no tied test left running", left in ("", "Z"), left)
        trees = git(repo, "worktree", "list", "--porcelain")
        check(f"{label}: no throwaway worktree left",
              trees.count("worktree ") == 1 + linked, trees)
        if whole:
            untouched(label, before, snapshot(repo, tree, scratch))
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        if pidfile.exists():
            try:
                os.kill(int(pidfile.read_text()), signal.SIGKILL)
            except OSError:
                pass
        for line in git(repo, "worktree", "list", "--porcelain").splitlines():
            folder = Path(line.partition(" ")[2]).parent
            if line.startswith("worktree ") and folder.name.startswith("cepa-mutate-"):
                shutil.rmtree(folder, ignore_errors=True)


def patched(tmp, label, patch):
    """A `cepa mutate` with `patch` run over the loaded module, `mod`."""
    script_file = tmp / f"{label}.wrapper.py"
    script_file.write_text(
        "import importlib.machinery, importlib.util, os, shutil, sys\n"
        f"loader = importlib.machinery.SourceFileLoader('m', {str(BIN)!r})\n"
        "mod = importlib.util.module_from_spec(\n"
        "    importlib.util.spec_from_loader('m', loader))\n"
        "loader.exec_module(mod)\n"
        f"{patch}"
        "sys.exit(mod.main(sys.argv[1:]))\n", encoding="utf-8")
    return script_file


def signalling(tmp, label, function, sig):
    """A `cepa mutate` that sends itself `sig` at each call of `function`:
    `os.killpg` kills the running test after a first signal, `shutil.rmtree`
    removes the throwaway folders in the final cleanup."""
    return patched(tmp, label,
                   f"real = {function}\n"
                   "def hooked(*args, **kwargs):\n"
                   f"    os.kill(os.getpid(), {int(sig)})\n"
                   "    return real(*args, **kwargs)\n"
                   f"{function} = hooked\n")


def entries(repo):
    folder = repo / ".git" / "worktrees"
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


def default_signals():
    for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(s, signal.SIG_DFL)


def left_nothing(label, repo, scratch, code, got, kept=()):
    check(f"{label}: exit {code}", got == code, got)
    check(f"{label}: no result", result(repo) is None, result(repo))
    trees = git(repo, "worktree", "list", "--porcelain")
    check(f"{label}: no throwaway worktree listed",
          trees.count("worktree ") == 1, trees)
    check(f"{label}: no entry of ours in .git/worktrees",
          entries(repo) == list(kept), entries(repo))
    check(f"{label}: no temp dir left", list(scratch.iterdir()) == [],
          list(scratch.iterdir()))


def slow_checkout(tmp, repo, then="cat", path="lib/x.py", wait="sleep 4"):
    """A smudge filter that records its pid and runs `wait` in the middle of the
    checkout of `path`. `smudge.pid.done` says `wait` was left to end."""
    started = tmp / "smudge.pid"
    smudge = tmp / "smudge.sh"
    smudge.write_text(f'echo $$ > "{started}.tmp"\nmv "{started}.tmp" "{started}"\n'
                      f'{wait}\n: > "{started}.done"\n{then}\n', encoding="utf-8")
    put(repo, {".git/info/attributes": f"{path} filter=slow\n"})
    git(repo, "config", "filter.slow.smudge", f'sh "{smudge}"')
    return started


def slept_through(started):
    return Path(f"{started}.done").exists()


def alive(pidfile):
    stat = subprocess.run(["ps", "-p", pidfile.read_text().strip(), "-o", "stat="],
                          capture_output=True, text=True).stdout.strip()
    return stat not in ("", "Z")


def kill_recorded(pidfile):
    if pidfile.exists():
        try:
            os.kill(int(pidfile.read_text()), signal.SIGKILL)
        except OSError:
            pass


def test_signal_during_worktree_add(tmp):
    """The signal arrives while the new worktree is still being checked out."""
    repo, _, _ = make_repo(tmp, *X_REPO, name="slowadd")
    scratch = tmp / "scratch"
    scratch.mkdir()
    started = slow_checkout(tmp, repo)
    proc = subprocess.Popen(
        [sys.executable, str(BIN), "IT-1", "--repo", str(repo)],
        env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, preexec_fn=default_signals)
    try:
        until = time.monotonic() + 60
        while (not started.exists() and proc.poll() is None
               and time.monotonic() < until):
            time.sleep(0.05)
        check("signal in worktree add: the checkout started, entry registered",
              started.exists() and len(entries(repo)) == 1, entries(repo))
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=60)
        check("signal in worktree add: the checkout is dead when the command ends",
              started.exists() and not alive(started))
        check("signal in worktree add: the checkout was killed, not waited for",
              not slept_through(started))
        left_nothing("signal in worktree add", repo, scratch,
                     128 + signal.SIGTERM, proc.returncode)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        kill_recorded(started)


def test_signal_to_the_pid_in_a_long_checkout(tmp):
    """The checkout is git, in a group of its own: a signal to the command
    alone must not leave it writing into the folder being removed. The last
    file's filter holds the checkout until `go` exists, so however loaded the
    machine is it has not ended when the signal goes out."""
    many = {f"many/d{i % 40}/f{i}.txt": "x\n" for i in range(4000)}
    many["zz/last.txt"] = "x\n"  # last in the index, so checked out last
    repo, _, _ = make_repo(tmp, dict(X_REPO[0], **many), X_REPO[1])
    scratch = tmp / "scratch"
    scratch.mkdir()
    go = tmp / "go"
    started = slow_checkout(  # gives up after about 60 s
        tmp, repo, path="zz/last.txt",
        wait=f'i=0; while [ ! -e "{go}" ] && [ $i -lt 600 ]; '
             'do sleep 0.1; i=$((i+1)); done')
    proc = subprocess.Popen(
        [sys.executable, str(BIN), "IT-1", "--repo", str(repo)],
        env={**os.environ, "TMPDIR": str(scratch)}, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, preexec_fn=default_signals)
    try:
        until = time.monotonic() + 60
        while (not any(scratch.glob("*/*/many/*")) and proc.poll() is None
               and time.monotonic() < until):
            time.sleep(0.005)
        check("long checkout: the signal goes out in the middle of the checkout",
              any(scratch.glob("*/*/many/*")) and proc.poll() is None
              and not slept_through(started))
        proc.send_signal(signal.SIGTERM)
        proc.wait(timeout=60)
        check("long checkout: no filter left running",
              not started.exists() or not alive(started))
        go.touch()  # a checkout that survived may now finish
        time.sleep(3)  # a checkout that survived would still be writing
        left_nothing("long checkout", repo, scratch,
                     128 + signal.SIGTERM, proc.returncode)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
        go.touch()
        kill_recorded(started)


def test_worktree_add_fails(tmp):
    """Making the throwaway worktree: past its limit, not starting, or exiting
    non-zero, the last two also in the checkout."""
    cases = {
        # The 1 s limit counts only from when the filter has recorded its pid.
        "too slow": ("import subprocess, time\n"
                     "mod.ADD_LIMIT = 1\n"
                     "class Ready(subprocess.Popen):\n"
                     "    def wait(self, timeout=None):\n"
                     "        until = time.monotonic() + 60\n"
                     "        while (timeout == mod.ADD_LIMIT and self.poll() is None\n"
                     "               and not os.path.exists(PIDFILE)\n"
                     "               and time.monotonic() < until):\n"
                     "            time.sleep(0.01)\n"
                     "        return super().wait(timeout)\n"
                     "subprocess.Popen = Ready\n", "cat", "timed out"),
        "no git": ("real = mod.in_group\n"
                   "def broken(command, *args, **kwargs):\n"
                   "    if command[0] == 'git':\n"
                   "        raise OSError('no git here')\n"
                   "    return real(command, *args, **kwargs)\n"
                   "mod.in_group = broken\n", "cat", "no git here"),
        "git fails": ("", "exit 1", "external filter"),
    }
    for i, (label, (patch, then, needle)) in enumerate(cases.items()):
        case = tmp / f"case{i}"
        repo, _, _ = make_repo(case, *X_REPO)
        scratch = case / "scratch"
        scratch.mkdir()
        started = slow_checkout(case, repo, then,
                                wait="sleep 30" if label == "too slow" else "sleep 4")
        patch = patch.replace("PIDFILE", repr(str(started)))
        if label == "git fails":
            git(repo, "config", "filter.slow.required", "true")
            git(repo, "config", "filter.slow.clean", "cat")
        try:
            r = subprocess.run(
                [sys.executable, str(patched(case, "add", patch)), "IT-1",
                 "--repo", str(repo)], env={**os.environ, "TMPDIR": str(scratch)},
                capture_output=True, text=True, timeout=120)
            refused(f"add {label}", repo, r, "cannot create the throwaway worktree", 2)
            marker = "cannot create the throwaway worktree: "
            why = next((line.partition(marker)[2] for line in r.stderr.splitlines()
                        if marker in line), "")
            check(f"add {label}: says why on that line, without a traceback",
                  needle in why and "Traceback" not in r.stderr, r.stderr[-800:])
            check(f"add {label}: no checkout left running",
                  not started.exists() or not alive(started))
            if label == "too slow":
                check("add too slow: the checkout was killed, not waited for",
                      started.exists() and not slept_through(started))
            check(f"add {label}: no entry or temp dir left",
                  entries(repo) == [] and list(scratch.iterdir()) == [],
                  (entries(repo), list(scratch.iterdir())))
        finally:
            kill_recorded(started)


def test_group_is_gone(tmp):
    """`in_group` returns from an exception only with its group empty, and does
    not wait for ever. Here SIGKILL reaches the leader at once and the other
    member late, or never."""
    for label, late in (("late", 0.5), ("never", None)):
        mod = load_mutate()
        mod.GONE_LIMIT = 60 if late else 1
        pidfile = tmp / f"{label}.pid"
        real, timers = os.killpg, []

        def killpg(group, sig):
            if sig != signal.SIGKILL:
                return real(group, sig)
            os.kill(group, sig)
            if late:
                timers.append(threading.Timer(late, real, (group, sig)))
                timers[-1].start()

        class Ready(subprocess.Popen):
            """The time limit counts only from when the member's pid is written."""

            def wait(self, timeout=None):
                until = time.monotonic() + 60
                while (timeout is not None and time.monotonic() < until
                       and not (pidfile.exists() and pidfile.read_text().endswith("\n"))):
                    time.sleep(0.01)
                return super().wait(timeout)

        os.killpg = killpg
        mod.subprocess = argparse.Namespace(
            Popen=Ready, DEVNULL=subprocess.DEVNULL,
            TimeoutExpired=subprocess.TimeoutExpired)
        try:
            try:
                mod.in_group(["/bin/sh", "-c", f'sleep 60 & echo $! > "{pidfile}"; wait'],
                             0.5)
                raised = False
            except subprocess.TimeoutExpired:
                raised = True
            check(f"group {label}: the time limit is raised", raised)
            if late:
                check("group late: no member is left on return",
                      pidfile.exists() and not alive(pidfile))
            else:
                check("group never: the wait is bounded",
                      pidfile.exists() and alive(pidfile))
        finally:
            os.killpg = real
            for t in timers:
                t.join()
            kill_recorded(pidfile)


def test_gone_limit(tmp):
    """The module's own GONE_LIMIT, with no process and a fake clock: the group
    is empty `empties` seconds after the kill, or never."""
    for label, empties in (("in 5 s", 5), ("never", None)):
        mod = load_mutate()
        clock = [0.0]

        def sleep(seconds):
            clock[0] += seconds

        def wait(timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired("x", timeout)

        def killpg(group, sig):
            if sig == 0 and empties is not None and clock[0] >= empties:
                raise ProcessLookupError

        mod.time = argparse.Namespace(monotonic=lambda: clock[0], sleep=sleep)
        mod.os = argparse.Namespace(killpg=killpg)
        mod.subprocess = argparse.Namespace(
            Popen=lambda *a, **k: argparse.Namespace(pid=1, wait=wait),
            DEVNULL=subprocess.DEVNULL, TimeoutExpired=subprocess.TimeoutExpired)
        try:
            mod.in_group(["x"], 1)
            raised = False
        except subprocess.TimeoutExpired:
            raised = True
        if empties:
            check("gone limit: waits for a group that empties in 5 s",
                  raised and clock[0] >= empties, clock[0])
        else:
            check("gone limit: gives up on a group that never empties",
                  raised and clock[0] <= 60, clock[0])


def test_add_refused(tmp):
    """`git worktree add` itself fails: no checkout is tried, and the reason is
    the one `add` gave."""
    mod = load_mutate()
    repo, _, _ = make_repo(tmp, *X_REPO)
    got = stopped(lambda: mod.add_worktree(repo, tmp / "wt", "no-such-commit"))
    check("add refused: the reason is git's own",
          got and got[0] == 2
          and got[1].startswith("cannot create the throwaway worktree: ")
          and "no-such-commit" in got[1], got)


def test_add_limit(tmp):
    """The time `git worktree add` and the checkout after it are each given, by
    the module's own ADD_LIMIT."""
    mod = load_mutate()
    got = []
    mod.in_group = lambda command, timeout, **popen: got.append(
        (next(a for a in ("add", "reset") if a in command), timeout)) or 0
    (tmp / "wt").mkdir()  # the fake `worktree add` makes none
    mod.add_worktree(tmp, tmp / "wt", "HEAD")
    check("add limit: `git worktree add` and the checkout get 60 s each",
          got == [("add", 60), ("reset", 60)], got)


def test_recursing_submodule(tmp):
    """A repo set to recurse into submodules: the checkout of the new worktree,
    which has none cloned, does not."""
    mod = load_mutate()
    sub, _, _ = make_repo(tmp, *X_REPO, name="sub")
    repo, _, _ = make_repo(tmp, *X_REPO)
    git(repo, "-c", "protocol.file.allow=always", "submodule", "add", "-q",
        str(sub), "sub")
    git(repo, "commit", "-qm", "with a submodule")
    git(repo, "config", "submodule.recurse", "true")
    wt = tmp / "wt"
    got = stopped(lambda: mod.add_worktree(repo, wt, "HEAD"))
    check("recursing submodule: the throwaway worktree is checked out",
          got is None and (wt / "lib" / "x.py").is_file(), got)


def test_diff_limit(tmp):
    """The time each git read of one file is given, by the module's DIFF_LIMIT."""
    mod = load_mutate()
    got = []

    def fake(command, **kwargs):
        got.append((command[-1] if "cat-file" in command else "diff",
                    kwargs.get("timeout")))
        return argparse.Namespace(returncode=0, stdout=b"", stderr=b"")

    mod.subprocess = argparse.Namespace(
        run=fake, TimeoutExpired=subprocess.TimeoutExpired)
    mod.changed_lines(tmp, "a", "b", "x.py")
    mod.committed(tmp, "b", "x.py")
    check("diff limit: `git diff` and `git cat-file` get 60 s",
          got == [("diff", 60), ("b:x.py", 60)], got)


def test_hooks_unlisted(tmp):
    """A git that cannot list the hooks is a refusal, never "no hooks"."""
    mod = load_mutate()
    got = stopped(lambda: mod.no_hooks([str(tmp / "no-git")]))
    check("hooks: a git that cannot be run is refused",
          got and got[0] == 2 and got[1].startswith("cannot read the hooks"), got)

    hung = tmp / "hung-git"
    hung.write_text("#!/bin/sh\nexec sleep 20\n")
    hung.chmod(0o755)
    mod.DIFF_LIMIT = 1
    started = time.monotonic()
    got = stopped(lambda: mod.no_hooks([str(hung)]))
    took = time.monotonic() - started
    check("hooks: a git that hangs is refused within the limit",
          got and got[0] == 2 and got[1].startswith("cannot read the hooks")
          and took < 10, (got, took))


def test_from_a_linked_worktree(tmp):
    """The session's tree is a linked worktree: the throwaway's entry is in the
    common git dir, not in the tree's own."""
    linked = tmp / "linked"
    repo, _, head_id = make_repo(tmp, *X_REPO, claimed={"cwd": str(linked)})
    git(repo, "worktree", "add", "--quiet", "--detach", str(linked), head_id)
    r = run(linked)
    check("linked tree: exit 0", r.returncode == 0, (r.returncode, r.stderr[-800:]))
    check("linked tree: the result is in the linked tree",
          result(linked) is not None and result(repo) is None)
    check("linked tree: .git/worktrees holds only the linked tree's entry",
          entries(repo) == ["linked"], entries(repo))


def test_cleanup_error(tmp):
    """An error while the temp folder is removed does not stop the cleanup."""
    repo, _, _ = make_repo(tmp, *X_REPO)
    scratch, fired = tmp / "scratch", tmp / "fired"
    scratch.mkdir()
    # The hook stays in place: rmtree compares its steps with `os.rmdir`.
    patch = ("real = os.rmdir\n"
             "def rmdir(path, *args, **kwargs):\n"
             "    if (os.path.basename(str(path)).startswith('cepa-mutate-')\n"
             f"            and not os.path.exists({str(fired)!r})):\n"
             f"        open({str(fired)!r}, 'w').close()\n"
             "        raise OSError('busy')\n"
             "    return real(path, *args, **kwargs)\n"
             "os.rmdir = rmdir\n")
    r = subprocess.run(
        [sys.executable, str(patched(tmp, "busy", patch)), "IT-1", "--repo",
         str(repo)], env={**os.environ, "TMPDIR": str(scratch)},
        capture_output=True, text=True, timeout=120)
    check("cleanup error: the removal did fail once", fired.exists())
    check("cleanup error: exit 0", r.returncode == 0, (r.returncode, r.stderr[-800:]))
    check("cleanup error: the result is written", result(repo) is not None)
    check("cleanup error: our entry is removed all the same", entries(repo) == [],
          entries(repo))


def test_signal_with_half_made_entry(tmp):
    """The states a killed `git worktree add` can leave, built by a git that
    makes the worktree, locks it, removes a part and signals the command. A
    locked entry that is not ours stays."""
    states = {"no .git file": 'rm "$wt/.git"',
              "no folder": 'rm -rf "$wt"',
              "no gitdir file yet": 'rm "$common/gitdir"'}
    for i, (label, damage) in enumerate(states.items()):
        repo, _, _ = make_repo(tmp, *X_REPO, name=f"half{i}")
        put(repo, {".git/worktrees/tree/locked": "someone else's\n"})
        scratch = tmp / f"half{i}-scratch"
        scratch.mkdir()
        fake = tmp / f"half{i}-bin" / "git"
        fake.parent.mkdir()
        real = shutil.which("git")
        fake.write_text(
            '#!/bin/sh\ncase "$*" in *"worktree add"*)\n'
            f'  {real} "$@" || exit 1\n'
            '  eval "wt=\\${$(($# - 1))}"\n'
            f'  common=$({real} -C "$wt" rev-parse --absolute-git-dir)\n'
            f'  {real} -C "$2" worktree lock "$wt"\n'
            f'  {damage}\n'
            '  kill -TERM $PPID; sleep 1; exit 1;;\n'
            f'esac\nexec {real} "$@"\n', encoding="utf-8")
        fake.chmod(0o755)
        done = subprocess.run(
            [sys.executable, str(BIN), "IT-1", "--repo", str(repo)],
            env={**os.environ, "TMPDIR": str(scratch),
                 "PATH": f"{fake.parent}{os.pathsep}{os.environ['PATH']}"},
            capture_output=True, text=True, timeout=60,
            preexec_fn=default_signals)
        kept = ["tree"]
        left_nothing(f"half-made, {label}", repo, scratch,
                     128 + signal.SIGTERM, done.returncode, kept)


def test_signal_in_final_cleanup(tmp):
    """A first signal that arrives while a finished run cleans up is ignored."""
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        label = f"{sig.name} in the final cleanup"
        repo, _, _ = make_repo(tmp, *X_REPO, name=sig.name)
        scratch = tmp / f"{sig.name}-scratch"
        scratch.mkdir()
        done = subprocess.run(
            [sys.executable, str(signalling(tmp, label, "shutil.rmtree", sig)), "IT-1",
             "--repo", str(repo)], env={**os.environ, "TMPDIR": str(scratch)},
            capture_output=True, text=True, timeout=120,
            preexec_fn=default_signals)
        check(f"{label}: exit 0", done.returncode == 0,
              (done.returncode, done.stderr[-500:]))
        check(f"{label}: the result is written", result(repo) is not None)
        check(f"{label}: no entry or temp dir left",
              entries(repo) == [] and list(scratch.iterdir()) == [],
              (entries(repo), list(scratch.iterdir())))


def test_interrupt(tmp):
    """Ctrl-C, `kill` and a closed terminal take the running test and the
    throwaway worktree with them, and no result is written."""
    signalled(tmp, "SIGINT in the baseline", signal.SIGINT, broken=False)
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signalled(tmp, f"{sig.name} on broken code", sig)
    signalled(tmp, "second signal in the cleanup", signal.SIGINT, again=True)
    signalled(tmp, "SIGHUP ignored", signal.SIGHUP, ignored=True)

    r = subprocess.run([sys.executable, str(BIN), "--help"],
                       capture_output=True, text=True, timeout=60)
    check("signals: the help lists the exit code", "128+N" in r.stdout, r.stdout)
    check("signals: the help says the final cleanup ignores them",
          "these signals are ignored" in " ".join(r.stdout.split()), r.stdout)

    mod, got = load_mutate(), []
    thread = threading.Thread(target=lambda: got.append(
        mod.main(["IT-1", "--repo", str(tmp / "nowhere")])))
    thread.start()
    thread.join(60)
    check("signals: main() runs outside the main thread", got == [2], got)
    repo, _, _ = make_repo(tmp, *X_REPO, name="thread")
    got = []
    thread = threading.Thread(target=lambda: got.append(
        mod.main(["IT-1", "--repo", str(repo)])))
    thread.start()
    thread.join(120)
    check("signals: a whole run and its cleanup, outside the main thread",
          got == [0], got)


def test_unreadable_git(tmp):
    """git failing to give the diff or the status refuses the item."""
    repo, _, _ = make_repo(tmp, *X_REPO)
    cases = {"diff_files": "cannot read the diff",
             "dirty_paths": "unreadable status"}
    for name, needle in cases.items():
        mod = load_mutate()
        q = mod.queue_rules()
        setattr(q, name, lambda *a: None)
        mod.queue_rules = lambda: q
        args = argparse.Namespace(item="IT-1", queue=None, repo=str(repo),
                                  json=False)
        got = stopped(lambda: mod.run(args))
        check(f"unreadable git: {name} failing refuses the item",
              got and got[0] == 2 and needle in got[1], got)


def test_dot_git_folder(tmp):
    """A test that turns the throwaway's `.git` into a folder."""
    mod = load_mutate()
    wt, gitdir, head = throwaway(tmp, "folder")
    (wt / ".git").unlink()
    put(wt, {".git/junk": "x\n"})
    why = cleaned(mod, wt, gitdir, head)
    check("clean: a `.git` folder is replaced by the file",
          why is None and (wt / ".git").is_file(), why)

    wt, gitdir, head = throwaway(tmp, "stuck")
    (wt / ".git").unlink()
    put(wt, {".git/locked/junk": "x\n"})
    (wt / ".git" / "locked").chmod(0o500)
    try:
        why = cleaned(mod, wt, gitdir, head)
    finally:
        (wt / ".git" / "locked").chmod(0o700)
    check("clean: a `.git` that cannot be removed stops the command",
          why is not None and "cannot clean" in why, why)


def main():
    tests = [test_cs1, test_cs2, test_cs3, test_cs3_lines,
             test_cs3_unreadable_diff, test_cs3_moved, test_cs3_smudge,
             test_cs3_smudge_warns,
             test_cs3_line_endings, test_cs3_no_diff_attribute,
             test_operators, test_tied_tests, test_symlinked_source,
             test_bytes_and_lines, test_between_breaks, test_unparsable, test_environment_and_families, test_baseline_red,
             test_isolate, test_isolate_unavailable, test_cs5, test_cs6,
             test_cs7, test_cs8, test_cs8_left_out, test_cs8_warned,
             test_cs8_spanned, test_cs8_runs, test_cs8_comments,
             test_cs9, test_cs9_spread, test_cs9_files, test_cs9_multiline,
             test_cs9_bad_max, test_cs11,
             test_refusals, test_timeout,
             test_leftovers, test_cleaning_stays_in_the_throwaway,
             test_green_does_not_repeat, test_wrapper_codes_from_the_test,
             test_clean_ignores_outside_settings, test_link_out_of_the_throwaway,
             test_git_settings, test_which_is_what, test_running,
             test_baseline_and_bom, test_interrupt, test_unreadable_git,
             test_signal_during_worktree_add, test_signal_with_half_made_entry,
             test_signal_in_final_cleanup, test_signal_to_the_pid_in_a_long_checkout,
             test_worktree_add_fails, test_group_is_gone,
             test_gone_limit, test_add_refused, test_add_limit,
             test_recursing_submodule,
             test_diff_limit,
             test_hooks_unlisted,
             test_from_a_linked_worktree, test_cleanup_error,
             test_cs4, test_cs4_hooks, test_cs4_git_variables,
             test_dot_git_folder]
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve()
        os.environ["CEPA_TELEMETRY_DIR"] = str(root / "telemetry")
        for t in tests:
            (root / t.__name__).mkdir()
            try:
                t(root / t.__name__)
            except Exception as e:  # noqa: BLE001
                check(f"{t.__name__} ran to the end", False, repr(e))
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
