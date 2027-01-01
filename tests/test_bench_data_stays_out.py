#!/usr/bin/env python3
"""Client data does not enter the Cepa repo (CS-12 of
docs/spec/bancada-de-medicao.md): what `tests/eval/bench` writes stays out of
every tree of the repo, and `table --aggregate` prints nothing of the client.
Offline, over toy repos, a fake builder and a fake claude.

    python3 tests/test_bench_data_stays_out.py
"""

import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import test_bench_judge as judging
import test_bench_list as listing
from test_bench_rebuild import BENCH, CONFIG, FAILURES, REPO, World, check, equal, git
from test_bench_table import A, B, C, N, Y, Run, discard

RUN = "zqxrun"
TITLE = "aggregate of the run: counts and arithmetic only, no client data"
RULE = "decision (section 8.4, first pass only"
NOTHING = [f"{RULE}):", "no decision:"]
# What one fake session spends, as a transcript says it: 431 weighted tokens.
SPENT = {"input_tokens": 101, "output_tokens": 10, "cache_read_input_tokens": 1000,
         "cache_creation_input_tokens": 108,
         "cache_creation": {"ephemeral_5m_input_tokens": 48,
                            "ephemeral_1h_input_tokens": 60}}
TOTAL = {"m-big": {"inputTokens": 101, "outputTokens": 10,
                   "cacheReadInputTokens": 1000, "cacheCreationInputTokens": 108,
                   "cacheCreationEphemeral5mInputTokens": 48,
                   "cacheCreationEphemeral1hInputTokens": 60, "costUSD": 0.5}}


def status(repo):
    """The paths `git status` shows as new or changed in `repo`."""
    out = subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain", "--untracked-files=all",
         "-z", "--no-renames"], capture_output=True, text=True, check=True).stdout
    return {entry[3:] for entry in out.split("\0") if entry}


def leaked(repo, before, marks):
    """The paths outside tests/ that are new since `before`, or already there,
    and carry one of `marks` in their name or content. The marks are random:
    only this run can have written them, whatever else runs beside it."""
    found = []
    for name in sorted(status(repo) | before):
        if name.startswith("tests/"):
            continue
        path = repo / name
        try:
            data = path.read_bytes() if path.is_file() else b""
        except OSError:
            data = b""  # another test removed it
        if any(m in name or m.encode() in data for m in marks):
            found.append(name)
    return found


def transcript(w, session):
    """What the original session left: the transcript `historical` is read from
    and the run log beside the run record."""
    (w.config / "projects" / "p" / f"{session}.jsonl").write_text("".join(
        json.dumps(line) + "\n" for line in (
            {"type": "assistant", "message": {"id": "m1", "usage": SPENT}},
            {"type": "cost-state", "startTime": 1_800_000_000_000,
             "totalDuration": 5000, "totalCostUSD": 1.0, "modelUsage": TOTAL})))
    init = {"type": "system", "subtype": "init", "session_id": session,
            "claude_code_version": "2.1.358", "model": "model-x",
            "plugins": [{"name": "p1", "path": "/p1", "source": "p1@inline",
                         "version": "9"}]}
    with open(w.records / "2026-12-01-0800.log", "a") as log:
        log.write(json.dumps(init) + "\n")


