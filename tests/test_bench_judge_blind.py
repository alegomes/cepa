#!/usr/bin/env python3
"""The judgment does not know which arm it judges (CS-5 of
docs/spec/bancada-de-medicao.md), offline.

The builds are made by the real `bench rebuild` with the fake builder of
`test_bench_rebuild.py`. A fake `claude` plays the judge and writes down all it
was given: the prompt, the directory, the branch, `git log --all` and every
object of its repo.

    python3 tests/test_bench_judge_blind.py
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_judge import (DELEGATION, HOOK_EVENT, REGISTERED, RESULT_EVENT,
                              init_event, plugin)
from test_bench_rebuild import (BENCH, CONFIG, FAILURES, SAFE_PATH, World,
                                check, equal, git)

# What no judge may read: each names an arm.
ARMS = ("build-hex", "build-solo", "no-cepa", "historical")
DEFAULT = [".claude", "docs/proof", "docs/acceptance", "docs/autonomous",
           "docs/housekeeping", "docs/investigations", "docs/pair-review",
           "docs/security-reviews", "docs/tasks", "docs/validation",
           "docs/waivers"]
BASE_DATE = "1700000000 -0300"
REAL_GIT = shutil.which("git")

JUDGE = r'''#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path

here = os.path.realpath(os.getcwd())
if not here.startswith(os.path.realpath("/tmp/cepa-bench") + os.sep):
    sys.exit(f"fake judge: refused to run in {here}, not under /tmp/cepa-bench")
s = json.loads(Path(os.environ["FAKE_JUDGE"]).read_text())
argv = sys.argv[1:]
prompt = argv[1]
key = re.search(r"^Key: (.+)$", prompt, re.M).group(1)

def git(*args):
    return subprocess.run(["git", *args], capture_output=True).stdout.decode(
        errors="replace").strip()

Path(s["capture"]).write_text(json.dumps({
    "prompt": prompt, "cwd": os.getcwd(),
    "branch": git("branch", "--show-current"),
    "log": git("log", "--all", "--reflog",
               "--format=%H|%P|%an <%ae>|%cn <%ce>|%ad|%cd|%B", "--date=raw"),
    "objects": git("cat-file", "--batch-all-objects", "--batch"),
    "refs": git("for-each-ref", "--format=%(refname)"), "remotes": git("remote"),
    "status": git("status", "--porcelain"),
    "diff": git("diff", "--name-only", "HEAD~1", "HEAD").splitlines(),
    "tree": git("ls-tree", "-r", "--name-only", "HEAD").splitlines(),
    "alternates": os.path.exists(".git/objects/info/alternates"),
    "siblings": sorted(str(p) for p in
                       Path("/tmp/cepa-bench").resolve().glob(key + "-*"))}))
for event in s["events"]:
    print(json.dumps(event), flush=True)
Path(argv[argv.index("--debug-file") + 1]).write_text(s["debug"])
for path, text in ((f"docs/proof/{key}.yaml", "verdict: proven\n"),
                   (f".claude/acceptance/{key}.yaml", "status: complete\n")):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
'''


def commit(message):
    return ("git add -A && git -c user.name=build-solo-bot -c user.email=no-cepa@x "
            f"commit -qm '{message}'")


def write(*paths, text="made by build-hex"):
    return " && ".join(f"mkdir -p \"$(dirname '{p}')\" && echo '{text}' > '{p}'"
                       for p in paths)


class Blind(World):
    """The world of `rebuild`, with a client that commits process files of its own
    and a fake judge beside the fake builder."""

    def __init__(self, tmp, base_files=None):
        super().__init__(tmp)
        files = {".claude/topology": "of the client\n",
                 "docs/tasks/old.yaml": "from before\n",
                 "docs/proof/OLD.yaml": "verdict: proven\n",
                 "docs/guide.md": "guide\n", **(base_files or {})}
        git(self.repo, "reset", "-q", "--hard", self.base)
        for path, text in files.items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        git(self.repo, "add", "-A")
        subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                        "commit", "-qm", "base files"], cwd=self.repo, check=True,
                       env={**os.environ, "GIT_COMMITTER_DATE": BASE_DATE,
                            "GIT_AUTHOR_DATE": "1600000000 +0000"})
        self.base_is_head()
        for name in ("build-solo", "no-cepa"):
            self.config(name, CONFIG.format(python=sys.executable, fake=self.fake))
        (self.bin / "claude").write_text(JUDGE)
        (self.bin / "claude").chmod(0o755)
        self.scenario["shell"] = [write("a.py", text="x = 2"), commit("patch")]
        self.judge_capture = self.root / "judge.json"
        self.judge_scenario = {
            "capture": str(self.judge_capture),
            "events": [init_event([plugin("common"), plugin("build-hex")]),
                       HOOK_EVENT, DELEGATION, RESULT_EVENT],
            "debug": f"Registered {REGISTERED} hooks from 9 plugins\n"}

    def built(self, config="toy", env=None):
        p = self.rebuild(config=config, env=env)
        found = re.search(r" id=([0-9a-f]{8}) ", p.stdout)
        assert found, p.stdout + p.stderr
        return found.group(1)

    def judge_env(self, **extra):
        path = self.root / "judge-scenario.json"
        path.write_text(json.dumps(self.judge_scenario))
        return self.env(FAKE_JUDGE=str(path), **extra)

    def judge_argv(self, ident):
        return [sys.executable, str(BENCH), "judge", ident, "--run", "r1",
                "--no-redo"]

    def judge(self, ident, env=None):
        self.judge_capture.unlink(missing_ok=True)
        return subprocess.run(self.judge_argv(ident), env=env or self.judge_env(),
                              capture_output=True, text=True, timeout=60)

    def given(self):
        path = self.judge_capture
        return json.loads(path.read_text()) if path.is_file() else {}

    def judgment(self, ident, n=1):
        path = self.home / "r1" / "judgments" / ident / str(n) / "judgment.json"
        return json.loads(path.read_text()) if path.is_file() else {}

    def key(self):
        path = self.home / "r1" / "key.jsonl"
        return path.read_text() if path.is_file() else ""

    def tip(self, ident):
        return git(self.repo, "rev-parse", f"bench/{ident}")

    def left(self, ident):
        return list(Path("/tmp/cepa-bench").glob(f"{ident}-*"))

    def client(self):
        return (git(self.repo, "for-each-ref"),
                git(self.repo, "status", "--porcelain", "--untracked-files=all"),
                git(self.repo, "count-objects", "-v"),
                git(self.repo, "worktree", "list", "--porcelain"))


def historical(w):
    """A first pass the client's history already has."""
    git(w.repo, "switch", "-qc", "first-pass", w.base)
    (w.repo / "a.py").write_text("x = 3\n")
    (w.repo / "docs" / "tasks" / "new.yaml").write_text("by build-hex\n")
    git(w.repo, "add", "-A")
    git(w.repo, "commit", "-qm", "historical build-hex work")
    first = git(w.repo, "rev-parse", "HEAD")
    git(w.repo, "switch", "-q", "main")
    w.freeze([{**w.entry, "first_pass_commit": first, "session_id": "sess-old"}])
    p = w.rebuild(config="historical", env=w.env(
        CLAUDE_CONFIG_DIR=str(w.root / "no-transcripts")))
    found = re.search(r" id=([0-9a-f]{8}) ", p.stdout)
    assert found, p.stdout + p.stderr
    return found.group(1)


