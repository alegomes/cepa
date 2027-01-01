#!/usr/bin/env python3
"""`tests/eval/bench clean` removes the branches and leftover trees of a run only
after `table` wrote its result (CS-11 of docs/spec/bancada-de-medicao.md),
offline, over records written by hand and toy client repos.

The trees are made in the real /tmp/cepa-bench: every id is random, so no entry
of a real run is ever one of them.

    python3 tests/test_bench_clean.py
"""

import argparse
import contextlib
import errno
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from test_bench_blind_read import Client
from test_bench_rebuild import BENCH, FAILURES, check, equal, git
from test_bench_table import A, B, C, N, Y, Run

SCRATCH = Path("/tmp/cepa-bench")
MADE = []  # what the tests put outside their temporary directory


def repo_in(tmp):
    repo = Path(tempfile.mkdtemp(dir=tmp))
    git(repo, "init", "-q", "-b", "main")
    git(repo, "commit", "-qm", "base", "--allow-empty")
    return repo


def branch(repo, *names):
    """Branches with a commit of their own, which `branch -d` would refuse."""
    for name in names:
        git(repo, "checkout", "-q", "-b", name, "main")
        git(repo, "commit", "-qm", name, "--allow-empty")
    git(repo, "checkout", "-q", "main")


def branches(repo):
    return sorted(git(repo, "for-each-ref", "--format=%(refname:short)",
                      "refs/heads").split())


def entry(name, file=False):
    path = SCRATCH / name
    SCRATCH.mkdir(exist_ok=True)
    MADE.append(path)
    if file:
        path.write_text("x")
    else:
        path.mkdir()
    return path


class Bench(Run):
    """A run of one item, judged in the three arms, over a toy client repo."""

    def __init__(self, tmp, fill=True):
        repo = repo_in(tmp)
        super().__init__(tmp, repo=repo)
        # The ids of `Run.build` are b<n>: a random n makes them of nobody else.
        self.made = random.randrange(10**14, 10**15)
        first = self.made + 1
        self.ids = [f"b{first}", f"b{first + 1}", f"b{first + 2}"]
        if fill:
            self.fill([(Y, Y, Y)])

    def bench(self, *args, **env):
        return subprocess.run(
            [sys.executable, str(BENCH), *args, "--run", "r1"],
            env={**os.environ, "CEPA_BENCH_HOME": str(self.root),
                 "CEPA_TELEMETRY_DIR": str(self.root / "telemetry"), **env},
            capture_output=True, text=True, timeout=90)

    def relist(self, *repos):
        data = json.dumps({"run": "r1", "items": [
            {"id": f"IT-{n}", "repo": str(r)}
            for n, r in enumerate(repos, 1)]}).encode()
        (self.dir / "list.json").write_bytes(data)
        (self.dir / "list.sha256").write_text(hashlib.sha256(data).hexdigest())

    @property
    def result(self):
        return self.dir / "result.json"


def refused(name, p, *said):
    check(f"{name}: refused", p.returncode == 2 and p.stdout == ""
          and p.stderr.startswith("bench: refused: ")
          and all(s in p.stderr for s in said),
          f"{p.returncode} {p.stdout!r} {p.stderr!r}")


def load_bench():
    """The command as a module, for what only a stub inside it can make happen."""
    loader = importlib.machinery.SourceFileLoader("bench_of_clean", str(BENCH))
    module = importlib.util.module_from_spec(
        importlib.util.spec_from_loader(loader.name, loader))
    loader.exec_module(module)
    return module


@contextlib.contextmanager
def home_of(run):
    before = os.environ.get("CEPA_BENCH_HOME")
    os.environ["CEPA_BENCH_HOME"] = str(run.root)
    try:
        yield
    finally:
        os.environ.pop("CEPA_BENCH_HOME")
        if before is not None:
            os.environ["CEPA_BENCH_HOME"] = before


def cleaned(name, p, code=0):
    check(f"{name}: exit {code}", p.returncode == code,
          f"{p.returncode} {p.stdout!r} {p.stderr!r}")