def test_declared_red_test(tmp):
    """The red test CS-12 declares: every command for real, then neither the
    Cepa repo nor the aggregate holds anything of the client."""
    mark = secrets.token_hex(6)
    client = listing.World(tmp, "stays-out", repo=f"zqxclient-{mark}")
    items = [f"ZQXITEM-{n}-{mark}" for n in (1, 2)]
    commits = []
    for item in items:
        commits += client.deliver(item, session=f"sess-{item}",
                                  title=f"ZQXTEXT {n_of(item)} {mark}")
        transcript(client, f"sess-{item}")
    client.save()
    builder = World(tmp)
    builder.scenario.update(
        client=str(client.repo), solution=commits[-1],
        shell=[f"echo 'x = 2' > zqxcode-{mark}.py", "git add -A",
               "git -c user.name=b -c user.email=b@b commit -qm patch"])
    for arm in (B, C):
        builder.config(arm, CONFIG.format(python=sys.executable, fake=builder.fake))
    (builder.bin / "claude").write_text(judging.FAKE)
    (builder.bin / "claude").chmod(0o755)
    env = builder.env(CLAUDE_CONFIG_DIR=str(client.config), TZ="America/Sao_Paulo",
                      CEPA_TELEMETRY_DIR=str(builder.root / "telemetry"))
    scenario = Path(env["FAKE_SCENARIO"])

    def bench(*args, extra=None):
        # From the Cepa checkout: a write by a relative path would land there.
        p = subprocess.run([sys.executable, str(BENCH), *args, "--run", RUN],
                           cwd=REPO, env={**env, **(extra or {})},
                           capture_output=True, text=True, timeout=90)
        check(f"red test: {' '.join(args[:3])}: exit 0", p.returncode == 0,
              p.stdout + p.stderr)
        return p

    before = status(REPO)
    bench("list", "--repo", str(client.repo))
    # Verdicts per arm, on the first and on the second item.
    verdicts = {A: (Y, Y), B: (N, Y), C: (N, N)}
    ids = []
    for n, item in enumerate(items):
        for arm in (A, B, C):
            scenario.write_text(json.dumps(builder.scenario))
            out = bench("rebuild", item, "--config", arm, "--no-redo").stdout
            ident = out.split("id=")[1].split()[0] if "id=" in out else "none"
            ids.append(ident)
            judge = {
                "capture": str(builder.root / "judge.json"),
                "root": str(builder.root), "rc": 0,
                "events": [judging.init_event(
                    [judging.plugin("common"), judging.BUILTIN,
                     judging.plugin("build-hex")]), judging.HOOK_EVENT,
                    judging.DELEGATION, judging.RESULT_EVENT],
                "debug": f"Registered {judging.REGISTERED} hooks from 9 plugins\n",
                "files": {
                    f"docs/proof/{ident}.yaml": f"verdict: {verdicts[arm][n]}\n",
                    f".claude/acceptance/{ident}.yaml": "status: complete\n"}}
            scenario.write_text(json.dumps(judge))
            bench("judge", ident)
    full = bench("table").stdout
    aggregate = bench("table", "--aggregate")

    equal("red test: nothing of the client in the Cepa repo, outside tests/",
          leaked(REPO, before, [mark]), [])
    names = [client.repo.name, str(client.repo), *items, *ids, mark, "ZQX",
             "sess-", "bench/", *(c for sha in commits for c in (sha, sha[:7]))]
    check("red test: the full table does name them, so the absence means something",
          all(item in full for item in items), full)
    equal("red test: nothing of the client in the aggregate",
          [n for n in names if n in aggregate.stdout + aggregate.stderr], [])
    equal("red test: nothing on stderr", aggregate.stderr, "")
    equal("red test: the aggregate, whole", aggregate.stdout, "\n".join([
        TITLE, "items in the list: 2", "counted: 2", "discarded: 0",
        "not finished: 0",
        "historical: proven at the first pass: 2 of 2",
        "build-solo: proven at the first pass: 1 of 2",
        "no-cepa: proven at the first pass: 0 of 2",
        f"{RULE}, over 2 counted item(s)):",
        "historical against build-solo:",
        "  proven at the first pass by only one of the two: historical 1, "
        "build-solo 0",
        "  sign test, one-sided: n = 1, historical wins 1; p = (C(1,1)) / 2^1 = "
        "(1) / 2 = 0.5000 > 0.05",
        "  cost of the first pass, judge excluded: build-solo 862.00 / historical "
        "862.00 = 100%",
        '  The hierarchy stays; the result is recorded as "no large difference in '
        'quality, no large saving"',
        "historical against no-cepa:",
        "  proven at the first pass by only one of the two: historical 2, no-cepa "
        "0",
        "  sign test, one-sided: n = 2, historical wins 2; p = (C(2,2)) / 2^2 = "
        "(1) / 4 = 0.2500 > 0.05",
        "  cost of the first pass, judge excluded: no-cepa 862.00 / historical "
        "862.00 = 100%",
        '  The hierarchy stays; the result is recorded as "no large difference in '
        'quality, no large saving"',
        "no-cepa against build-solo:",
        "  proven at the first pass: no-cepa 0, build-solo 1, of 2",
        "  does not apply: C is proven at first pass on fewer items than B",
        ""]))


def n_of(item):
    return item.split("-")[1]