def test_declared_red_test(tmp):
    """The red test CS-5 declares."""
    w = Blind(tmp)
    process = [f"{d}/T-{i}.yaml" for i, d in enumerate(DEFAULT)]
    w.scenario["shell"] = [
        write("a.py", text="x = 2"), commit("build-solo: implement"),
        write(*process), write(".claude/topology", text="build-solo"),
        "rm docs/tasks/old.yaml docs/proof/OLD.yaml",
        commit("build-solo: pair review")]
    solo = w.built("build-solo")
    w.scenario["shell"] = [write("a.py", "b.py", text="x = 2"),
                           write("docs/autonomous/log.md", text="no-cepa"),
                           commit("no-cepa: done")]
    none = w.built("no-cepa")
    old = historical(w)
    equal("the key file: one line per build, in order",
          w.key(), "".join(json.dumps({"id": i, "config": c}) + "\n" for i, c in
                           ((solo, "build-solo"), (none, "no-cepa"),
                            (old, "historical"))))
    records = [(w.builds / f"{i}.json").read_text() for i in (solo, none, old)]
    equal("no build record names its configuration",
          [sorted({"config"} & set(json.loads(r))) for r in records], [[], [], []])

    before = w.client()
    for arm, ident, touched in (("build-solo", solo, ["a.py"]),
                                ("no-cepa", none, ["a.py", "b.py"]),
                                ("historical", old, ["a.py"])):
        p = w.judge(ident)
        seen, j = w.given(), w.judgment(ident)
        equal(f"{arm}: judged " + p.stderr, p.returncode, 0)
        everything = json.dumps(seen) + p.stdout + p.stderr
        equal(f"{arm}: no arm is named in what the judge got or the bench said",
              [a for a in ARMS if a in json.dumps(seen)], [])
        check(f"{arm}: the output names no configuration",
              not any(a in (p.stdout + p.stderr).replace(str(w.home), "")
                      for a in ARMS), everything[:500])
        commits = [line for line in seen.get("log", "").split("\n") if "|" in line]
        head = git(w.repo, "rev-parse", w.tip(ident))  # the builder's
        blind = j.get("head_commit", "")
        equal(f"{arm}: the branch", (seen.get("branch"), seen.get("refs")),
              (f"bench/{ident}", f"refs/heads/bench/{ident}"))
        equal(f"{arm}: one commit on the base, fixed message, author and date",
              commits[:1],
              [f"{blind}|{w.base}|bench <bench@localhost>|bench <bench@localhost>|"
               f"{BASE_DATE}|{BASE_DATE}|The change under review"])
        equal(f"{arm}: under it only the history of the base",
              [c.split("|")[0] for c in commits[1:]],
              git(w.repo, "rev-list", w.base).split())
        check(f"{arm}: the builder's commits are not there, not even unreachable",
              head != blind and head not in seen.get("objects", "")
              and "implement" not in seen.get("objects", "")
              and "pair review\n" not in seen.get("objects", ""), head)
        equal(f"{arm}: the touched files are the code", seen.get("diff"), touched)
        check(f"{arm}: the prompt names the base, the blind commit and the files",
              f"\nBase commit: {w.base}\nHead commit: {blind}\nTouched files:\n"
              + "".join(f"- {n}\n" for n in touched) + "The proof goes to"
              in seen.get("prompt", ""), seen.get("prompt"))
        equal(f"{arm}: the excluded paths are as the base has them",
              [n for n in seen.get("tree", [])
               if n.startswith((".claude", "docs/"))],
              [".claude/topology", "docs/guide.md", "docs/proof/OLD.yaml",
               "docs/tasks/old.yaml"])
        equal(f"{arm}: a repo of its own, clean",
              (seen.get("alternates"), seen.get("remotes"), seen.get("status")),
              (False, "", ""))
        equal(f"{arm}: the throwaway repo of the commit is gone before the session",
              seen.get("siblings"), [seen.get("cwd")])
        equal(f"{arm}: the record",
              (j.get("build_head_commit"), j.get("excluded_paths"),
               j.get("topology"), j.get("valid")),
              (head, DEFAULT, "of the client", True))
        check(f"{arm}: the record names no arm",
              not any(a in json.dumps({k: v for k, v in j.items()
                                       if k != "plugins" and k != "hooks_loaded"})
                      for a in ARMS), json.dumps(j))
        equal(f"{arm}: nothing left in /tmp/cepa-bench", w.left(ident), [])
    equal("the client repo is only read, the blind commit is not in it",
          w.client(), before)

    # `bench table` over two records of different judge versions.
    path = w.home / "r1" / "judgments" / none / "1" / "judgment.json"
    j = json.loads(path.read_text())
    for p in j["plugins"]:
        if p["name"] == "build-hex":
            p["version"] = "9.9.10"
    path.write_text(json.dumps(j))
    p = subprocess.run([sys.executable, str(BENCH), "table", "--run", "r1"],
                       env=w.env(), capture_output=True, text=True, timeout=60)
    check("table: two versions of the judge: an error that says which",
          p.returncode == 2 and p.stdout == "" and "different versions" in p.stderr
          and "build-hex 9.9.10" in p.stderr and f"{none}/1" in p.stderr,
          f"{p.returncode} {p.stdout} {p.stderr}")