def test_cs11(tmp):
    r = Bench(tmp)
    one, two = r.ids[:2]
    branch(r.repo, f"bench/{one}", f"bench/{two}", "feature/x")
    tree = entry(f"{one}-abcd_123")
    before = [f"bench/{one}", f"bench/{two}", "feature/x", "main"]
    refused("before the result", r.bench("clean"), "result.json",
            "bench table --run r1")
    equal("before the result: the branches stay", branches(r.repo), sorted(before))
    check("before the result: the tree stays", tree.is_dir(), str(tree))
    r.table()
    p = r.bench("clean")
    cleaned("after the result", p)
    equal("after the result", branches(r.repo), ["feature/x", "main"])
    check("after the result: the tree is gone", not tree.exists(), str(tree))
    equal("after the result: what is said", p.stdout.split("\n"), [
        f"{r.repo}: removed bench/{one}, bench/{two}",
        f"removed tree {tree.resolve()}", ""])
    check("the home and the scratch directory stay",
          r.result.is_file() and (r.dir / f"builds/{one}.json").is_file()
          and SCRATCH.is_dir(), str(r.dir))
    again = r.bench("clean")
    cleaned("twice", again)
    equal("twice: nothing to remove", (again.stdout, again.stderr),
          (f"{r.repo}: no branch of this run\n", ""))


def test_result(tmp):
    r = Bench(tmp)
    out = r.table()
    said = json.loads(r.result.read_text())
    equal("result: the printed table", said["table"] + "\n", out)
    check("result: with the decision", "decision (section 8.4" in said["table"],
          said["table"])
    kept = json.dumps({**said, "table": "kept"})
    r.result.write_text(kept)
    equal("result: the table printed is of now", r.table(), out)
    equal("result: same records, left as it is", r.result.read_text(), kept)
    r.write("excluded-paths.txt", "notes\n")
    r.table()
    check("result: other records, written again",
          json.loads(r.result.read_text())["table"] != "kept", r.result.read_text())
    none = (f"bench: refused: there is no readable result {r.result.resolve()}: "
            "run `bench table --run r1`, which writes it when the decision rule "
            "runs\n")
    for name, text in (("not JSON", "{"), ("a list", "[]"), ("empty", "{}"),
                       ("no digest", '{"table": "x"}'),
                       ("an empty digest", '{"records_sha256": ""}')):
        r.result.write_text(text)
        p = r.bench("clean")
        equal(f"result {name}: refused", (p.returncode, p.stdout, p.stderr),
              (2, "", none))
        r.table()
        check(f"result {name}: written again",
              "records_sha256" in r.result.read_text(), r.result.read_text())
    r.result.unlink()
    r.result.mkdir()
    p = r.bench("table")
    equal("result: written before anything is printed",
          (p.returncode, p.stdout), (2, ""))


def test_no_result(tmp):
    r = Bench(tmp, fill=False)
    r.build("IT-1", A)
    r.build("IT-1", B)
    out = r.table()
    check("no decision", "no decision:" in out, out)
    check("no decision: no result", not r.result.exists(), "")
    noise = r.bench("table", "--noise")
    cleaned("noise", noise)
    check("noise: no result", not r.result.exists(), "")

    # A judgment with no build record: the table is its header alone.
    r = Bench(tmp, fill=False)
    r.write("judgments/b0/1/judgment.json", {
        "valid": True, "plugins": [{"name": n, "version": "9"}
                                   for n in ("build-hex", "common")]})
    r.table()
    check("no build: no result", not r.result.exists(), "")

    r = Client(tmp, 4)
    r.draw("--seed", "1")
    check("blind read: no result", not (r.dir / "result.json").exists(), "")
    form = next(r.root.glob("*/out/form.md"))
    form.write_text(form.read_text().replace("answer: ", "answer: yes"))
    p = r.bench("--blind-answers", form)
    said = json.loads((r.dir / "result.json").read_text())["table"]
    check("blind answers: printed, and out of the result",
          p.returncode == 0 and p.stdout.startswith(said + "\n")
          and "blind read, outside" in p.stdout and "blind read" not in said,
          p.stdout + p.stderr)