def test_the_detector(tmp):
    """The check of the red test sees what it is there to see."""
    repo = Path(tempfile.mkdtemp(dir=tmp))
    git(repo, "init", "-q")
    (repo / "kept.md").write_text("k\n")
    (repo / "tests").mkdir()
    (repo / "tests" / "t").write_text("t\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "c")
    before = status(repo)
    (repo / "docs").mkdir()
    (repo / "docs" / "new.md").write_text("has MARK1\n")
    (repo / "name-MARK1").write_text("x")
    (repo / "kept.md").write_text("MARK1 appended\n")
    (repo / "tests" / "new").write_text("MARK1")
    (repo / "other").write_text("of another test")
    equal("detector: new, renamed and changed files outside tests/",
          leaked(repo, before, ["MARK1"]), ["docs/new.md", "kept.md", "name-MARK1"])


def aggregate(r, *args):
    p = subprocess.run(
        [sys.executable, str(BENCH), "table", "--run", "r1", "--aggregate", *args],
        env={**os.environ, "CEPA_BENCH_HOME": str(r.root),
             "CEPA_TELEMETRY_DIR": str(r.root / "telemetry")},
        capture_output=True, text=True, timeout=90)
    return p


def said(name, r, head, tail):
    """The aggregate of `r`: exit 0, silent stderr, these first and last lines."""
    p = aggregate(r)
    lines = p.stdout.split("\n")
    equal(f"{name}: exit 0, silent stderr", (p.returncode, p.stderr), (0, ""))
    equal(f"{name}: the counts", lines[:8], [TITLE, *head])
    equal(f"{name}: the decision", lines[8:8 + len(tail)], tail)
    return p.stdout


def counts(listed, counted, lost, open_, proven):
    return [f"items in the list: {listed}", f"counted: {counted}",
            f"discarded: {lost}", f"not finished: {open_}",
            *(f"{arm}: proven at the first pass: {n} of {counted}"
              for arm, n in zip((A, B, C), proven))]


def test_unfinished_and_discarded(tmp):
    """One counted, two discarded (by an arm of the rule and by another), two
    unfinished: the reasons and the ids stay out."""
    r = Run(tmp, 5)
    for arm, verdict in ((A, Y), (B, Y), (C, "needs-human")):
        r.build("IT-1", arm, verdict)
    discard(r, "IT-2", C)
    # Judged in the three arms, and discarded all the same.
    for arm in (A, B, C):
        r.build("IT-3", arm, Y)
    discard(r, "IT-3", "acme-billing-arm")
    r.build("IT-4", A, Y)
    r.build("IT-4", B, None)
    r.build("IT-5", A, Y)
    r.build("IT-5", B, None)
    out = said("unfinished", r, counts(5, 1, 2, 2, (1, 1, 0)), [
        *NOTHING, "  - build-solo lacks the judgment: 2 item(s)",
        "  - no-cepa lacks the build: 2 item(s)", ""])
    equal("unfinished: no id, no arm outside the three, no reason",
          [n for n in ("IT-", "acme", " no\n", "invalid twice") if n in out], [])
    check("unfinished: no partial figure", "sign test" not in out, out)


def test_extra_arm(tmp):
    """A configuration of the run outside the three arms is neither named nor
    counted, and what it lacks does not unfinish an item."""
    r = Run(tmp).fill([(Y, N, N)])
    r.build("IT-1", "acme-corp", None)
    out = said("extra arm", r, counts(1, 1, 0, 0, (1, 0, 0)),
               [f"{RULE}, over 1 counted item(s)):"])
    check("extra arm: not named", "acme" not in out, out)


def test_nothing_counted(tmp):
    r = Run(tmp)
    discard(r, "IT-1", C)
    out = said("nothing counted", r, counts(1, 0, 1, 0, (0, 0, 0)),
               [*NOTHING, "  - no counted item", ""])
    equal("nothing counted: that is all", len(out.split("\n")), 12)


def test_no_cost(tmp):
    r = Run(tmp)
    r.build("IT-1", A, first_pass_weighted_tokens=None)
    r.build("IT-1", B)
    r.build("IT-1", C)
    said("no cost", r, counts(1, 1, 0, 0, (1, 1, 1)), [
        *NOTHING, "  - historical lacks the cost of its first pass (a record made "
        "before `table` had the rule: rebuild it in another run): 1 item(s)", ""])


def test_rows(tmp):
    """Each row of the rule, as the plain table says it."""
    for name, verdicts, cost, row in (
            ("stays", [(Y, N, N)] * 5, 850.0, "  The hierarchy stays"),
            ("retired", [(Y, Y, Y)], 590.0,
             "  The hierarchy is retired for `build-hex`"),
            ("C as B", [(Y, Y, Y)], 850.0,
             "  C is proven at first pass on as many items as B or more: ")):
        r = Run(tmp, len(verdicts)).fill(verdicts, costs=(1000.0, cost, cost))
        full, out = r.table(), aggregate(r).stdout
        check(f"row {name}: said", any(line.startswith(row)
                                       for line in out.split("\n")), out)
        equal(f"row {name}: the same lines as the table",
              out[out.index(RULE):], full[full.index(RULE):])


def test_writes_nothing(tmp):
    r = Run(tmp).fill([(Y, N, N)])

    def files():
        return sorted((str(p), p.is_file() and p.read_bytes())
                      for p in r.root.rglob("*"))

    before = files()
    equal("aggregate: exit 0", aggregate(r).returncode, 0)
    equal("aggregate: writes no result.json nor anything else", files(), before)


def test_gates(tmp):
    def refused(name, p, text):
        check(f"{name}: exit 2, nothing on stdout, says why",
              p.returncode == 2 and p.stdout == "" and text in p.stderr,
              f"{p.returncode} {p.stdout!r} {p.stderr!r}")

    r = Run(tmp)
    refused("no valid judgment", aggregate(r), "no valid judgment in")
    r.fill([(Y, N, N)])
    for other in (("--noise",), ("--blind-read", str(r.root / "f")),
                  ("--blind-answers", str(r.root / "f"))):
        refused(f"with {other[0]}", aggregate(r, *other), "not allowed with")
    refused("with --seed", aggregate(r, "--seed", "1"),
            "--seed goes with --blind-read")
    r.write("judgments/b1/1/judgment.json", {
        "valid": True, "verdict": Y, "attempt": 1, "build_head_commit": "0" * 40,
        "plugins": [{"name": "common", "version": "8"}]})
    refused("mixed judge versions", aggregate(r), "different versions of the judge")
    (r.dir / "list.json").write_text("{}")
    refused("a changed list", aggregate(r), "changed after it was frozen")


class Cepa:
    """A toy Cepa repo with a copy of `bench`: a main clone and two linked
    worktrees, the copy run from the first."""

    def __init__(self, tmp):
        self.root = Path(tempfile.mkdtemp(dir=tmp)).resolve()
        self.main = self.root / "cepa"
        (self.main / "tests" / "eval").mkdir(parents=True)
        shutil.copy(BENCH, self.main / "tests" / "eval" / "bench")
        (self.main / "common").mkdir()
        (self.main / "common" / "_vendor").symlink_to(REPO / "common" / "_vendor")
        git(self.main, "init", "-q", "-b", "main")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", "c")
        self.tree = self.root / "tree"
        self.other = self.root / "other tree"
        for path in (self.tree, self.other):
            git(self.main, "worktree", "add", "-q", "--detach", str(path))

    def bench(self, home, *args, run="r1", tree=None):
        return subprocess.run(
            [sys.executable, str((tree or self.tree) / "tests" / "eval" / "bench"),
             *(args or ("table",)), "--run", run],
            env={**os.environ, "CEPA_BENCH_HOME": str(home),
                 "PYTHONDONTWRITEBYTECODE": "1"},
            capture_output=True, text=True, timeout=60)

    def refused(self, name, home, path, *args, **kw):
        p = self.bench(home, *args, **kw)
        check(f"{name}: exit 2, names the tree",
              p.returncode == 2 and p.stdout == ""
              and p.stderr.startswith(f"bench: refused: {path} is inside a tree "
                                      "of the Cepa repo, "),
              f"{p.returncode} {p.stdout!r} {p.stderr!r}")

    def passes(self, name, home, **kw):
        """Past the check of the home: refused for the missing list only."""
        p = self.bench(home, **kw)
        check(f"{name}: taken", "there is no item list" in p.stderr, p.stderr)

    def clean(self):
        return [status(t) for t in (self.main, self.tree, self.other)
                if t.is_dir()] == [set(), set(), set()]


def test_home_in_a_tree(tmp):
    c = Cepa(tmp)
    (c.root / "link").symlink_to(c.other)
    commands = (("list", "--repo", str(c.main)), ("table",), ("clean",),
                ("judge", "x"), ("rebuild", "x", "--config", "historical"),
                ("rebuild", "--all"))
    for args in commands:
        c.refused(f"{args[0]} {args[1:2]}", c.tree / "h", c.tree / "h", *args)
    for name, home, path in (
            ("the checkout itself", c.tree, c.tree),
            ("the main clone", c.main / "h", c.main / "h"),
            ("another worktree", c.other / "h", c.other / "h"),
            ("through a link", c.root / "link" / "h", c.other / "h")):
        c.refused(name, home, path)
        c.refused(f"{name}: list", home, path, "list", "--repo", str(c.main))
    outside = c.root / "home"
    outside.mkdir()
    (outside / "r1").symlink_to(c.main / "tests")
    c.refused("the run folder a link into a tree", outside, c.main / "tests",
              "list", "--repo", str(c.main))
    c.refused("the home above a tree, the run its name", c.root, c.root / "cepa",
              "list", "--repo", str(c.main), run="cepa")
    check("refusals: nothing written in any tree", c.clean())
    # A name that only starts like a tree's is not in it.
    c.passes("a sibling of a tree", c.root / "cepa-home")
    # Every tree but the one the script is in can go without a `git worktree`.
    shutil.rmtree(c.other)
    c.passes("a worktree that is gone", c.root / "home2")
    moved = c.root / "moved"
    c.tree.rename(moved)
    c.refused("the checkout, moved by hand", moved / "h", moved / "h", tree=moved)


def test_git_of_the_caller(tmp):
    """`GIT_DIR` of the caller must not change whose trees are listed."""
    c = Cepa(tmp)
    elsewhere = c.root / "elsewhere"
    git(c.root, "init", "-q", str(elsewhere))
    p = subprocess.run(
        [sys.executable, str(c.tree / "tests" / "eval" / "bench"), "table", "--run",
         "r1"], env={**os.environ, "CEPA_BENCH_HOME": str(c.main / "h"),
                     "GIT_DIR": str(elsewhere / ".git")},
        capture_output=True, text=True, timeout=60)
    check("GIT_DIR of the caller: still refused",
          "is inside a tree of the Cepa repo" in p.stderr, p.stderr)


def test_trees_unknown(tmp):
    c = Cepa(tmp)
    (c.tree / ".git").write_text("gitdir: /nowhere\n")
    p = c.bench(c.root / "home")
    check("git cannot list the trees: exit 2",
          p.returncode == 2 and p.stderr.startswith(
              "bench: refused: cannot list the trees of the Cepa repo: "), p.stderr)
    # A copy that is no checkout has only its own directory.
    (c.tree / ".git").unlink()
    c.passes("no checkout: a path outside", c.root / "home")
    c.refused("no checkout: its own directory", c.tree / "h", c.tree / "h")


def test_blind_read_folder(tmp):
    """The folder of the blind read, in a tree other than the checkout."""
    from test_bench_blind_read import Client
    r = Client(tmp)
    c = Cepa(tmp)
    (c.root / "link").symlink_to(c.other)
    for name, folder in (("the main clone", c.main / "read"),
                         ("another worktree", c.other / "read"),
                         ("through a link", c.root / "link" / "read"),
                         ("the checkout", c.tree / "read")):
        p = c.bench(r.root, "table", "--blind-read", str(folder))
        check(f"blind read in {name}: exit 2",
              p.returncode == 2 and p.stdout == ""
              and "is inside this Cepa checkout or another tree of its repo ("
              in p.stderr, p.stderr)
    check("blind read: nothing written", c.clean() and not r.dir.joinpath(
        "blind-read.json").exists())


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    with tempfile.TemporaryDirectory() as tmp, ThreadPoolExecutor(6) as pool:
        for test, done in [(t, pool.submit(t, tmp)) for t in tests]:
            try:
                done.result()
            except Exception as e:
                check(f"{test.__name__} ran", False, f"{type(e).__name__}: {e}")
    # The imported helpers fail into lists of their own.
    FAILURES.extend(listing.FAILURES + judging.FAILURES)
    print(f"{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