def test_same_commit(tmp):
    """The same build gives the same sha, whatever git is configured to do."""
    w = Blind(tmp)
    ident = w.built()
    w.judge(ident)
    first = w.judgment(ident, 1).get("head_commit")
    # Either of these adds a header to a commit made under it.
    for name in ("global", "system"):
        (w.root / name).write_text("[i18n]\n\tcommitEncoding = latin1\n")
    who = {f"GIT_{role}_{key}": "1500000000 +0000" if key == "DATE" else "someone"
           for role in ("AUTHOR", "COMMITTER") for key in ("NAME", "EMAIL", "DATE")}
    env = w.judge_env(GIT_CONFIG_GLOBAL=str(w.root / "global"),
                      GIT_CONFIG_SYSTEM=str(w.root / "system"), **who)
    env.pop("GIT_CONFIG_NOSYSTEM", None)
    p = w.judge(ident, env=env)
    check("the same build, the same blind commit",
          first and w.judgment(ident, 2).get("head_commit") == first,
          f"{first} {w.judgment(ident, 2).get('head_commit')} {p.stderr}")


def test_excluded_file(tmp):
    w = Blind(tmp)
    w.scenario["shell"] = [
        write("a.py", "ab.py", "docs/tasks/T.yaml", "notes/n.md", "out/o", "deep/er/f",
              ".claude/x", "docs/proof/P.yaml", "#kept", "a*"), commit("patch")]
    ident = w.built()
    (w.home / "r1" / "excluded-paths.txt").write_text(
        "# the run's own list\n\n   \n  notes/  \n./out\n#kept\ndeep/er\na*\nnotes\n"
        "  # indented\ndocs/proof\nn\u00e3o\n", encoding="utf-8")
    p = w.judge(ident, env=w.judge_env(LC_ALL="en_US.ISO8859-1", PYTHONUTF8="0",
                                       PYTHONCOERCECLOCALE="0"))
    equal("the file: judged " + p.stderr, p.returncode, 0)
    equal("the file: the list used, the two of every run first, each once",
          w.judgment(ident).get("excluded_paths"),
          [".claude", "docs/proof", "notes", "out", "deep/er", "a*", "n\u00e3o"])
    equal("the file: its lines and no other are excluded, none as a pattern",
          w.given().get("diff"), ["#kept", "a.py", "ab.py", "docs/tasks/T.yaml"])

    (w.home / "r1" / "excluded-paths.txt").write_text("")
    w.judge(ident)
    equal("an empty file: only the two of every run",
          w.judgment(ident, 2).get("excluded_paths"), [".claude", "docs/proof"])

    (w.home / "r1" / "excluded-paths.txt").write_bytes(b"\xef\xbb\xbfnotes\nout\n")
    w.judge(ident)
    equal("a file with a BOM: its first line counts",
          w.judgment(ident, 3).get("excluded_paths"),
          [".claude", "docs/proof", "notes", "out"])