def test_records_changed(tmp):
    r = Bench(tmp)
    one = r.ids[0]
    branch(r.repo, f"bench/{one}")

    def append(name):
        def change():
            path = r.dir / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "a") as f:
                f.write("\n")
        return change

    r.write(f"builds/{one}/bounces/1/bounce.json", {})

    def move():
        bounces = r.dir / f"builds/{one}/bounces"
        (bounces / "1").rename(bounces / "7")

    for name, change in (
            ("a build", append(f"builds/{one}.json")),
            ("a new build", append("builds/other.json")),
            ("a bounce", append(f"builds/{one}/bounces/1/bounce.json")),
            ("a bounce elsewhere", move),
            ("a judgment", append(f"judgments/{one}/1/judgment.json")),
            ("the chain", append(f"judgments/{one}/bounces.json")),
            ("the key", append("key.jsonl")),
            ("the excluded paths", append("excluded-paths.txt"))):
        # The records added are empty: `table` is not asked to read them.
        r.result.write_text("{}")
        (r.dir / "builds/other.json").unlink(missing_ok=True)
        (r.dir / f"judgments/{one}/bounces.json").unlink(missing_ok=True)
        r.table()
        change()
        refused(f"changed: {name}", r.bench("clean"), "changed",
                "bench table --run r1")
        equal(f"changed: {name}: the branch stays", branches(r.repo),
              [f"bench/{one}", "main"])
    r.write("excluded-paths.txt", "notes\n")
    r.table()
    r.write("excluded-paths.txt", "nodes\n")
    p = r.bench("clean")
    equal("changed: same size", (p.returncode, p.stdout, p.stderr),
          (2, "", "bench: refused: the records of the run changed since "
                  f"{r.result.resolve()} was written: run `bench table --run r1` "
                  "again\n"))
    (r.dir / "builds/other.json").unlink(missing_ok=True)
    r.table()
    r.write(f"builds/{one}/stream.jsonl", "log")
    r.write(f"judgments/{one}/1/stdout.log", "log")
    cleaned("logs are no record", r.bench("clean"))

    r = Bench(tmp)
    r.table()
    (r.dir / "list.json").write_text("{}")
    refused("a changed list", r.bench("clean"), "changed after it was frozen")


def test_written_during_the_table(tmp):
    """A record written while `table` reads leaves a result that is not of it."""
    r = Bench(tmp)
    module = load_bench()
    read = module.decision

    def decision(*args):
        said = read(*args)
        r.write("excluded-paths.txt", "late\n")
        return said

    module.decision = decision
    with home_of(r), contextlib.redirect_stdout(io.StringIO()):
        module.table(argparse.Namespace(
            run="r1", seed=None, blind_read=None, blind_answers=None,
            aggregate=False,
            noise=False))
    refused("written during the table", r.bench("clean"), "changed")


def test_unreadable_record(tmp):
    r = Bench(tmp)
    one = r.ids[0]
    branch(r.repo, f"bench/{one}")
    r.table()
    path = r.dir.resolve() / f"builds/{one}.json"
    path.chmod(0)
    p = r.bench("clean")
    path.chmod(0o644)
    equal("a record that cannot be opened: refused, named",
          (p.returncode, p.stdout, p.stderr),
          (2, "", f"bench: refused: cannot read {path}: [Errno 13] "
                  f"Permission denied: '{path}'\n"))
    equal("a record that cannot be opened: the branch stays", branches(r.repo),
          [f"bench/{one}", "main"])


