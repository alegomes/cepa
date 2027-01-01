#!/usr/bin/env python3
"""`tests/eval/bench table` prints the measures, the arithmetic and the decision
the rule of section 8.4 asks for (CS-9 of docs/spec/bancada-de-medicao.md),
offline, over records written by hand.

    python3 tests/test_bench_table.py
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_rebuild import BENCH, FAILURES, World, check, equal, git

A, B, C = "historical", "build-solo", "no-cepa"
Y, N = "proven", "unproven"
MARK = "measures, per item and arm:\n"


class Run:
    """A run directory with a list and the records `table` reads."""

    def __init__(self, tmp, items=1, repo=None):
        self.root = Path(tempfile.mkdtemp(dir=tmp))
        self.dir = self.root / "r1"
        self.dir.mkdir()
        self.repo = repo or self.root / "gone"
        self.items = [f"IT-{n}" for n in range(1, items + 1)]
        data = json.dumps({"run": "r1", "items": [
            {"id": i, "repo": str(self.repo)} for i in self.items]}).encode()
        (self.dir / "list.json").write_bytes(data)
        (self.dir / "list.sha256").write_text(hashlib.sha256(data).hexdigest())
        self.made = 0

    def write(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))

    def build(self, item, arm, verdict=Y, cost=1000.0, **record):
        """A valid build, judged with `verdict` (None: not judged). Returns its
        id."""
        self.made += 1
        ident = f"b{self.made}"
        with open(self.dir / "key.jsonl", "a") as key:
            key.write(json.dumps({"id": ident, "config": arm}) + "\n")
        told = {"id": ident, "item": item, "redo_of": None, "valid": True,
                "invalid_reasons": [], "head_commit": "0" * 40,
                "weighted_tokens": cost, **record}
        if arm == A:
            told = {"first_pass_weighted_tokens": cost,
                    "judgeless_weighted_tokens": cost, **told,
                    "weighted_tokens": cost * 3}
        self.write(f"builds/{ident}.json", told)
        if verdict:
            self.write(f"judgments/{ident}/1/judgment.json", {
                "valid": True, "verdict": verdict, "attempt": 1,
                "build_head_commit": told["head_commit"],
                "plugins": [{"name": n, "version": "9"}
                            for n in ("build-hex", "common")]})
        return ident

    def fill(self, verdicts, costs=(1000.0, 850.0, 850.0)):
        """`verdicts`: per item, those of A, B and C."""
        for item, three in zip(self.items, verdicts):
            for arm, verdict, cost in zip((A, B, C), three, costs):
                self.build(item, arm, verdict, cost)
        return self

    def table(self):
        p = subprocess.run(
            [sys.executable, str(BENCH), "table", "--run", "r1"],
            env={**os.environ, "CEPA_BENCH_HOME": str(self.root),
                 "CEPA_TELEMETRY_DIR": str(self.root / "telemetry")},
            capture_output=True, text=True, timeout=90)
        assert p.returncode == 0 and not p.stderr, p.stdout + p.stderr
        return p.stdout


def split(only_a, only_b, both=0):
    """A against B and against C: the same verdicts for B and C."""
    return ([(Y, N, N)] * only_a + [(N, Y, Y)] * only_b + [(Y, Y, Y)] * both)


def run(tmp, verdicts, **kw):
    return Run(tmp, len(verdicts)).fill(verdicts, **kw).table()


def decision(out):
    return out[out.index("decision ("):] if "decision (" in out else ""


def against(out, other):
    """The four lines of the comparison of A with `other`."""
    return decision(out).split(f"{A} against {other}:\n")[1].split("\n")[:4]


def arm_of(out, item, arm):
    """The measure lines of one arm of one item, stripped."""
    block = out.split(MARK)[1].split(f"item {item}\n")[1].split(
        f"  {arm}:\n")[1]
    found = []
    for line in block.split("\n"):
        if not line.startswith("    "):
            break
        found.append(line.strip())
    return found


def has(name, out, *lines):
    for line in lines:
        check(f"{name}: {line.strip()}", line in out.split("\n"), out)


STAYS = "  The hierarchy stays"
RETIRED = "  The hierarchy is retired for `build-hex`"
NO_LARGE = ('  The hierarchy stays; the result is recorded as "no large difference '
            'in quality, no large saving"')


def test_a_wins_7_to_1(tmp):
    out = run(tmp, split(7, 1))
    equal("7 to 1: against B", against(out, B), [
        "  proven at the first pass by only one of the two: historical 7, "
        "build-solo 1",
        "  sign test, one-sided: n = 8, historical wins 7; p = (C(8,7) + C(8,8)) "
        "/ 2^8 = (8 + 1) / 256 = 0.0352 <= 0.05",
        "  cost of the first pass, judge excluded: build-solo 6800.00 / "
        "historical 8000.00 = 85%",
        STAYS])
    equal("7 to 1: against C", against(out, C)[3], STAYS)
    has("7 to 1", out, "decision (section 8.4, first pass only, over 8 counted "
        "item(s)):")


def test_3_to_2_cheap(tmp):
    out = run(tmp, split(3, 2), costs=(1000.0, 590.0, 850.0))
    equal("3 to 2, B at 59%", against(out, B)[1:], [
        "  sign test, one-sided: n = 5, historical wins 3; p = (C(5,3) + C(5,4) "
        "+ C(5,5)) / 2^5 = (10 + 5 + 1) / 32 = 0.5000 > 0.05",
        "  cost of the first pass, judge excluded: build-solo 2950.00 / "
        "historical 5000.00 = 59%",
        RETIRED])
    equal("3 to 2: C at 85% in the same run", against(out, C)[2:], [
        "  cost of the first pass, judge excluded: no-cepa 4250.00 / historical "
        "5000.00 = 85%",
        NO_LARGE])


def test_3_to_2_dear(tmp):
    out = run(tmp, split(3, 2))
    equal("3 to 2, B at 85%", against(out, B)[2:], [
        "  cost of the first pass, judge excluded: build-solo 4250.00 / "
        "historical 5000.00 = 85%",
        NO_LARGE])


def test_margins(tmp):
    for wins, losses, p, row in (
            (5, 0, "(1) / 32 = 0.0312 <= 0.05", STAYS),
            (4, 0, "(1) / 16 = 0.0625 > 0.05", NO_LARGE),
            (7, 2, "(36 + 9 + 1) / 512 = 0.0898 > 0.05", NO_LARGE),
            (9, 2, "(55 + 11 + 1) / 2048 = 0.0327 <= 0.05", STAYS),
            (0, 0, "(1) / 1 = 1.0000 > 0.05", NO_LARGE),
            (1, 7, "0.9961 > 0.05", NO_LARGE)):
        lines = against(run(tmp, split(wins, losses, both=1)), B)
        check(f"margin {wins} to {losses}",
              lines[1].endswith(p) and lines[3] == row, str(lines))


def test_margin_beats_cost(tmp):
    out = run(tmp, split(5, 0), costs=(1000.0, 100.0, 100.0))
    equal("a margin stays however cheap the other arm", against(out, B)[3], STAYS)


def test_build_record_counts(tmp):
    """`rebuild` stores the figure of the session it ran."""
    w = World(tmp)
    folder = w.root / "claude-config" / "projects" / "p"
    folder.mkdir(parents=True)
    (folder / "sess-1.jsonl").write_text("".join(json.dumps(
        {"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": n, "name": "Write",
             "input": {"file_path": "/w/tests/a.py"}}]}}) + "\n" for n in "12"))
    p = w.rebuild(env=w.env(CLAUDE_CONFIG_DIR=str(w.root / "claude-config")))
    equal("rebuild: tests rewritten in the record",
          (p.returncode, w.record().get("tests_rewritten")), (0, 1))


def test_rule_reads_the_first_pass_of_a(tmp):
    """The cost of A with its bounces would turn the row to retired."""
    r = Run(tmp)
    r.build("IT-1", A, cost=1000.0, judgeless_weighted_tokens=2000.0)
    r.build("IT-1", B, cost=850.0)
    r.build("IT-1", C, cost=850.0)
    out = r.table()
    equal("the first pass of A, not the session without the judge",
          against(out, B)[2:], [
              "  cost of the first pass, judge excluded: build-solo 850.00 / "
              "historical 1000.00 = 85%", NO_LARGE])
    equal("the comparisons in the order of CS-9",
          [line for line in decision(out).split("\n")
           if line.startswith("historical against")],
          ["historical against build-solo:", "historical against no-cepa:"])


def test_costs_as_written(tmp):
    """A record somebody edited: only a positive number is a cost."""
    for cost, shown in ((500, "500.00"), (0, "unknown"), ("9", "unknown")):
        r = Run(tmp)
        r.build("IT-1", A)
        r.build("IT-1", B, cost=cost)
        r.build("IT-1", C)
        out = r.table()
        equal(f"cost {cost!r}: printed", arm_of(out, "IT-1", B)[1].split(",")[0],
              f"weighted tokens: first pass {shown}")
        equal(f"cost {cost!r}: in the rule", "no decision:" in decision(out),
              shown == "unknown")


def test_refusals_of_a_redone_judgment(tmp):
    r = Run(tmp)
    ident = r.build("IT-1", A, None)
    blocked = json.dumps({"event": "proof_block"}) + "\n"
    for n, valid, refused in ((1, False, 2), (2, True, 1)):
        r.write(f"judgments/{ident}/{n}/judgment.json", {
            "valid": valid, "verdict": Y, "attempt": n,
            "build_head_commit": "0" * 40, "invalid_reasons": ["no"],
            "plugins": []})
        r.write(f"judgments/{ident}/{n}/telemetry/events-2027-01.jsonl",
                blocked * refused)
    # Not a file of events.
    r.write(f"judgments/{ident}/2/telemetry/refused.jsonl", blocked)
    equal("refusals of the judgment that gave the first pass",
          arm_of(r.table(), "IT-1", A)[-1],
          "proof-verdict-guard refusals in the first-pass judgment: 1")


def test_seventy(tmp):
    for cost, shown, row in ((700.0, "70%", RETIRED), (700.01, "70.001%", NO_LARGE),
                             (699.99, "69.999%", RETIRED)):
        lines = against(run(tmp, split(1, 1), costs=(1000.0, cost, 900.0)), B)
        check(f"seventy: {cost}", lines[2].endswith(f"= {shown}")
              and lines[3] == row, str(lines))


def test_c_against_b(tmp):
    said = ("  C is proven at first pass on as many items as B or more: recorded "
            "as the first measured answer to \"does Cepa's build flow pay beyond "
            "its gates\". It decides nothing by itself; it sets the next question.")
    for name, verdicts, b, c, line in (
            ("equal", [(Y, Y, Y), (Y, N, N)], 1, 1, said),
            ("more", [(Y, N, Y), (Y, N, N)], 0, 1, said),
            ("fewer", [(Y, Y, N), (Y, N, N)], 1, 0, "  does not apply: C is "
             "proven at first pass on fewer items than B")):
        out = decision(run(tmp, verdicts))
        equal(f"C against B, {name}", out.split("no-cepa against build-solo:\n")[1],
              f"  proven at the first pass: no-cepa {c}, build-solo {b}, of 2\n"
              f"{line}\n")


def test_needs_human_is_not_proven(tmp):
    out = run(tmp, [(Y, "needs-human", N)])
    equal("needs-human: against B", against(out, B)[0],
          "  proven at the first pass by only one of the two: historical 1, "
          "build-solo 0")
    equal("needs-human: shown", arm_of(out, "IT-1", B)[0],
          "first pass: needs-human (not proven); bounces: unknown; final: unknown "
          "(the chain was not run)")


def held(name, r, *missing):
    out = r.table()
    equal(f"{name}: no decision, with what is missing", decision(out), "".join(
        f"{line}\n" for line in (
            "decision (section 8.4, first pass only):", "no decision:",
            *(f"  - {m}" for m in missing))))
    check(f"{name}: no partial figure", "sign test" not in out
          and "judge excluded" not in out, out)
    return out


def test_unfinished(tmp):
    r = Run(tmp, 2).fill([(Y, N, N)])
    r.build("IT-2", A, cost=123.0)
    r.build("IT-2", B, None)
    out = held("unfinished", r, "item IT-2: build-solo lacks the judgment",
               "item IT-2: no-cepa lacks the build")
    check("unfinished: the measures of the judged arm are printed",
          "weighted tokens: first pass 123.00, with bounces 123.00"
          in arm_of(out, "IT-2", A), out)


def test_absent_arm(tmp):
    r = Run(tmp)
    r.build("IT-1", A)
    r.build("IT-1", B)
    held("absent arm", r, "item IT-1: no-cepa lacks the build")


def test_no_cost_of_a(tmp):
    r = Run(tmp)
    r.build("IT-1", A, first_pass_weighted_tokens=None,
            judgeless_weighted_tokens=None)
    r.build("IT-1", B)
    r.build("IT-1", C)
    out = held("old record", r, "item IT-1: historical lacks the cost of its "
               "first pass (a record made before `table` had the rule: rebuild it "
               "in another run)")
    has("old record", out, "    weighted tokens: first pass unknown, with bounces "
        "unknown")


def discard(r, item, arm):
    for n in (1, 2):
        ident = f"x-{item}-{n}"
        with open(r.dir / "key.jsonl", "a") as key:
            key.write(json.dumps({"id": ident, "config": arm}) + "\n")
        r.write(f"builds/{ident}.json", {
            "id": ident, "item": item, "valid": False, "invalid_reasons": ["no"],
            "redo_of": None if n == 1 else f"x-{item}-1"})


def test_discarded(tmp):
    r = Run(tmp, 2).fill([(Y, N, N)], costs=(1000.0, 500.0, 500.0))
    r.build("IT-2", A, N, 9000.0)
    r.build("IT-2", B, Y, 9000.0)
    discard(r, "IT-2", C)
    out = r.table()
    equal("discarded: out of both counts and sums", against(out, B)[0::2], [
        "  proven at the first pass by only one of the two: historical 1, "
        "build-solo 0",
        "  cost of the first pass, judge excluded: build-solo 500.00 / historical "
        "1000.00 = 50%"])
    has("discarded: the header counts what is counted", out,
        "decision (section 8.4, first pass only, over 1 counted item(s)):")
    check("discarded: no measures of it",
          "item IT-2\n" not in out.split(MARK)[1], out)


def test_nothing_counted(tmp):
    r = Run(tmp)
    discard(r, "IT-1", C)
    held("nothing counted", r, "no counted item")


def test_extra_arm(tmp):
    r = Run(tmp).fill([(Y, N, N)])
    r.build("IT-1", "toy", Y, 5.0)
    out = r.table()
    check("extra arm: measured", "weighted tokens: first pass 5.00, with bounces "
          "unknown" in arm_of(out, "IT-1", "toy"), out)
    check("extra arm: not in the rule", "toy" not in decision(out), out)
    r.build("IT-1", "other", None)
    check("extra arm not judged: the rule decides all the same",
          against(r.table(), B)[3] == NO_LARGE, r.table())


def test_first_of_two_builds(tmp):
    r = Run(tmp)
    r.build("IT-1", A, cost=1000.0)
    r.build("IT-1", B, Y, 600.0)
    r.build("IT-1", B, N, 990.0)
    r.build("IT-1", C)
    out = r.table()
    equal("two B builds: the first", against(out, B)[0::2], [
        "  proven at the first pass by only one of the two: historical 0, "
        "build-solo 0",
        "  cost of the first pass, judge excluded: build-solo 600.00 / historical "
        "1000.00 = 60%"])


def chain(r, ident, final, *costs):
    """The bounce chain of the build, one valid bounce per cost."""
    for n, cost in enumerate(costs, 1):
        r.write(f"builds/{ident}/bounces/{n}/bounce.json",
                {"weighted_tokens": cost})
    r.write(f"judgments/{ident}/bounces.json", {
        "id": ident, "bounces": len(costs), "final_verdict": final,
        "passes": [{"bounce": None}, *({"bounce": n}
                                       for n in range(1, len(costs) + 1))]})


def test_bounces(tmp):
    r = Run(tmp)
    a = r.build("IT-1", A, N, 1000.0, judgeless_weighted_tokens=1700.0)
    b = r.build("IT-1", B, N, 600.0)
    c = r.build("IT-1", C, N, 400.0)
    toy = r.build("IT-1", "toy", Y, 5.0)
    open_ = r.build("IT-1", "open", N, 7.0)
    r.write(f"judgments/{a}/bounces.json", {
        "bounces": 4, "final_verdict": Y, "passes": [{"bounce": None}]})
    chain(r, b, Y, 900.0, 1500.0)
    chain(r, c, None, 800.0)
    chain(r, toy, Y)
    chain(r, open_, None)
    out = r.table()
    for arm, first, cost in (
            (A, "bounces: 4; final: proven", "first pass 1000.00, with bounces "
             "1700.00"),
            (B, "bounces: 2; final: proven", "first pass 600.00, with bounces "
             "1500.00"),
            (C, "bounces: 1 so far; final: unknown (the chain is not finished)",
             "first pass 400.00, with bounces 800.00 (chain not finished)"),
            ("toy", "bounces: 0; final: proven", "first pass 5.00, with bounces "
             "5.00"),
            ("open", "bounces: 0 so far; final: unknown (the chain is not "
             "finished)", "first pass 7.00, with bounces unknown")):
        got = arm_of(out, "IT-1", arm)
        check(f"bounces of {arm}", got[0].endswith(first)
              and got[1] == f"weighted tokens: {cost}", str(got))
    check("bounces: the open chain does not hold the decision",
          against(out, C)[3] == RETIRED, out)


def client(tmp):
    """(a repo, base, head) with code, tests, docs, a binary, excluded paths, a
    rename and names with spaces."""
    repo = Path(tempfile.mkdtemp(dir=tmp))
    git(repo, "init", "-q", "-b", "main")

    def commit(files):
        for name, text in files.items():
            path = repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", "c")
        return git(repo, "rev-parse", "HEAD")

    base = commit({"src/old name.py": "a\nb\n"})
    (repo / "src/old name.py").unlink()
    code = commit({"src/new name.py": "a\nb\n", "src/Foo.java": "1\n2\n",
                   "src/test/java/Any.java": "t\n", "src/BarTest.java": "t\nt\n",
                   "BarTests.java": "t\n", "BarIT.java": "t\n",
                   "pkg/test_x.py": "t\n", "pkg/x_test.go": "t\n",
                   "web/a.test.ts": "t\n", "web/a.spec.ts": "t\n",
                   "web/__tests__/b.js": "t\n", "tests/c.py": "t\n",
                   "tests/how.md": "d\n", "README.md": "d\n", "n.txt": "d\n",
                   "a.adoc": "d\n", "NOTES.MD": "d\n", "img.bin": b"\0\1",
                   "docs/proof/x.yaml": "p\n", ".claude/y": "p\n",
                   "own/dir/z": "p\n"})
    docs = git(repo, "rev-parse", "HEAD")
    only_tests = commit({"tests/d.py": "t\nt\nt\n"})
    return repo, base, code, docs, only_tests


def test_diff(tmp):
    repo, base, code, docs, only_tests = client(tmp)
    r = Run(tmp, repo=repo)
    (r.dir / "excluded-paths.txt").write_text("own/dir\n")
    for arm, ends in ((A, (base, code)), (B, (docs, only_tests)),
                      (C, (base, "f" * 40))):
        r.build("IT-1", arm, repo=str(repo), base_commit=ends[0],
                head_commit=ends[1])
    r.build("IT-1", "gone", repo=str(repo / "nowhere"), base_commit=base,
            head_commit=code)
    out = r.table()
    equal("diff: excluded, docs and binary apart, a rename as two files",
          arm_of(out, "IT-1", A)[4:6], [
              "diff: +20 -2 lines in 19 file(s), 1 binary not counted",
              "test lines per code line: 11 / 4 = 2.75"])
    equal("diff: no code line added", arm_of(out, "IT-1", B)[4:6], [
        "diff: +3 -0 lines in 1 file(s)",
        "test lines per code line: no code line added (3 test line(s) added)"])
    for arm in (C, "gone"):
        equal(f"diff: {arm}, commit or repo gone", arm_of(out, "IT-1", arm)[4:6],
              ["diff: unknown", "test lines per code line: unknown"])


def test_measures(tmp):
    r = Run(tmp)
    a = r.build("IT-1", A, tests_rewritten=0, duration_s=754.4,
                plugins=[{"name": "common", "version": "2.0"},
                         {"name": "build-hex", "version": "1.0"}],
                claude_code_version="2.1.3", model="m-one")
    b = r.build("IT-1", B, tests_rewritten=3, duration_s=0.0, plugins=[])
    r.build("IT-1", C, cost=0.0)
    r.build("IT-1", "toy", plugins=[{"name": "bare", "version": None}])
    r.write(f"judgments/{a}/1/telemetry/events-2027-01.jsonl", "".join(
        json.dumps(e) + "\n" for e in (
            {"event": "proof_verdict", "verdict": "proven", "blocked": "tag"},
            {"event": "proof_verdict", "verdict": "proven"},
            {"event": "proof_verdict", "blocked": ""},
            {"event": "proof_block", "computed": "unproven"},
            {"event": "gate_block", "blocked": "other"})) + "cut {\n")
    r.write(f"judgments/{a}/1/telemetry/events-2027-02.jsonl", json.dumps(
        {"event": "proof_verdict", "blocked": "tag"}) + "\n")
    r.write(f"judgments/{b}/1/telemetry/other.jsonl", "")
    out = r.table()
    equal("measures: all known", arm_of(out, "IT-1", A)[2:4] +
          arm_of(out, "IT-1", A)[6:], [
              "wall time: 754.4 s (whole session, judge included)",
              "tests rewritten or removed: 0",
              "plugins: build-hex 1.0, common 2.0; Claude Code 2.1.3; model m-one",
              "proof-verdict-guard refusals in the first-pass judgment: 3"])
    equal("measures: zero is a figure", arm_of(out, "IT-1", B)[2:4] +
          arm_of(out, "IT-1", B)[6:], [
              "wall time: 0.0 s (first build)",
              "tests rewritten or removed: 3",
              "plugins: none; Claude Code unknown; model unknown",
              "proof-verdict-guard refusals in the first-pass judgment: 0"])
    equal("measures: a plugin without a version", arm_of(out, "IT-1", "toy")[6],
          "plugins: bare unknown; Claude Code unknown; model unknown")
    got = arm_of(out, "IT-1", C)
    equal("measures: unknown is never 0", got[1:4] + got[6:], [
        "weighted tokens: first pass unknown, with bounces unknown",
        "wall time: unknown (first build)",
        "tests rewritten or removed: unknown",
        "plugins: unknown; Claude Code unknown; model unknown",
        "proof-verdict-guard refusals in the first-pass judgment: unknown"])


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(6) as pool:
        for test, done in [(t, pool.submit(t, tmp)) for t in tests]:
            try:
                done.result()
            except Exception as e:
                check(f"{test.__name__} ran", False, f"{type(e).__name__}: {e}")
    print(f"{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