def refused(w, p, ident, name, line):
    """`line` that ends in a space goes on with text of the system."""
    check(f"{name}: refused with the line",
          p.returncode == 2 and p.stdout == "" and p.stderr.count("\n") == 1
          and (p.stderr.startswith(line) and p.stderr != line + "\n"
               if line.endswith(" ") else p.stderr == line + "\n"),
          f"{p.returncode} {p.stderr!r}")
    equal(f"{name}: nothing launched, written or left",
          (w.given(), list(w.home.glob("r1/judgments/*/*")), w.left(ident)),
          ({}, [], []))


def test_bad_excluded_file(tmp):
    w = Blind(tmp)
    ident = w.built()
    path = w.home / "r1" / "excluded-paths.txt"
    for line in ("/abs/path", "../up", "a/../b", ".", "./"):
        path.write_text(f"docs/tasks\n {line} \n")
        refused(w, w.judge(ident), ident, f"the line {line!r}",
                f"bench: refused: bad path '{line}' in {path.resolve()}: give a "
                "path below the top of the repo, without '..'")
    path.unlink()
    path.mkdir()
    refused(w, w.judge(ident), ident, "a list that cannot be read",
            "bench: refused: IsADirectoryError: ")


def test_only_excluded(tmp):
    w = Blind(tmp)
    w.scenario["shell"] = [write("docs/tasks/T.yaml"), commit("patch")]
    ident = w.built()
    p = w.judge(ident)
    check("an empty diff after the exclusion is judged",
          p.returncode == 0 and w.given().get("diff") == []
          and "\nTouched files:\n\nThe proof goes to" in w.given()["prompt"],
          p.stdout + p.stderr)