def test_read_error(tmp):
    """Any error of the read, not only a denied one, names the record."""
    r = Bench(tmp)
    module = load_bench()
    path = r.dir / f"builds/{r.ids[0]}.json"
    read = Path.read_bytes
    failure = OSError(errno.EIO, os.strerror(errno.EIO), str(path))

    def read_bytes(self):
        if self == path:
            raise failure
        return read(self)

    Path.read_bytes = read_bytes
    try:
        module.records_digest(r.dir)
        said = "nothing raised"
    except Exception as e:
        said = (type(e).__name__, str(e))
    finally:
        Path.read_bytes = read
    equal("a read that fails: refused, named", said,
          ("Refused", f"cannot read {path}: {failure}"))


def test_not_a_refusal(tmp):
    """Only a refusal is taken as "no result" or "not listed": the rest gets out."""
    r = Bench(tmp)
    branch(r.repo, f"bench/{r.ids[0]}")
    r.table()

    def fail(*_):
        raise MemoryError

    module = load_bench()
    module.read_record = fail
    try:
        said = module.read_result(r.result)
    except MemoryError:
        said = "raised"
    equal("reading the result: another error is not no result", said, "raised")

    module = load_bench()
    run = module.git

    def git_of_module(repo, *args, env=None):
        if args[0] == "for-each-ref":
            raise OSError("no git")
        return run(repo, *args, env=env)

    module.git = git_of_module
    with home_of(r), contextlib.redirect_stdout(io.StringIO()), \
            contextlib.redirect_stderr(io.StringIO()):
        try:
            said = module.clean(argparse.Namespace(run="r1"))
        except OSError as e:
            said = str(e)
    equal("listing: another error ends the command", said, "no git")


def test_git_killed(tmp):
    """A git killed by a signal (a negative exit code) is a failure too."""
    r = Bench(tmp)
    one = r.ids[0]
    branch(r.repo, f"bench/{one}")
    r.table()
    for command, said in (
            ("rev-parse", "not a git repository, nothing removed there"),
            ("for-each-ref", "branches not listed: fatal: one fatal: two"),
            ("branch", f"bench/{one} not deleted: fatal: one fatal: two")):
        module = load_bench()
        run = module.git

        def git_of_module(repo, *args, env=None):
            if args[0] == command:
                return subprocess.CompletedProcess(
                    args, -9, "", "fatal: one\nfatal: two\n")
            return run(repo, *args, env=env)

        module.git = git_of_module
        out, err = io.StringIO(), io.StringIO()
        with home_of(r), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = module.clean(argparse.Namespace(run="r1"))
        equal(f"{command} killed: said, exit 1",
              (code, out.getvalue(), err.getvalue()),
              (1, "", f"{r.repo}: {said}\n"))
        equal(f"{command} killed: the branch stays", branches(r.repo),
              [f"bench/{one}", "main"])


def test_no_run(tmp):
    p = subprocess.run([sys.executable, str(BENCH), "clean"],
                       env={**os.environ, "CEPA_BENCH_HOME": tmp},
                       capture_output=True, text=True, timeout=90)
    check("no --run: the usage, exit 2",
          p.returncode == 2 and p.stdout == "" and p.stderr.startswith("usage: ")
          and "required: --run" in p.stderr,
          f"{p.returncode} {p.stdout!r} {p.stderr!r}")