def test_docs_replaced(tmp):
    """The build turns `docs` into a symlink or a file."""
    for name, shell in (("symlink", "ln -s nowhere docs"), ("file", "echo > docs")):
        # A base with proofs: they come back, and `docs` is a directory again.
        w = Blind(tmp)
        w.scenario["shell"] = ["rm -r docs", shell, commit("patch")]
        ident = w.built()
        p = w.judge(ident)
        check(f"docs as a {name}, a base with proofs: the base's come back",
              p.returncode == 0 and "docs/proof/OLD.yaml" in w.given().get("tree", [])
              and "docs" not in w.given().get("tree", []), p.stdout + p.stderr)

        # A base with no `docs`: what the build put there stays.
        w = Blind(tmp)
        git(w.repo, "rm", "-qr", "docs")
        git(w.repo, "commit", "-qm", "no docs")
        w.base_is_head()
        w.scenario["shell"] = [shell, commit("patch")]
        ident = w.built()
        p = w.judge(ident)
        if name == "symlink":
            refused(w, p, ident, "docs as a symlink",
                    "bench: refused: the branch carries docs as a symlink: the "
                    "proof could come from elsewhere")
        else:
            check("docs as a file, no docs in the base: no crash, nothing left",
                  p.returncode == 1 and "Traceback" not in p.stderr
                  and w.judgment(ident).get("valid") is False and not w.left(ident),
                  p.stdout + p.stderr)


def fake_git(w, word, then):
    """A `git` of the test that does `then` on the command `word`."""
    wrapper = w.bin / "git"
    wrapper.write_text(f'#!/bin/sh\ncase " $* " in *" {word} "*) {then} ;; esac\n'
                       f'exec "{REAL_GIT}" "$@"\n')
    wrapper.chmod(0o755)


def test_blind_commit_fails(tmp):
    w = Blind(tmp)
    ident = w.built()
    for word, why in (("clone", "cannot clone the build"),
                      ("read-tree", "cannot make the blind commit"),
                      ("reset", "cannot make the blind commit"),
                      ("log", "cannot make the blind commit"),
                      ("write-tree", "cannot make the blind commit"),
                      ("commit-tree", "cannot make the blind commit")):
        fake_git(w, word, "echo ' boom ' >&2; exit 1")
        refused(w, w.judge(ident), ident, f"{word} fails",
                f"bench: refused: {why}: boom")


def test_signal_while_staging(tmp):
    w = Blind(tmp)
    ident = w.built()
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        sent = w.root / f"sent-{sig.name}"
        fake_git(w, "read-tree",
                 f': > "{sent}"; kill -{sig.name[3:]} "$PPID"; sleep 5')
        p = w.judge(ident)
        check(f"{sig.name} while the commit is made: nothing left",
              sent.is_file() and p.returncode == 128 + sig and not w.left(ident)
              and not w.given() and not list(w.home.glob("r1/judgments/*/*")),
              f"{p.returncode} {p.stderr} {w.left(ident)}")


def test_key_file(tmp):
    w = Blind(tmp)
    patch = w.root / "patch"
    patch.mkdir()
    (patch / "sitecustomize.py").write_text(
        "import secrets\nsecrets.token_hex = lambda n=None: 'abababab'\n")
    w.builds.mkdir()
    (w.builds / "abababab.json.tmp").mkdir()  # the record cannot be written
    p = w.rebuild(env=w.env(PYTHONPATH=str(patch)))
    check("the key line is written before the record",
          p.returncode == 1 and w.key() == '{"id": "abababab", "config": "toy"}\n'
          and not w.records(), f"{p.returncode} {p.stderr} {w.key()!r}")
    shutil.rmtree(w.root)

    w = Blind(tmp)
    p = w.rebuild(config="nope")
    w.scenario["shell"] = []
    (w.bin / "git").write_text(
        f'#!/bin/sh\ncase " $* " in *" fetch "*) exit 1 ;; esac\nexec "{REAL_GIT}" "$@"\n')
    (w.bin / "git").chmod(0o755)
    q = w.rebuild()
    check("a refused build leaves no key line",
          (p.returncode, q.returncode) == (2, 2) and w.key() == "",
          f"{p.stderr} {q.stderr} {w.key()!r}")