def test_only_this_run(tmp):
    r = Bench(tmp)
    one, two, three = r.ids
    # A build killed before its record leaves only the directory of its logs.
    killed = f"k{random.randrange(10**14, 10**15)}"
    (r.dir / "builds" / killed).mkdir()
    (r.dir / f"builds/{one}.json.tmp").write_text("")
    gone = [f"bench/{one}", f"bench/{two}-2", f"bench/{two}-13",
            f"bench/{killed}"]
    # `-1` before the id is no bounce suffix: that one is at the end.
    kept = [f"bench/{one}-", f"bench/{one}-b", f"bench/{one}0", f"bench/{one}-2x",
            f"bench/-1{one}", f"bench/{one}-\u0662", "bench/zz", f"bench/old/{one}", f"feature/bench/{one}",
            f"{one}", "feature/x"]
    branch(r.repo, *gone, *kept[:-3], *kept[-2:])
    git(r.repo, "branch", kept[-3])
    # A symref of the run is removed, never what it points to.
    git(r.repo, "symbolic-ref", f"refs/heads/bench/{three}",
        "refs/heads/feature/x")
    hook = r.repo / ".git/hooks/reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch '{r.root}/hooked'\n")
    hook.chmod(0o755)
    trees = [entry(f"{one}-abc_1234"), entry(f"{one}-zzzz9999"),
             entry(f"{killed}-abcd1234")]
    # A session may leave its tree shut.
    (trees[0] / "shut/in").mkdir(parents=True)
    (trees[0] / "shut").chmod(0)
    others = [entry(f"{one}-b-abcd1234"), entry(f"{one}0-abcd1234"),
              entry(f"x{one}-abcd1234"), entry(one)]
    r.table()
    p = r.bench("clean")
    cleaned("only this run", p)
    equal("only this run: the branches left", branches(r.repo),
          sorted([*kept, "main"]))
    check("repo hooks do not run", not (r.root / "hooked").exists(), "")
    equal("only this run: its trees are gone",
          [t.exists() for t in trees], [False] * 3)
    equal("only this run: the others stay",
          [t.exists() for t in others], [True] * 4)
    said = p.stdout.split("\n")
    check("only this run: the other bench branches are said, once",
          f"{r.repo}: kept, not of this run: " + ", ".join(sorted(
              k for k in kept if k.startswith("bench/"))) in said, p.stdout)
    check("only this run: nothing else is named",
          "feature" not in p.stdout, p.stdout)


def test_repos(tmp):
    r = Bench(tmp)
    one, two = r.ids[:2]
    second, lost = repo_in(tmp), Path(tmp) / "no-such-repo"
    branch(r.repo, f"bench/{one}", f"bench/{two}")
    branch(second, f"bench/{one}", "feature/x")
    git(r.repo, "checkout", "-q", f"bench/{one}")
    # The result is of the records, not of the list: written before the relist.
    r.table()
    r.relist(lost, r.repo, second, r.repo)
    p = r.bench("clean")
    cleaned("checked out and gone", p, 1)
    equal("checked out: it stays, the rest goes", branches(r.repo),
          [f"bench/{one}", "main"])
    equal("the other repo is cleaned", branches(second), ["feature/x", "main"])
    check("checked out: reported in git's words",
          f"{r.repo}: bench/{one} not deleted: error: " in p.stderr, p.stderr)
    check("gone repo: reported",
          f"{lost}: not a git repository, nothing removed there" in p.stderr,
          p.stderr)
    equal("a repo of two items is tried once", p.stderr.count("not deleted"), 1)
    equal("each repo once", p.stdout.split("\n"), [
        f"{r.repo}: removed bench/{two}", f"{second}: removed bench/{one}", ""])

    r = Bench(tmp)
    only = repo_in(tmp)
    branch(only, f"bench/{r.ids[0]}")
    git(only, "checkout", "-q", f"bench/{r.ids[0]}")
    r.table()
    r.relist(only)
    p = r.bench("clean")
    cleaned("the only branch checked out", p, 1)
    equal("the only branch checked out: not said to be none", p.stdout, "")

    r = Bench(tmp)
    source, bare = repo_in(tmp), Path(tmp) / "bare.git"
    branch(source, f"bench/{r.ids[0]}")
    git(source, "clone", "-q", "--bare", str(source), str(bare))
    r.table()
    r.relist(bare)
    p = r.bench("clean")
    cleaned("a bare repo", p)
    equal("a bare repo is cleaned", (p.stdout, branches(bare)),
          (f"{bare}: removed bench/{r.ids[0]}\n", ["main"]))

    r = Bench(tmp)
    r.table()
    r.relist(lost)
    p = r.bench("clean")
    cleaned("a gone repo alone", p, 1)
    equal("a gone repo alone: said once, and nothing else", (p.stdout, p.stderr),
          ("", f"{lost}: not a git repository, nothing removed there\n"))