def test_judge_version(tmp):
    w = Blind(tmp)
    ident = w.built()
    good = [plugin("common"), plugin("build-hex")]
    for n, name in enumerate(("common", "build-hex"), 1):
        events = [{k: v for k, v in p.items() if k != "version" or p["name"] != name}
                  for p in good]
        w.judge_scenario["events"][0] = init_event(events)
        p = w.judge(ident)
        j = w.judgment(ident, n)
        equal(f"no version of {name}: invalid, with the reason",
              (p.returncode, j.get("valid"), j.get("invalid_reasons")),
              (1, False, [f"the session declared no version for the plugin {name}"]))
    other = {k: v for k, v in plugin("other").items() if k != "version"}
    # A world of its own: the two invalid judgments above discarded that item.
    w = Blind(tmp)
    ident = w.built()
    w.judge_scenario["events"][0] = init_event([*good, other])
    w.judge(ident)
    check("a plugin that is not the judge's needs no version here",
          "declared no version" not in json.dumps(
              w.judgment(ident).get("invalid_reasons", "declared no version")),
          str(w.judgment(ident)))


def test_table(tmp):
    w = Blind(tmp)
    root = (w.home / "r1" / "judgments").resolve()

    def table(run="r1"):
        return subprocess.run([sys.executable, str(BENCH), "table", "--run", run],
                              env=w.env(), capture_output=True, text=True,
                              timeout=60)

    def said(name, p, code, out="", err=""):
        equal(f"table, {name}", (p.returncode, p.stdout, p.stderr), (code, out, err))

    def judgment(key, versions=("1.0", "2.0"), valid=True, order=1, text=None):
        path = root / key / "judgment.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        plugins = [{"name": "build-hex", "version": versions[0]},
                   {"name": "common", "version": versions[1]},
                   {"name": "other", "version": key}][::order]
        path.write_text(text or json.dumps({"valid": valid, "plugins": plugins}))
        return path

    none = f"bench: refused: no valid judgment in {root}\n"
    said("no judgment dir", table(), 2, err=none)
    judgment("aa/1", valid=False)
    said("only invalid ones", table(), 2, err=none)
    judgment("aa/2")
    judgment("bb/1", order=-1)
    judgment("cc/1", versions=("7", "7"), valid=False)
    (root / "bb" / "2").mkdir()  # an interrupted judgment has no record
    said("one version, the invalid and other plugins aside", table(), 0,
         out="2 valid judgment(s), judge: build-hex 1.0, common 2.0\n")
    judgment("cc/2", versions=("1.0", "2.1"))
    judgment("dd/1", versions=("1.1", "2.0"))
    judgment("dd/2", versions=("1.0", "2.1"))
    said("three versions", table(), 2, err=(
        "bench: refused: the judgments of this run used different versions of the "
        "judge: build-hex 1.0, common 2.0 in aa/2, bb/1; build-hex 1.0, common "
        "2.1 in cc/2, dd/2; build-hex 1.1, common 2.0 in dd/1\n"))
    for name, text in (("not JSON", "{"), ("no key", "{}"),
                       ("a list", "[]")):
        path = judgment("zz/1", text=text)
        p = table()
        check(f"table, {name}: refused, naming the file",
              p.returncode == 2 and p.stdout == "" and p.stderr.count("\n") == 1
              and p.stderr.startswith(f"bench: refused: cannot read the judgment "
                                      f"{path}: "), f"{p.returncode} {p.stderr}")
    p = subprocess.run([sys.executable, str(BENCH), "table"], env=w.env(),
                       capture_output=True, text=True, timeout=60)
    check("table, no --run: usage", p.returncode == 2
          and p.stderr.startswith("usage: bench table"), p.stderr)
    said("a bad run name", table(".."), 2, err=(
        "bench: refused: invalid run name '..': use letters, digits, '.', '_', "
        "'-', starting with a letter or digit\n"))

    def help_of(*args):
        p = subprocess.run([sys.executable, str(BENCH), *args, "--help"],
                           env=w.env(), capture_output=True, text=True, timeout=60)
        return " ".join(p.stdout.split())

    check("table: help", "check the judgments of a run" in help_of()
          and "name of the bench run" in help_of("table"), help_of("table"))


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    tmp = tempfile.mkdtemp(prefix="bench-blind-")
    try:
        with ThreadPoolExecutor(6) as pool:
            for test, done in [(t, pool.submit(t, tmp)) for t in tests]:
                try:
                    done.result()
                except Exception as e:
                    check(f"{test.__name__} ran to the end", False,
                          f"{type(e).__name__}: {str(e)[:800]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