def test_listing_fails(tmp):
    r = Bench(tmp)
    one = r.ids[0]
    second = repo_in(tmp)
    branch(r.repo, f"bench/{one}")
    branch(second, f"bench/{one}")
    r.table()
    r.relist(r.repo, second)
    # `rev-parse --git-dir` still passes: only the listing of the refs fails.
    (r.repo / ".git/packed-refs").write_text("broken\n")
    p = r.bench("clean")
    cleaned("listing fails", p, 1)
    check("listing fails: reported in git's words",
          f"{r.repo}: branches not listed: fatal: " in p.stderr
          and "packed-refs" in p.stderr, p.stderr)
    equal("listing fails: not said to be none, the next repo is cleaned",
          p.stdout.split("\n"), [f"{second}: removed bench/{one}", ""])
    check("listing fails: the branch stays",
          (r.repo / f".git/refs/heads/bench/{one}").is_file(), str(r.repo))


def test_git_of_the_caller(tmp):
    """GIT_DIR of the caller, as inside a git hook, moves no git call."""
    r = Bench(tmp)
    one, two = r.ids[:2]
    other, plain = repo_in(tmp), Path(tempfile.mkdtemp(dir=tmp))
    branch(r.repo, f"bench/{one}", f"bench/{two}")
    # One of the two names only: a listing or a delete made here is seen.
    branch(other, f"bench/{one}")
    r.table()
    r.relist(plain, r.repo)
    p = r.bench("clean", GIT_DIR=str(other / ".git"))
    cleaned("GIT_DIR set", p, 1)
    check("GIT_DIR set: a directory that is no repo is said so",
          f"{plain}: not a git repository, nothing removed there" in p.stderr,
          p.stderr)
    equal("GIT_DIR set: the listed repo is cleaned", branches(r.repo), ["main"])
    equal("GIT_DIR set: the other repo is left alone", branches(other),
          [f"bench/{one}", "main"])
    equal("GIT_DIR set: what is said", p.stdout.split("\n"),
          [f"{r.repo}: removed bench/{one}, bench/{two}", ""])


def test_left_behind(tmp):
    r = Bench(tmp)
    one, two = r.ids[:2]
    stuck = entry(f"{one}-abcd1234", file=True)
    after = entry(f"{two}-abcd1234")
    # A link to nowhere is not followed, and stays.
    dangling = SCRATCH / f"{r.ids[2]}-abcd1234"
    dangling.symlink_to(Path(tmp) / "nowhere")
    MADE.append(dangling)
    reviewer = Path("/tmp") / f"proof-{two}"
    reviewer.mkdir()
    MADE.append(reviewer)
    r.table()
    p = r.bench("clean")
    cleaned("a tree that stays", p, 1)
    check("a tree that stays: warned, the rest goes",
          "could not be removed" in p.stderr and stuck.exists()
          and not after.exists() and str(stuck.resolve()) not in p.stdout,
          p.stdout + p.stderr)
    check("a link to nowhere: warned, not said to be removed",
          dangling.is_symlink()
          and str(SCRATCH.resolve() / dangling.name) not in p.stdout and f"{dangling.name} could not be removed" in p.stderr,
          p.stdout + p.stderr)
    check("the reviewer's tree of the id is asked for",
          f"warning: {reviewer} stayed" in p.stderr, p.stderr)


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    with tempfile.TemporaryDirectory() as tmp:
        try:
            for test in tests:
                try:
                    test(tmp)
                except Exception as e:
                    check(f"{test.__name__} ran", False,
                          f"{type(e).__name__}: {str(e)[:800]}")
        finally:
            for path in MADE:
                if path.is_dir():
                    for root, dirs, _ in os.walk(path):
                        for name in dirs:
                            os.chmod(os.path.join(root, name), 0o700)
                    shutil.rmtree(path, ignore_errors=True)
                else:
                    path.unlink(missing_ok=True)
    print(f"{len(FAILURES)} failure(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
