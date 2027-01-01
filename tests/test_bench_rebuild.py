#!/usr/bin/env python3
"""`tests/eval/bench rebuild` (CS-3 of docs/spec/bancada-de-medicao.md), offline.

A fake builder plays the construction session: it records what it was given,
runs the shell lines of the scenario in the tree (a patch, commits) and writes
the stream, the debug log and `instructions.jsonl`. What only a real session
shows is in `tests/test_bench_rebuild_real_claude.py`.

    python3 tests/test_bench_rebuild.py
"""

import datetime
import hashlib
import importlib.util
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from importlib.machinery import SourceFileLoader
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "tests" / "eval" / "bench"
CONFIGS = REPO / "tests" / "eval" / "configs"
# No directory with a `claude` in it: a broken `bench` must not reach a real one.
SAFE_PATH = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                            if not os.path.exists(os.path.join(d, "claude")))
sys.dont_write_bytecode = True
_loader = SourceFileLoader("bench_under_test", str(BENCH))
bench = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("bench_under_test", _loader))
_loader.exec_module(bench)
FAILURES = []

FAKE = r'''#!/usr/bin/env python3
import json, os, subprocess, sys, time
from pathlib import Path

# Before anything else: a `bench` that is broken may launch this in a real repo.
here = os.path.realpath(os.getcwd())
if not here.startswith(os.path.realpath("/tmp/cepa-bench") + os.sep):
    sys.exit(f"fake builder: refused to run in {here}, not under /tmp/cepa-bench")

s = json.loads(Path(os.environ["FAKE_SCENARIO"]).read_text())
argv = sys.argv[1:]
git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True).stdout.strip()
everything = "".join(p.read_text(errors="replace") for p in Path(".git").rglob("*")
                     if p.is_file() and "objects" not in p.parts)
Path(s["capture"]).write_text(json.dumps({
    "started": time.time(), "argv": argv, "env": dict(os.environ), "cwd": os.getcwd(), "stdin": sys.stdin.read(),
    "pid": os.getpid(), "pgid": os.getpgid(0), "head": git("rev-parse", "HEAD"),
    "branch": git("branch", "--show-current"), "remotes": git("remote"),
    "refs": git("for-each-ref", "--format=%(refname)"),
    "subjects": git("log", "--all", "--reflog", "--format=%s"),
    "has_solution": subprocess.run(["git", "cat-file", "-e", s["solution"]],
                                   capture_output=True).returncode == 0,
    "names_client": s["client"] in everything,
    "fetch_head": os.path.exists(".git/FETCH_HEAD"),
    "hooks_dir": os.path.exists(".git/hooks"),
    "status": git("status", "--porcelain")}))
for line in s["shell"]:
    subprocess.run(["sh", "-c", line], check=True, stdout=subprocess.DEVNULL)

debug = Path(argv[argv.index("--debug-file") + 1])
if s["debug"] is not None:
    debug.write_text(s["debug"])
if s["instructions"] is not None:
    (debug.parent / "instructions.jsonl").write_text(
        s["instructions"].replace("{tree}", os.getcwd()).replace("{real}", here))
if "--settings" in argv and s.get("hook_inputs"):  # what Claude Code does
    settings = json.loads(argv[argv.index("--settings") + 1])
    command = settings["hooks"]["InstructionsLoaded"][0]["hooks"][0]["command"]
    for text in s["hook_inputs"]:
        subprocess.run(["sh", "-c", command], check=True, text=True,
                       input=text.replace("{tree}", here))
for event in s["events"]:
    print(json.dumps(event) if isinstance(event, dict) else event, flush=True)
print("fake stderr", file=sys.stderr)
if s.get("sleep"):
    child = subprocess.Popen(["sleep", str(s["sleep"])])
    Path(s["capture"] + ".child").write_text(str(child.pid))
    child.wait()
sys.exit(s["rc"])
'''


def check(name, ok, detail=""):
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


def equal(name, got, want):
    check(name, got == want, f"got  {got!r}\n       want {want!r}")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          cwd=str(cwd), capture_output=True, text=True,
                          check=True).stdout.strip()


HOOKS = ["p1:PreToolUse:guard.py", "p1:PreToolUse:other.sh"]
BUILTIN = {"name": "cowork", "path": "/builtin", "source": "cowork@builtin",
           "version": "1"}
HOOK_EVENT = {"type": "system", "subtype": "hook_started"}
USAGE = {
    # 100 + 5*10 + 0.1*1000 + 1.25*40 + 2*60 = 420
    "m-big": {"inputTokens": 100, "outputTokens": 10, "cacheReadInputTokens": 1000,
              "cacheCreationInputTokens": 100,
              "cacheCreationEphemeral5mInputTokens": 40,
              "cacheCreationEphemeral1hInputTokens": 60, "costUSD": 0.5,
              "contextWindow": 200000},
    # no split: the 8 are 5m writes. 1 + 1.25*8 = 11
    "m-small": {"inputTokens": 1, "cacheCreationInputTokens": 8},
}
RESULT = {"type": "result", "subtype": "success", "is_error": False,
          "total_cost_usd": 1.25, "modelUsage": USAGE}
WEIGHTED = 431.0

CONFIG = """\
plugins: [p2, p1]
model: model-x
command:
  - {python}
  - {fake}
  - "{{task}}"
  - --model
  - "{{model}}"
  - --cepa
  - "{{cepa}}"
  - --json
  - '{{"a": {{"b": "{{dir}}"}}}}'
  - --debug-file
  - "{{dir}}/debug.log"
  - ""
env:
  CEPA_AUTONOMOUS_RUN_ID: unattended
  BUILD_DIR: "{{dir}}/x"
  BRACES: "{{other}} {{model}}"
"""

ITEM_TEXT = "Add the discount\n\nkeep {dir} and {task} as written\n- AC1: works"
TASK = (
    "Implement this item in this repository.\n\n" + ITEM_TEXT + "\n\n"
    "The specification of the item is in docs/spec/a.md, in this repository.\n\n"
    "Red test declared for this item. Write it first, see it fail, and leave it "
    "passing:\ntests/test_a.py fails\n\n"
    "Nobody will answer questions: decide and go on. Commit your work on the "
    "current branch. Do not push.")


class World:
    """A toy client repo, a bench home, a configuration and a fake builder."""

    numbers = itertools.count(1)

    def __init__(self, tmp):
        self.root = Path(tmp).resolve() / f"w{next(World.numbers)}"
        self.repo = self.root / "client-shop"
        self.home = self.root / "home"
        self.configs = self.root / "configs"
        self.bin = self.root / "bin"
        self.capture = self.root / "capture.json"
        for d in (self.repo, self.home / "r1", self.configs, self.bin):
            d.mkdir(parents=True)
        self.fake = self.root / "fake.py"
        self.fake.write_text(FAKE)
        self.fake.chmod(0o755)
        for name, hooks in (("p1", {"PreToolUse": [{"hooks": [
                {"command": "bash /x/guard.py"}, {"command": "/x/other.sh -v"}]}]}),
                            ("p2", {}), ("p3", {})):
            manifest = self.root / "plugins" / name / ".claude-plugin"
            manifest.mkdir(parents=True)
            (manifest / "plugin.json").write_text(json.dumps({"hooks": hooks}))
        self.config("toy", CONFIG.format(python=sys.executable, fake=self.fake))
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text("ignored/\n")
        (self.repo / "a.py").write_text("x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "history")
        (self.repo / "keep.py").write_text("k = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "a.py").write_text("x = 'the delivered solution'\n")
        git(self.repo, "commit", "-qam", "delivered")
        self.solution = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "tag", "v1")
        self.entry = {"id": "IT-1", "repo": str(self.repo), "base_commit": self.base,
                      "item_text": ITEM_TEXT, "spec": "docs/spec/a.md",
                      "red_test": "tests/test_a.py fails"}
        self.freeze([self.entry])
        self.refs = self.ref_list()
        self.scenario = {
            "capture": str(self.capture), "solution": self.solution,
            "client": str(self.repo), "rc": 0,
            "shell": ["echo 'x = 2' > a.py",
                      "git -c user.name=b -c user.email=b@b commit -qam patch"],
            "events": ["not json", self.init("p1", "p2"), HOOK_EVENT, RESULT],
            "debug": "x\nRegistered 2 hooks from 9 plugins\n",
            "instructions": None,
        }

    def init(self, *names):
        return {"type": "system", "subtype": "init", "session_id": "sess-1",
                "claude_code_version": "2.1.358",
                "plugins": [BUILTIN, *[self.plugin(n) for n in names]]}

    def plugin(self, name):
        return {"name": name, "path": str(self.root / "plugins" / name),
                "source": f"{name}@inline", "version": "9"}

    def base_is_head(self):
        """What was just committed in the client is where the item starts."""
        self.solution = self.base = git(self.repo, "rev-parse", "HEAD")
        self.entry["base_commit"] = self.base
        self.freeze([self.entry])
        self.scenario["solution"] = "0" * 40
        self.refs = self.ref_list()

    def config(self, name, text):
        (self.configs / f"{name}.yaml").write_text(text)

    def freeze(self, items):
        data = json.dumps({"run": "r1", "items": items}).encode()
        (self.home / "r1" / "list.json").write_bytes(data)
        (self.home / "r1" / "list.sha256").write_text(
            hashlib.sha256(data).hexdigest())

    def env(self, **extra):
        path = self.root / "scenario.json"
        path.write_text(json.dumps(self.scenario))
        env = dict(os.environ)
        env.update(PATH=f"{self.bin}{os.pathsep}{SAFE_PATH}",
                   CEPA_BENCH_HOME=str(self.home), FAKE_SCENARIO=str(path),
                   CEPA_BENCH_CONFIGS=str(self.configs))
        env.update(extra)
        return env

    def argv(self, *extra, item="IT-1", config="toy", run="r1"):
        return [sys.executable, str(BENCH), "rebuild", item, "--run", run,
                "--config", config, "--no-redo", *extra]

    def rebuild(self, *extra, env=None, **kw):
        return subprocess.run(self.argv(*extra, **kw), env=env or self.env(),
                              capture_output=True, text=True, timeout=60,
                              input="what the caller had on stdin")

    @property
    def builds(self):
        return self.home / "r1" / "builds"

    def records(self):
        return sorted(self.builds.glob("*.json"))

    def record(self):
        found = self.records()
        return json.loads(found[0].read_text()) if len(found) == 1 else {}

    def captured(self):
        return json.loads(self.capture.read_text()) if self.capture.is_file() else {}

    def ref_list(self):
        return git(self.repo, "for-each-ref").splitlines()

    def new_refs(self):
        return [r for r in self.ref_list() if r not in self.refs]

    def show(self, spec):
        return git(self.repo, "show", spec)

    def untouched(self):
        """The main tree, index, HEAD and every ref that was there."""
        return (git(self.repo, "status", "--porcelain", "--untracked-files=all") == ""
                and git(self.repo, "symbolic-ref", "HEAD") == "refs/heads/main"
                and git(self.repo, "rev-parse", "HEAD") == self.solution
                and [r for r in self.ref_list() if r in self.refs] == self.refs
                and git(self.repo, "worktree", "list").count("\n") == 0
                and git(self.repo, "remote") == ""
                and not (self.repo / ".git" / "FETCH_HEAD").exists())

    def tree_gone(self):
        cwd = self.captured().get("cwd")
        return bool(cwd) and not os.path.lexists(cwd)


def dies(pid):
    """A killed orphan stays a zombie until the system reaps it."""
    end = time.monotonic() + 10
    while time.monotonic() < end:
        try:
            os.kill(pid, 0)
        except OSError:
            return True
        time.sleep(0.05)
    return False


def test_declared_red_test(tmp):
    """The red test CS-3 declares."""
    w = World(tmp)
    w.scenario["events"][1] = w.init("p1", "p2", "p3")
    p = w.rebuild()
    j = w.record()
    equal("extra plugin: exit 1", p.returncode, 1)
    equal("extra plugin: valid is false", j.get("valid"), False)
    equal("extra plugin: the reason", j.get("invalid_reasons"),
          ["the non-builtin plugins loaded are ['p1', 'p2', 'p3'], expected "
           "['p1', 'p2']"])
    check("extra plugin: the branch is published all the same",
          w.new_refs() and w.show(f"bench/{j.get('id')}:a.py") == "x = 2",
          p.stdout + p.stderr)

    w = World(tmp)
    env = w.env(CLAUDECODE="leak", CEPA_RUN="leak", CLAUDE_SESSION_ID="leak",
                CLAUDE_CODE_OAUTH_TOKEN="tok")
    p = w.rebuild(env=env)
    equal("right event: exit 0 " + p.stderr, p.returncode, 0)
    j = w.record()
    ident = j.get("id", "")
    check("the id is 8 hex digits",
          len(ident) == 8 and not set(ident) - set("0123456789abcdef"), ident)
    d = w.builds / ident
    head = git(w.repo, "rev-parse", f"bench/{ident}")
    check("the branch has the patch on top of the base",
          w.show(f"{head}:a.py") == "x = 2"
          and git(w.repo, "rev-parse", f"{head}^") == w.base)
    equal("the only new ref", [r.split()[-1] for r in w.new_refs()],
          [f"refs/heads/bench/{ident}"])
    check("main tree, index, HEAD, refs, remotes untouched", w.untouched())
    equal("the summary line", p.stdout,
          f"valid id={ident} item=IT-1 commits=1 dir={d}\n")
    equal("the session warns of nothing", p.stderr, "")
    exact = {
        "id": ident, "repo": str(w.repo), "base_commit": w.base,
        "branch": f"bench/{ident}", "item_text": ITEM_TEXT, "item": "IT-1",
        "redo_of": None, "valid": True, "invalid_reasons": [],
        "head_commit": head, "commits": [head], "leftover_commit": None,
        "session_id": "sess-1",
        "plugins": [{"name": n, "version": "9", "path": str(w.root / "plugins" / n)}
                    for n in ("p1", "p2")],
        "hooks_loaded": HOOKS, "hooks_registered": 2, "hook_runs": 1,
        "instructions": [],
        "claude_code_version": "2.1.358", "model": "model-x",
        "models": ["m-big", "m-small"],
        "tokens": {"m-big": {k: v for k, v in USAGE["m-big"].items()
                             if k != "contextWindow"},
                   "m-small": USAGE["m-small"]},
        "weighted_tokens": WEIGHTED, "cost_usd": 1.25,
        "tests_rewritten": None,  # the fake builder leaves no transcript
    }
    for key, value in exact.items():
        equal(f"record {key}", j.get(key, "<absent>"), value)
    equal("the key file says which configuration built the id",
          (w.home / "r1" / "key.jsonl").read_text(),
          json.dumps({"id": ident, "config": "toy"}) + "\n")
    equal("record: no other key", sorted(j),
          sorted([*exact, "started_at", "duration_s", "tree"]))
    check("record: started_at, duration_s",
          str(j.get("started_at", "")).endswith("+00:00")
          and isinstance(j.get("duration_s"), float))

    c = w.captured()
    equal("record: tree is where the session ran", j.get("tree"), c.get("cwd"))
    check("the tree is under /tmp/cepa-bench, named by the id alone",
          Path(c.get("cwd", "/")).parent == Path("/tmp/cepa-bench").resolve()
          and Path(c.get("cwd", "/")).name.startswith(f"{ident}-"), c.get("cwd"))
    check("the tree is removed", w.tree_gone())
    equal("the command, placeholders replaced in one pass", c.get("argv"),
          [TASK, "--model", "model-x", "--cepa", str(REPO), "--json",
           '{"a": {"b": "%s"}}' % d, "--debug-file", f"{d}/debug.log",
           ""])
    child = c.get("env", {})
    for key, value in (("BUILD_DIR", f"{d}/x"), ("BRACES", "{other} model-x"),
                       ("CEPA_AUTONOMOUS_RUN_ID", "unattended"),
                       ("CEPA_TELEMETRY_DIR", f"{d}/telemetry"),
                       ("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS", "1"),
                       ("CLAUDE_CODE_OAUTH_TOKEN", "tok"),
                       ("PATH", env["PATH"]), ("CLAUDECODE", None),
                       ("CEPA_RUN", None), ("CLAUDE_SESSION_ID", None)):
        equal(f"env {key}", child.get(key), value)
    equal("stdin is empty", c.get("stdin"), "")
    check("the session leads its own process group", c.get("pid") == c.get("pgid"))
    equal("the builder starts at the base", c.get("head"), w.base)
    equal("on a neutral branch, the only ref", (c.get("branch"), c.get("refs")),
          ("item", "refs/heads/item"))
    equal("with the history of the base only", sorted(c.get("subjects", "").split()),
          ["base", "history"])
    for key in ("has_solution", "names_client", "fetch_head", "hooks_dir"):
        equal(f"tree: {key}", c.get(key), False)
    equal("tree: no remote, clean", (c.get("remotes"), c.get("status")), ("", ""))
    check("stream, stderr and debug are kept",
          (d / "stream.jsonl").read_text().startswith("not json\n")
          and (d / "stderr.log").read_text() == "fake stderr\n"
          and (d / "debug.log").is_file())
    equal("the record is indented JSON", (w.builds / f"{ident}.json").read_text(),
          json.dumps(j, indent=2) + "\n")
    check("no half record is left", not list(w.builds.glob("*.tmp")))
    record, repo, base, tip = bench.load_build(w.home, "r1", ident)
    equal("judge's load accepts the record", (record, repo, base, tip),
          (j, w.repo, w.base, head))


def test_task_without_spec_or_red_test(tmp):
    whole = TASK.split("\n\n")
    spec = next(p for p in whole if p.startswith("The specification"))
    red = next(p for p in whole if p.startswith("Red test"))
    for name, changes, left_out in (
            ("no spec, no red test", {"spec": "", "red_test": ""}, (spec, red)),
            ("no spec", {"spec": ""}, (spec,)),
            ("no red test", {"red_test": ""}, (red,))):
        w = World(tmp)
        w.freeze([{**w.entry, **changes}])
        p = w.rebuild()
        equal(f"{name}: not named " + p.stderr, w.captured().get("argv", [None])[0],
              "\n\n".join(p for p in whole if p not in left_out))


def invalid(tmp, name, change, reasons, **expected):
    """An expected reason that ends in a space is only the beginning of the real
    one: text of the system has to follow. Any other is the whole reason."""
    w = World(tmp)
    change(w)
    p = w.rebuild()
    j = w.record()
    check(f"{name}: exit 1, INVALID", p.returncode == 1 and j.get("valid") is False,
          p.stdout + p.stderr)
    got = j.get("invalid_reasons", [])
    if callable(reasons):
        reasons = reasons(w, j)
    check(f"{name}: the reasons",
          len(got) == len(reasons)
          and all(g.startswith(r) and g != r if r.endswith(" ") else g == r
                  for g, r in zip(got, reasons)),
          f"{got} != {reasons}")
    deferred = ("not redone now (--no-redo): the next `bench rebuild` of item IT-1 "
                "with this configuration is the redo, and the last try")
    check(f"{name}: the summary, then each reason",
          p.stdout.split("\n")[1:-1] == [*(f"  - {r}" for r in got), deferred]
          and p.stdout.startswith("INVALID id="), p.stdout)
    for key, value in expected.items():
        equal(f"{name}: {key}", j.get(key, "<absent>"),
              value(w, j) if callable(value) else value)
    check(f"{name}: client untouched, tree removed",
          w.untouched() and w.tree_gone())


def event(index, value):
    return lambda w: w.scenario["events"].__setitem__(index, value)


def result(**changes):
    return event(3, {**RESULT, **changes})


def scenario(**changes):
    return lambda w: w.scenario.update(changes)


def commit(message="patch"):
    return f"git -c user.name=b -c user.email=b@b commit -qam {message}"


def published(w, j):
    return git(w.repo, "rev-parse", f"bench/{j.get('id')}")


def killed_builder(w):
    """The session ends by a signal after a whole stream."""
    wrap = w.root / "killed.py"
    wrap.write_text("import os, subprocess, sys\n"
                    f"subprocess.run([sys.executable, {str(w.fake)!r}, *sys.argv[1:]])\n"
                    "os.kill(os.getpid(), 9)\n")
    w.config("toy", CONFIG.format(python=sys.executable, fake=wrap))


def branch_named_bench(w):
    """No `bench/<id>` can be created next to it."""
    git(w.repo, "branch", "bench")
    w.refs = w.ref_list()


def with_rules(w):
    """A commit on top of the base that adds a CLAUDE.md, on no branch."""
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=w.repo,
                          input="rules\n", capture_output=True, text=True,
                          check=True).stdout.strip()
    listing = git(w.repo, "ls-tree", w.base) + f"\n100644 blob {blob}\tCLAUDE.md\n"
    tree = subprocess.run(["git", "mktree"], cwd=w.repo, input=listing, text=True,
                          capture_output=True, check=True).stdout.strip()
    return git(w.repo, "commit-tree", "-p", w.base, "-m", "rules", tree)


def unread(w, j, name):
    return f"cannot read {w.builds / j.get('id', '')}/{name} (no regular file there)"


# Deeper than any Python reads.
DEEP = "[" * 1_000_000 + "]" * 1_000_000
NO_USAGE = "no token usage in the result event"
NO_INIT = "no system/init event in the stream"
HOOK_DID_NOT_RUN = ("the base commit has a CLAUDE.md and no instruction file was "
                    "recorded: the InstructionsLoaded hook did not run")


def test_invalid(tmp):
    def plugins(*names):
        return lambda w: w.scenario["events"].__setitem__(1, w.init(*names))

    missing = "the non-builtin plugins loaded are {}, expected ['p1', 'p2']"
    cases = [
        ("exit code", scenario(rc=3), ["the session exited with code 3"], {}),
        ("killed by a signal", killed_builder, ["the session exited with code -9"],
         {}),
        ("a client branch named bench", branch_named_bench,
         lambda w, j: [f"the branch bench/{j.get('id')} was not published: "], {}),
        ("no event at all", scenario(events=[]),
         [NO_INIT, "the session ended without a result event", NO_USAGE,
          missing.format("[]"), "the session registered 2 hooks and the "
          "manifests declare 0"], {}),
        ("is_error not a boolean", result(is_error=1),
         ["the result event says `is_error`"], {}),
        ("no init", lambda w: w.scenario["events"].pop(1),
         [NO_INIT, missing.format("[]"), "the session registered 2 hooks and "
          "the manifests declare 0"], {"session_id": None, "hooks_loaded": []}),
        ("no result", lambda w: w.scenario["events"].pop(3),
         ["the session ended without a result event", NO_USAGE],
         {"tokens": {}, "weighted_tokens": 0, "cost_usd": None}),
        ("is_error", result(is_error=True), ["the result event says `is_error`"], {}),
        ("no usage", result(modelUsage={}), [NO_USAGE], {"tokens": {}}),
        ("everything wrong at once", lambda w: (
            w.freeze([{**w.entry, "base_commit": with_rules(w)}]),
            w.scenario.update(rc=3, debug=None, instructions='nope\n', shell=[
                "git checkout -q -b side", "echo 'x = 2' > a.py", commit("side"),
                "git checkout -q item"]),
            w.scenario.update(events=[
                w.init("p1"), DEEP, {**RESULT, "is_error": True, "modelUsage": {}}])),
         lambda w, j: ["the session exited with code 3", unread(w, j, "debug.log"),
          "a stream line is nested too deep to read",
          "the result event says `is_error`", NO_USAGE, missing.format("['p1']"),
          "the debug log has no `Registered N hooks` line",
          "a line of instructions.jsonl cannot be read", HOOK_DID_NOT_RUN,
          "commits not reachable from HEAD are on refs/heads/side"], {}),
        ("work left on a tag", scenario(shell=[
            "echo 'x = 2' > a.py", commit(), "git tag kept",
            "git reset -q --hard HEAD~1"]),
         ["commits not reachable from HEAD are on refs/tags/kept"],
         {"commits": []}),
        ("is_error and no usage", result(is_error=True, modelUsage={}),
         ["the result event says `is_error`", NO_USAGE], {}),
        ("usage of any shape", result(
            modelUsage={"a": 5, "b": {"inputTokens": "9", "outputTokens": True,
                                      "cacheReadInputTokens": -1,
                                      "cacheCreationInputTokens": float("nan"),
                                      "costUSD": float("inf")}},
            total_cost_usd="x"),
         [NO_USAGE], {"tokens": {"a": {}, "b": {}}, "weighted_tokens": 0,
                      "cost_usd": None, "models": ["a", "b"]}),
        ("usage not an object", result(modelUsage=[1]),
         ["`modelUsage` of the result event is not an object", NO_USAGE], {}),
        ("a huge number", result(modelUsage={"a": {"inputTokens": 10 ** 400}}),
         [NO_USAGE], {"tokens": {"a": {}}}),
        ("plugin missing", plugins("p1"), [missing.format("['p1']")], {}),
        ("a plugin loaded twice", plugins("p1", "p1", "p2"),
         [missing.format("['p1', 'p1', 'p2']"), "the session registered 2 hooks and "
          "the manifests declare 4"],
         {}),
        ("a plugin with no name", lambda w: w.scenario["events"][1]["plugins"].append(
            {"path": str(w.root / "plugins" / "p3")}),
         [missing.format("['None', 'p1', 'p2']")], {}),
        ("plugins not a list", lambda w: w.scenario["events"][1].update(plugins=5),
         ["`plugins` of system/init is not a list of objects",
          missing.format("[]"), "the session registered 2 hooks and the "
          "manifests declare 0"], {}),
        ("registered count", scenario(debug="Registered 1 hooks from 9 plugins\n"),
         ["the session registered 1 hooks and the manifests declare 2"],
         {"hooks_loaded": [], "hooks_registered": 1}),
        ("no hook ran", lambda w: w.scenario["events"].pop(2),
         ["no hook_started event: the hooks did not run"], {}),
        ("lines nested too deep", lambda w: w.scenario["events"].extend([DEEP, DEEP]),
         ["a stream line is nested too deep to read"], {}),
        ("no debug log", scenario(debug=None),
         lambda w, j: [unread(w, j, "debug.log"),
                       "the debug log has no `Registered N hooks` line"], {}),
        ("instructions outside", scenario(
            instructions='{"file_path": "{tree}/CLAUDE.md"}\n'
                         '{"file_path": "/etc/CLAUDE.md"}\n'
                         '{"file_path": "{tree}/../x.md"}\n'),
         lambda w, j: ["instructions loaded from outside the tree: /etc/CLAUDE.md",
                       "instructions loaded from outside the tree: "
                       f"{j.get('tree')}/../x.md"],
         {"instructions": lambda w, j: [f"{j.get('tree')}/CLAUDE.md",
                                        "/etc/CLAUDE.md",
                                        f"{j.get('tree')}/../x.md"]}),
        ("instructions by a relative path", scenario(
            instructions='{"file_path": "CLAUDE.md"}\n'),
         ["instructions loaded from outside the tree: CLAUDE.md"], {}),
        ("instructions of a directory next to the tree", scenario(
            instructions='{"file_path": "{tree}-other/CLAUDE.md"}\n'),
         lambda w, j: ["instructions loaded from outside the tree: "
                       f"{j.get('tree')}-other/CLAUDE.md"], {}),
        ("instructions outside, in the order they were loaded", scenario(
            instructions='{"file_path": "/z.md"}\n{"file_path": "/etc/a.md"}\n'
                         'nope\n'),
         ["instructions loaded from outside the tree: /z.md",
          "instructions loaded from outside the tree: /etc/a.md",
          "a line of instructions.jsonl cannot be read"],
         {"instructions": ["/z.md", "/etc/a.md"]}),
        ("instructions outside after a line that cannot be read", scenario(
            instructions='nope\n{"file_path": "/etc/CLAUDE.md"}\n'),
         ["a line of instructions.jsonl cannot be read",
          "instructions loaded from outside the tree: /etc/CLAUDE.md"],
         {"instructions": ["/etc/CLAUDE.md"]}),
        ("instructions that cannot be read", scenario(
            instructions='nope\n[1]\n{"file_path": 5}\n{}\n'
                         '{"file_path": "a\\u0000"}\n' + "[" * 100000 + "\n"),
         ["a line of instructions.jsonl cannot be read"], {"instructions": []}),
        ("instructions.jsonl a dangling link", scenario(shell=[
            'ln -s /nonexistent "${BUILD_DIR%/x}/instructions.jsonl"']),
         lambda w, j: [unread(w, j, "instructions.jsonl")], {"instructions": []}),
        ("instructions.jsonl not UTF-8", scenario(shell=[
            "printf '\\377\\n' > \"${BUILD_DIR%/x}/instructions.jsonl\""]),
         ["a line of instructions.jsonl cannot be read"], {"instructions": []}),
        ("instructions.jsonl a directory",
         scenario(shell=['mkdir "${BUILD_DIR%/x}/instructions.jsonl"',
                         "echo 'x = 2' > a.py", commit()]),
         lambda w, j: [unread(w, j, "instructions.jsonl")], {"instructions": []}),
        ("HEAD elsewhere", scenario(shell=[
            "git checkout -q --orphan z", commit("orphan")]),
         ["HEAD does not descend from the base commit",
          "commits not reachable from HEAD are on refs/heads/item"],
         {"head_commit": published}),
        ("HEAD elsewhere and a lock", scenario(shell=[
            "git checkout -q --orphan z", commit("orphan"), "mkdir .git/index.lock"]),
         ["HEAD does not descend from the base commit",
          "cannot remove .git/index.lock: ",
          "commits not reachable from HEAD are on refs/heads/item"], {}),
        ("HEAD before the base", scenario(shell=["git reset -q --hard HEAD~1"]),
         ["HEAD does not descend from the base commit"],
         {"commits": [], "head_commit": published}),
        ("HEAD unborn", scenario(shell=["git checkout -q --orphan z",
                                        "git rm -rfq ."]),
         lambda w, j: ["HEAD does not descend from the base commit",
                       f"the branch bench/{j.get('id')} was not published: "],
         {"head_commit": None}),
        ("no .git left", scenario(shell=["rm -rf .git"]),
         lambda w, j: ["the tree is no longer a git repository",
                       f"the branch bench/{j.get('id')} was not published: "
                       "no repository to publish from"],
         {"head_commit": None, "commits": [], "leftover_commit": None}),
        ("a tree nobody can read", scenario(shell=["chmod 0 ."]),
         lambda w, j: ["the tree is no longer a git repository",
                       f"the branch bench/{j.get('id')} was not published: "
                       "no repository to publish from"],
         {"head_commit": None}),
        ("index.lock a directory", scenario(shell=[
            "echo 'x = 2' > a.py", commit(), "echo new > n.py",
            "mkdir .git/index.lock"]),
         ["cannot remove .git/index.lock: ",
          "the uncommitted work could not be committed: "],
         {"head_commit": published, "leftover_commit": None}),
        ("index.lock in a read-only .git", scenario(shell=[
            "echo new > n.py", "touch .git/index.lock", "chmod a-w .git"]),
         ["cannot remove .git/index.lock: PermissionError",
          "the uncommitted work could not be committed: "],
         {"head_commit": published}),
        ("work left on a side branch", scenario(shell=[
            "git checkout -q -b side", "echo 'x = 2' > a.py", commit("side"),
            "git branch side2", "git checkout -q item"]),
         ["commits not reachable from HEAD are on refs/heads/side, "
          "refs/heads/side2"], {"commits": [], "head_commit": published}),
        ("work left in a stash", scenario(shell=[
            "echo 'x = 2' > a.py",
            "git -c user.name=b -c user.email=b@b stash -q"]),
         ["commits not reachable from HEAD are on refs/stash"], {}),
        ("a repo inside the tree", scenario(shell=[
            "git init -q sub", "cd sub && git -c user.name=b -c user.email=b@b "
            "commit -q --allow-empty -m inner"]),
         ["gitlink added by the build, its files are not in the branch: sub"],
         {"head_commit": published}),
        ("several repos inside the tree", scenario(shell=[
            f"git init -q s{n} && git -C s{n} -c user.name=b -c user.email=b@b "
            "commit -q --allow-empty -m inner" for n in range(6)]),
         ["gitlink added by the build, its files are not in the branch: "
          f"s{n}" for n in range(6)], {}),
        ("repos whose names git would quote", scenario(shell=[
            f"git init -q '{name}' && git -C '{name}' -c user.name=b "
            "-c user.email=b@b commit -q --allow-empty -m inner"
            for name in ("a\tb", "módulo")]),
         ["gitlink added by the build, its files are not in the branch: "
          + name for name in ("a\tb", "módulo")], {}),
        ("work that cannot be committed", scenario(shell=[
            "echo new > n.py", "chmod -R a-w .git/objects"]),
         ["the uncommitted work could not be committed: "],
         {"leftover_commit": None, "commits": [], "head_commit": published}),
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda c: invalid(tmp, c[0], c[1], c[2], **c[3]), cases))


def test_hook_shapes(tmp):
    """A configuration with no plugin, or with plugins that have no hook."""
    for name, plugins, registered, valid in (
            ("no plugin, 0 hooks", [], 0, True),
            ("plugins with no hook, 0 hooks", ["p2", "p3"], 0, True),
            ("no plugin, 3 hooks", [], 3, False)):
        w = World(tmp)
        w.config("toy", CONFIG.format(python=sys.executable, fake=w.fake)
                 .replace("[p2, p1]", json.dumps(plugins)))
        w.scenario["events"] = [w.init(*plugins), RESULT]  # no hook_started
        w.scenario["debug"] = f"Registered {registered} hooks from 7 plugins\n"
        p = w.rebuild()
        j = w.record()
        equal(f"{name}: valid", j.get("valid"), valid)
        equal(f"{name}: hooks", (j.get("hooks_loaded"), j.get("hooks_registered")),
              ([], registered))
        equal(f"{name}: exit", p.returncode, 0 if valid else 1)


def test_instructions_inside(tmp):
    w = World(tmp)
    w.scenario["instructions"] = (
        '{"file_path": "{tree}/CLAUDE.md", "memory_type": "Project"}\n\n  \n\f\n'
        '{"file_path": "{real}/sub/CLAUDE.md"}\n'
        '{"file_path": "{tree}/CLAUDE.md"}\n'
        '{"file_path": "{tree}/a\u2028b.md"}\n')  # raw: legal inside JSON
    p = w.rebuild()
    j = w.record()
    equal("instructions of the tree: valid, each once " + p.stdout,
          (p.returncode, j.get("instructions")),
          (0, [f"{j.get('tree')}/CLAUDE.md",
               f"{os.path.realpath(j.get('tree', ''))}/sub/CLAUDE.md",
               f"{j.get('tree')}/a\u2028b.md"]))


def test_commits(tmp):
    w = World(tmp)
    w.scenario["shell"] = [
        "echo 'x = 2' > a.py", commit("one"), "echo 'x = 3' > a.py", commit("two"),
        "git config status.showUntrackedFiles no", "git config commit.gpgsign true",
        "git config gpg.program false", "git config user.name someone",
        "printf '#!/bin/sh\\nexit 1\\n' > hook; mkdir -p .git/hooks",
        "mv hook .git/hooks/pre-commit; chmod +x .git/hooks/pre-commit",
        "echo left > left.py", "echo 'k = 2' > keep.py", "mkdir ignored",
        "echo no > ignored/no", "touch .git/index.lock"]
    env = w.env(GIT_AUTHOR_NAME="someone", GIT_COMMITTER_EMAIL="s@s")
    p = w.rebuild(env=env)
    j = w.record()
    equal("several commits and leftovers: valid " + p.stdout + p.stderr,
          p.returncode, 0)
    commits = j.get("commits", [])
    equal("three commits, oldest first",
          [git(w.repo, "log", "-1", "--format=%s", c) for c in commits],
          ["one", "two", "Uncommitted work left by the session"])
    equal("the last one is the leftover commit and the head",
          (j.get("leftover_commit"), j.get("head_commit")),
          (commits[-1:] and commits[-1], commits[-1:] and commits[-1]))
    check("the leftover commit: fixed identity",
          commits and git(w.repo, "log", "-1", "--format=%an <%ae> %cn <%ce>",
                          commits[-1])
          == "session <session@localhost> session <session@localhost>")
    equal("it takes the changed and the untracked, not the ignored",
          git(w.repo, "show", "--format=", "--name-only", j.get("head_commit", "")),
          "keep.py\nleft.py")
    equal("the summary counts them", p.stdout.split()[3], "commits=3")

    for start in ("HEAD", "HEAD~1"):
        w = World(tmp)
        w.scenario["shell"] = [
            f"git checkout -q -b side {start}", "echo 'x = 2' > a.py",
            commit("side"), "git checkout -q item",
            "git -c user.name=b -c user.email=b@b merge -q --no-ff -m merge side"]
        w.rebuild()
        equal(f"a branch from {start} the session merged: its commits count",
              [git(w.repo, "log", "-1", "--format=%s", c)
               for c in w.record().get("commits", [])], ["side", "merge"])

    w = World(tmp)
    w.scenario["shell"] = []
    p = w.rebuild()
    j = w.record()
    equal("nothing done: valid, no commit, the branch at the base",
          (p.returncode, j.get("commits"), j.get("leftover_commit"),
           j.get("head_commit"), published(w, j)), (0, [], None, w.base, w.base))


def test_only_untracked(tmp):
    w = World(tmp)
    w.scenario["shell"] = ["git config status.showUntrackedFiles no",
                           "echo n > new.py"]
    p = w.rebuild()
    j = w.record()
    check("an untracked file is work too, whatever git is configured to show",
          j.get("leftover_commit")
          and w.show(f"bench/{j.get('id')}:new.py") == "n", p.stdout + p.stderr)


def test_submodule_of_the_base(tmp):
    """A gitlink the base already had is not work the build lost."""
    w = World(tmp)
    dep = git(w.repo, "commit-tree", "-m", "dep", f"{w.base}^{{tree}}")
    env = {**os.environ, "GIT_INDEX_FILE": str(w.root / "index")}
    for args in (("read-tree", w.base),
                 ("update-index", "--add", "--cacheinfo", f"160000,{dep},dep")):
        subprocess.run(["git", *args], cwd=w.repo, env=env, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=w.repo, env=env, check=True,
                          capture_output=True, text=True).stdout.strip()
    base = git(w.repo, "commit-tree", "-p", w.base, "-m", "submodule", tree)
    w.freeze([{**w.entry, "base_commit": base}])
    p = w.rebuild()
    j = w.record()
    equal("a submodule of the base: valid", (p.returncode, j.get("invalid_reasons")),
          (0, []))
    check("a submodule of the base: it is still in the branch", dep in
          git(w.repo, "ls-tree", f"bench/{j.get('id')}", "dep"))


def with_submodule(w, name):
    """The base gets a submodule `name`, cloned in the client's main tree too.
    Returns (the submodule's own repo, its commit)."""
    dep = w.root / "dep"
    git(w.root, "init", "-q", str(dep))
    (dep / "f").write_text("1\n")
    git(dep, "add", "-A")
    git(dep, "commit", "-qm", "dep")
    git(w.repo, "-c", "protocol.file.allow=always", "submodule", "--quiet", "add",
        str(dep), name)
    git(w.repo, "commit", "-qm", "submodule")
    w.base_is_head()
    return dep, git(dep, "rev-parse", "HEAD")


INNER = "-c user.name=b -c user.email=b@b commit -q --allow-empty -m inner"


def test_submodule_touched(tmp):
    w = World(tmp)
    dep, _ = with_submodule(w, "dep")
    w.scenario["shell"] = [f"git clone -q '{dep}' dep", "echo new > dep/new"]
    w.rebuild()
    j = w.record()
    got = j.get("invalid_reasons") or [""]
    check("a file left inside a submodule: invalid, git cannot commit it",
          len(got) == 1 and j.get("leftover_commit") is None
          and got[0].startswith("the uncommitted work could not be committed"),
          str(got))

    w = World(tmp)
    with_submodule(w, "dep")
    w.scenario["shell"] = ["git rm -q dep", commit("removed")]
    p = w.rebuild()
    equal("a submodule removed by the build is no lost work " + p.stderr,
          (p.returncode, w.record().get("invalid_reasons")), (0, []))

    w = World(tmp)
    with_submodule(w, "a lib")
    w.scenario["shell"] = [f"git init -q 'b lib' && git -C 'b lib' {INNER}"]
    w.rebuild()
    equal("a gitlink whose name ends like a submodule of the base",
          w.record().get("invalid_reasons"),
          ["gitlink added by the build, its files are not in the branch: b lib"])

    # The client asks git to follow submodules: the build must not reach into its.
    w = World(tmp)
    dep, old = with_submodule(w, "dep")
    git(w.repo, "config", "fetch.recurseSubmodules", "true")
    git(w.repo, "config", "protocol.file.allow", "always")
    git(dep, "commit", "-q", "--allow-empty", "-m", "newer")
    new = git(dep, "rev-parse", "HEAD")
    w.scenario["shell"] = [f"git clone -q '{dep}' dep", commit("bump")]
    p = w.rebuild()
    check("a submodule moved by the build: the branch has the new commit",
          new in git(w.repo, "ls-tree", f"bench/{w.record().get('id')}", "dep"),
          p.stdout + p.stderr)
    objects = git(w.repo / "dep", "cat-file", "--batch-all-objects",
                  "--batch-check=%(objectname)").split()
    check("a submodule moved by the build: the client's own copy did not get it",
          old in objects and new not in objects, str(objects))


def test_hook_runs(tmp):
    w = World(tmp)
    w.scenario["events"].insert(2, HOOK_EVENT)
    w.rebuild()
    equal("hook_runs counts each hook event", w.record().get("hook_runs"), 2)


def test_bare_client(tmp):
    w = World(tmp)
    bare = w.root / "bare.git"
    git(w.root, "clone", "-q", "--bare", str(w.repo), str(bare))
    w.freeze([{**w.entry, "repo": str(bare)}])
    p = w.rebuild()
    equal("a bare repo is a client too " + p.stderr, p.returncode, 0)
    equal("a bare repo gets the branch",
          git(bare, "show", f"bench/{w.record().get('id')}:a.py"), "x = 2")


def test_no_room_for_the_tree(tmp):
    w = World(tmp)
    patch = w.root / "patch"
    patch.mkdir()
    (patch / "sitecustomize.py").write_text(
        "import tempfile\ndef full(*a, **k): raise OSError('full')\n"
        "tempfile.mkdtemp = full\n")
    p = w.rebuild(env=w.env(PYTHONPATH=str(patch)))
    check("no tree can be made: nothing launched, no build left behind",
          p.returncode not in (0, 1) and "full" in p.stderr and not w.captured()
          and w.builds.is_dir() and not list(w.builds.iterdir()), p.stderr)


def test_config_in_another_locale(tmp):
    """The configuration is UTF-8 whatever the caller's locale is."""
    w = World(tmp)
    text = CONFIG.format(python=sys.executable, fake=w.fake)
    (w.configs / "toy.yaml").write_bytes(
        text.replace("model-x", "modelo-ção").encode("utf-8"))
    p = w.rebuild(env=w.env(LC_ALL="en_US.ISO8859-1", PYTHONUTF8="0"))
    equal("a model name read as UTF-8 " + p.stderr, w.record().get("model"),
          "modelo-ção")


def test_token_shapes(tmp):
    for name, usage, want in (
            ("the split without the total", {"cacheCreationEphemeral5mInputTokens": 8},
             10.0),
            ("a zero is kept, not a missing count",
             {"inputTokens": 3, "outputTokens": 0}, 3),
            ("a fraction", {"inputTokens": 1, "cacheReadInputTokens": 1}, 1.1),
            ("two decimals", {"cacheCreationInputTokens": 1}, 1.25),
            ("no float noise", {"cacheReadInputTokens": 3}, 0.3)):
        w = World(tmp)
        w.scenario["events"][3] = {**RESULT, "modelUsage": {"m": usage}}
        w.rebuild()
        equal(f"weighted tokens: {name}", w.record().get("weighted_tokens"), want)
        equal(f"tokens: {name}", w.record().get("tokens"), {"m": usage})


def test_claude_md_after_the_base(tmp):
    """A CLAUDE.md the client got later says nothing about this build."""
    w = World(tmp)
    (w.repo / "CLAUDE.md").write_text("later\n")
    git(w.repo, "add", "-A")
    git(w.repo, "commit", "-qm", "later")
    w.solution = git(w.repo, "rev-parse", "HEAD")
    w.refs = w.ref_list()
    w.rebuild()
    equal("a CLAUDE.md later than the base: valid",
          w.record().get("invalid_reasons"), [])


def test_program_by_relative_path(tmp):
    """Found from where `bench` was called, not from inside the client's code."""
    w = World(tmp)
    (w.root / "run.sh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (w.root / "run.sh").chmod(0o755)
    w.config("toy", CONFIG.format(python="./run.sh", fake=w.fake))
    p = subprocess.run(w.argv(), env=w.env(), cwd=w.root, capture_output=True,
                       text=True, timeout=60, stdin=subprocess.DEVNULL)
    equal("a program by a relative path: exit 0 " + p.stderr, p.returncode, 0)


def test_config_without_env(tmp):
    w = World(tmp)
    w.config("toy", CONFIG.format(python=sys.executable, fake=w.fake)
             .partition("env:")[0])
    p = w.rebuild()
    equal("a configuration without `env`: exit 0 " + p.stderr, p.returncode, 0)


def test_old_git_protocol(tmp):
    """The base commit is asked for by its hash, which protocol 0 refuses."""
    w = World(tmp)
    config = w.root / "gitconfig"
    config.write_text("[protocol]\n\tversion = 0\n")
    p = w.rebuild(env=w.env(GIT_CONFIG_GLOBAL=str(config)))
    equal("a caller whose git is set to protocol 0: exit 0 " + p.stderr,
          p.returncode, 0)


def test_clock(tmp):
    w = World(tmp)
    w.scenario["shell"].append("sleep 2")
    before = time.time()
    w.rebuild()
    whole = time.time() - before
    j = w.record()
    started = datetime.datetime.fromisoformat(j["started_at"]).timestamp()
    check("started_at has the fraction of the second", "." in j["started_at"],
          j["started_at"])
    check("started_at is before the session starts",
          before <= started <= w.captured()["started"],
          f"{before} {started} {w.captured()['started']}")
    check("duration_s covers the session, and no more than the command",
          2 <= j["duration_s"] <= whole + 0.1, f"{j['duration_s']} of {whole}")
    equal("duration_s has one decimal", j["duration_s"], round(j["duration_s"], 1))


def test_settings_of_the_base(tmp):
    """A `.claude` directory is not a CLAUDE.md."""
    w = World(tmp)
    (w.repo / ".claude").mkdir()
    (w.repo / ".claude" / "settings.json").write_text("{}\n")
    git(w.repo, "add", "-f", ".claude")
    git(w.repo, "commit", "-qm", "settings")
    w.base_is_head()
    w.rebuild()
    equal("a base with .claude and no CLAUDE.md: valid",
          w.record().get("invalid_reasons"), [])


def test_empty_configs_variable(tmp):
    """Empty is not set: the configurations are the ones that ship."""
    w = World(tmp)
    p = w.rebuild(config="no-cepa", env=w.env(CEPA_BENCH_CONFIGS=""))
    refused(w, p, "CEPA_BENCH_CONFIGS empty", "'claude' is not on the PATH")


def test_file_named_with_question_marks(tmp):
    """`git status` marks an untracked file with the same character."""
    w = World(tmp)
    w.scenario["shell"] = ["echo n > '??'"]
    w.rebuild()
    check("a file named ??: committed", w.record().get("leftover_commit"))


def test_file_name_not_utf8(tmp):
    """`ls-tree -z` prints the bytes of the name. macOS has no such file on disk,
    so the session puts it in the index alone."""
    w = World(tmp)
    w.scenario["shell"] = [
        "n=$(printf 'a\\351') && b=$(git hash-object -w a.py) && "
        "git update-index --add --cacheinfo \"100644,$b,$n\" && "
        "git -c user.name=b -c user.email=b@b commit -qm bytes && "
        "git update-index --skip-worktree \"$n\"",
        "git ls-tree -z HEAD | LC_ALL=C grep -q \"$(printf 'a\\351')\""]
    p = w.rebuild()
    equal("a file name that is not UTF-8: valid, recorded " + p.stderr[-300:],
          (p.returncode, w.record().get("invalid_reasons")), (0, []))


def test_ignored_by_the_user(tmp):
    """What the user's own git ignores does not enter the leftover commit."""
    w = World(tmp)
    home = w.root / "user"
    home.mkdir()
    (home / "ignored").write_text("*.swp\n")
    (home / ".gitconfig").write_text(
        f"[core]\n\texcludesFile = {home / 'ignored'}\n")
    w.scenario["shell"] = ["echo n > n.py", "echo s > x.swp"]
    env = w.env(HOME=str(home))
    env.pop("GIT_CONFIG_GLOBAL", None)
    env.pop("XDG_CONFIG_HOME", None)
    w.rebuild(env=env)
    equal("the leftover commit: not what the user's git ignores",
          git(w.repo, "show", "--format=", "--name-only",
              w.record().get("leftover_commit") or "HEAD"), "n.py")


def test_program_planted_in_the_tree(tmp):
    """Git runs `core.fsmonitor` on `git status`: the session may not leave a
    program there for `bench` to run after it."""
    w = World(tmp)
    planted, ran = w.root / "planted.sh", w.root / "planted-ran"
    planted.write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    planted.chmod(0o755)
    w.scenario["shell"] = ["echo 'x = 2' > a.py",
                           f"git config core.fsmonitor '{planted}'"]
    p = w.rebuild()
    check("a program planted in core.fsmonitor: the leftover is committed",
          w.record().get("leftover_commit"), p.stdout + p.stderr)
    check("a program planted in core.fsmonitor: it did not run", not ran.exists())
    # The plant works: git with no protection runs it.
    git(w.repo, "-c", f"core.fsmonitor={planted}", "status")
    check("a program planted in core.fsmonitor: plain git runs it", ran.exists())


def test_models_out_of_order(tmp):
    w = World(tmp)
    w.scenario["events"][3] = {
        **RESULT, "modelUsage": dict(reversed(list(USAGE.items())))}
    w.rebuild()
    equal("models: in order, whatever the order of the event",
          w.record().get("models"), ["m-big", "m-small"])


def test_short_base_commit(tmp):
    w = World(tmp)
    w.freeze([{**w.entry, "base_commit": w.base[:12]}])
    p = w.rebuild()
    equal("a short base commit in the list: the whole one in the record "
          + p.stderr, (p.returncode, w.record().get("base_commit")), (0, w.base))


def test_file_named_like_a_gitlink(tmp):
    """160000 is the mode git gives a submodule, and may be in a file name."""
    w = World(tmp)
    w.scenario["shell"] = ["echo n > '160000 v.py'"]
    w.rebuild()
    equal("a file named after the gitlink mode: valid",
          w.record().get("invalid_reasons"), [])


def test_debug_log_not_utf8(tmp):
    """A character cut in half must not throw a paid build away."""
    w = World(tmp)
    w.scenario["debug"] = None
    w.scenario["shell"].append("printf 'Registered 2 hooks from 9 plugins\\n\\377\\n'"
                               ' > "${BUILD_DIR%/x}/debug.log"')
    p = w.rebuild()
    equal("a debug log that is not UTF-8: valid " + p.stderr,
          (p.returncode, w.record().get("invalid_reasons")), (0, []))


def test_git_dir_moved(tmp):
    """`.git` turned into a pointer to elsewhere: nothing is published from it."""
    w = World(tmp)
    away = w.root / "gd"
    w.scenario["shell"].append(f"mv .git '{away}' && echo 'gitdir: {away}' > .git")
    w.rebuild()
    equal("a .git that points elsewhere: no branch", w.new_refs(), [])
    equal("a .git that points elsewhere: the reasons",
          w.record().get("invalid_reasons"),
          ["the tree is no longer a git repository",
           f"the branch bench/{w.record().get('id')} was not published: "
           "no repository to publish from"])


def test_timeout_zero(tmp):
    w = World(tmp)
    p = w.rebuild("--timeout", "0")
    check("--timeout 0: usage error, nothing launched",
          p.returncode == 2 and "usage:" in p.stderr and not w.captured()
          and not w.builds.exists(), p.stderr)


def broken_git(w, tokens, outcome):
    """An environment where the git call of `bench` that has all of `tokens`
    ends in `outcome`, a Python statement."""
    patch = w.root / "patch"
    patch.mkdir()
    (patch / "sitecustomize.py").write_text(
        "import subprocess, sys\n_run = subprocess.run\n"
        "def run(cmd, *a, **k):\n"
        "    if (sys.argv[0].endswith('bench') and cmd[0] == 'git'\n"
        f"            and set({tokens!r}) <= set(cmd)):\n"
        f"        {outcome}\n"
        "    return _run(cmd, *a, **k)\nsubprocess.run = run\n")
    return w.env(PYTHONPATH=str(patch))


# git ends in 1 for some failures and in 128 for others, and may use many lines:
# a reason is always one line.
LINES, ONE_LINE = "error: one\n  two\n", "error: one two"
FAILS, FAILS_1 = (f"return subprocess.CompletedProcess(cmd, {rc}, '', {LINES!r})"
                  for rc in (128, 1))
RAISES = "raise OSError('boom')"


def test_git_that_fails_after_the_session(tmp):
    """A paid build gets its record whatever git does afterwards."""
    for name, tokens, outcome, reason in (
            ("status raises", ["status"], RAISES,
             "what the session left could not be collected: OSError: boom"),
            ("publication raises", ["--no-auto-maintenance"], RAISES,
             "the branch bench/{id} was not published: OSError: boom"),
            ("publication fails and says nothing", ["--no-auto-maintenance"],
             FAILS.replace(repr(LINES), "''"),
             "the branch bench/{id} was not published: "),
            ("publication fails", ["--no-auto-maintenance"], FAILS,
             "the branch bench/{id} was not published: " + ONE_LINE),
            ("the ref check fails", ["for-each-ref", "--no-merged"], FAILS,
             "cannot check the other refs of the tree: " + ONE_LINE),
            ("the ref check fails with 1", ["for-each-ref", "--no-merged"], FAILS_1,
             "cannot check the other refs of the tree: " + ONE_LINE),
            ("the gitlink check fails", ["ls-tree", "-r"], FAILS,
             "cannot check the tree for gitlinks: " + ONE_LINE),
            ("the gitlink check fails with 1", ["ls-tree", "-r"], FAILS_1,
             "cannot check the tree for gitlinks: " + ONE_LINE)):
        w = World(tmp)
        p = w.rebuild(env=broken_git(w, tokens, outcome))
        j = w.record()
        equal(f"{name}: recorded as invalid " + p.stderr,
              (p.returncode, j.get("invalid_reasons")),
              (1, [reason.format(id=j.get("id"))]))
        equal(f"{name}: the branch", len(w.new_refs()),
              0 if name.startswith("publication") else 1)

    for rc, outcome in ((128, FAILS), (1, FAILS_1)):
        w = World(tmp)
        w.scenario["shell"] = ["echo left > left.py"]
        p = w.rebuild(env=broken_git(w, ["status"], outcome))
        j = w.record()
        check(f"a status that exits {rc} and says nothing: the work is committed "
              "anyway", j.get("leftover_commit")
              and w.show(f"bench/{j.get('id')}:left.py") == "left",
              p.stdout + p.stderr)

        # Half of the work must not pass for all of it.
        w = World(tmp)
        w.scenario["shell"] = ["echo 'x = 2' > a.py", "git add a.py",
                               "echo left > left.py"]
        w.rebuild(env=broken_git(w, ["add", "-A"], outcome))
        j = w.record()
        equal(f"an add that exits {rc}: what was staged is not committed alone",
              (j.get("invalid_reasons"), j.get("leftover_commit")),
              (["the uncommitted work could not be committed: " + ONE_LINE], None))


def test_config_env_wins(tmp):
    w = World(tmp)
    w.config("toy", CONFIG.format(python=sys.executable, fake=w.fake)
             + '  CEPA_TELEMETRY_DIR: "{dir}/mine"\n'
             + '  CLAUDE_CODE_DISABLE_BACKGROUND_TASKS: "0"\n'
             + '  WHERE: "{cepa}"\n  WHAT: "{task}"\n')
    p = w.rebuild()
    child = w.captured().get("env", {})
    equal("the env of the configuration wins over the bench's " + p.stderr,
          (child.get("CEPA_TELEMETRY_DIR"),
           child.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS")),
          (f"{w.builds / w.record().get('id', '')}/mine", "0"))
    equal("the env of the configuration takes every placeholder",
          (child.get("WHERE"), child.get("WHAT")), (str(REPO), TASK))


def test_unreadable_instructions_of_the_base(tmp):
    for ran, reasons in ((True, []),
                         (False, ["no hook_started event: the hooks did not run"])):
        w = World(tmp)
        (w.repo / "CLAUDE.md").write_text("rules\n")
        git(w.repo, "add", "-A")
        git(w.repo, "commit", "-qm", "instructions")
        w.base_is_head()
        w.scenario["instructions"] = "nope\n"
        if not ran:
            w.scenario["events"].remove(HOOK_EVENT)
        w.rebuild()
        equal("CLAUDE.md in the base, a line that cannot be read, plugin hooks ran: "
              f"{ran}: all the reasons", w.record().get("invalid_reasons"),
              [*reasons, "a line of instructions.jsonl cannot be read",
               HOOK_DID_NOT_RUN])


def test_queue_and_remote_of_the_client(tmp):
    """A queue git ignores shows in no status, and a remote may be pushed to."""
    w = World(tmp)
    origin = w.root / "origin.git"
    git(w.root, "clone", "-q", "--bare", str(w.repo), str(origin))
    git(w.repo, "remote", "add", "origin", str(origin))
    queue = w.repo / "ignored" / "queue.yaml"
    queue.parent.mkdir()
    queue.write_text("items: []\n")

    def state():
        return (git(origin, "for-each-ref"), git(w.repo, "remote", "-v"),
                (w.repo / ".git" / "config").read_text(),
                {str(p): p.stat().st_mtime_ns for p in queue.parent.iterdir()},
                queue.read_text())
    before = state()
    p = w.rebuild()
    equal("a client with a queue and a remote: valid " + p.stderr, p.returncode, 0)
    equal("the queue, the remote and its refs are as they were", state(), before)


def test_instructions_of_the_base(tmp):
    for name in ("CLAUDE.md", ".claude/CLAUDE.md"):
        for written, valid in ((None, False), ("\n", False),
                               ('{"file_path": "{tree}/' + name + '"}\n', True)):
            w = World(tmp)
            (w.repo / name).parent.mkdir(exist_ok=True)
            (w.repo / name).write_text("rules\n")
            git(w.repo, "add", "-f", name)
            git(w.repo, "commit", "-qm", "instructions")
            w.solution = git(w.repo, "rev-parse", "HEAD")
            w.freeze([{**w.entry, "base_commit": w.solution}])
            w.scenario.update(instructions=written, solution="0" * 40,
                              shell=["rm " + name])
            p = w.rebuild()
            equal(f"{name} in the base, instructions.jsonl {written!r} " + p.stderr,
                  w.record().get("invalid_reasons"),
                  [] if valid else [HOOK_DID_NOT_RUN])


def test_publication(tmp):
    w = World(tmp)
    hooks = w.repo / ".git" / "hooks" / "reference-transaction"
    hooks.write_text(f"#!/bin/sh\ntouch {w.root}/hook-ran\n")
    hooks.chmod(0o755)
    git(w.repo, "config", "fetch.recurseSubmodules", "true")
    w.scenario["shell"].append("git tag -a v2 -m v2")
    p = w.rebuild()
    equal("publication: only the branch, no tag of the tree " + p.stderr,
          len(w.new_refs()), 1)
    check("publication: no hook of the client runs",
          not (w.root / "hook-ran").exists())


def test_default_timeout(tmp):
    p = subprocess.run([sys.executable, str(BENCH), "rebuild", "--help"],
                       env=World(tmp).env(COLUMNS="200"), capture_output=True,
                       text=True, timeout=60)
    check("the default timeout is two hours",
          "seconds before the session is killed (default 7200)" in p.stdout,
          p.stdout + p.stderr)


def test_timeout(tmp):
    w = World(tmp)
    w.scenario.update(sleep=60, shell=["echo half > half.py"])
    p = w.rebuild("--timeout", "8")
    j = w.record()
    equal("timeout: exit 1", p.returncode, 1)
    equal("timeout: the reason", j.get("invalid_reasons"),
          ["the session timed out after 8s"])
    check("timeout: the work is kept in a leftover commit",
          j.get("leftover_commit") and w.show(f"bench/{j.get('id')}:half.py")
          == "half", str(j))
    child = Path(str(w.capture) + ".child")
    check("timeout: the group is killed, the tree removed",
          child.is_file() and dies(int(child.read_text())) and w.tree_gone())


def test_signal(tmp):
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        w = World(tmp)
        w.scenario.update(sleep=60)
        proc = subprocess.Popen(w.argv(), env=w.env(), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True)
        child = Path(str(w.capture) + ".child")
        end = time.monotonic() + 30
        while (not (child.is_file() and child.read_text())
               and time.monotonic() < end):
            time.sleep(0.05)
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=30)
        equal(f"{sig.name}: exit 128+{sig.value}", proc.returncode, 128 + sig)
        equal(f"{sig.name}: one line", err,
              f"bench: interrupted by signal {sig.value}\n")
        check(f"{sig.name}: group killed, tree removed, no record, no branch",
              child.is_file() and dies(int(child.read_text())) and w.tree_gone()
              and w.records() == [] and w.new_refs() == [] and w.untouched())
        check(f"{sig.name}: what the session wrote stays",
              len(list(w.builds.glob("*/stream.jsonl"))) == 1)


def test_signal_before_the_launch(tmp):
    w = World(tmp)
    (w.bin / "git").write_text(
        '#!/bin/sh\ncase "$*" in *" fetch "*) printf %s "$2" > '
        f'"{w.root}/tree"; kill -TERM $PPID; exec sleep 20 ;; esac\n'
        f'exec "{shutil.which("git")}" "$@"\n')
    (w.bin / "git").chmod(0o755)
    p = w.rebuild()
    (w.bin / "git").unlink()
    tree = w.root / "tree"
    equal("a signal before the launch: exit 143", p.returncode, 143)
    check("a signal before the launch: no build and no tree left",
          not w.captured() and w.builds.is_dir() and not list(w.builds.iterdir())
          and tree.is_file() and not os.path.lexists(tree.read_text()), p.stderr)


def refused(w, p, name, message):
    equal(f"{name}: refused, exit 2", p.returncode, 2)
    line = f"bench: refused: {message}"  # one that ends in a space goes on
    check(f"{name}: the line", (p.stderr.startswith(line) and p.stderr != line + "\n"
                               if line.endswith(" ") else p.stderr == line + "\n")
          and p.stderr.count("\n") == 1 and p.stdout == "", p.stderr + p.stdout)
    check(f"{name}: nothing launched or left behind",
          not w.capture.exists() and not list(w.builds.glob("*"))
          and w.new_refs() == [] and w.untouched())


def test_refusals(tmp):
    def config_path(w, name="toy"):
        return w.configs / f"{name}.yaml"

    def case(name, change, message, **kw):
        w = World(tmp)
        change(w)
        refused(w, w.rebuild(**kw), name, message(w))

    def damaged(w):
        (w.home / "r1" / "list.json").write_text("{}")

    def entry(**changes):
        return lambda w: w.freeze([{**w.entry, **changes}])

    def command(first):
        return lambda w: w.config("toy", CONFIG.format(python=first, fake=w.fake))

    def nothing(w):
        pass

    cases = [
        ("list changed, before the config", damaged,
         lambda w: "the item list ", {"config": "nope"}),
        ("unknown config, before the item", nothing,
         lambda w: f"there is no configuration {config_path(w, 'nope')}",
         {"config": "nope", "item": "nope"}),
        ("bad config name", nothing,
         lambda w: "invalid configuration name '../toy': use letters, digits, "
                   "'.', '_', '-', starting with a letter or digit", {"config": "../toy"}),
        ("item not in the list, before the command", command("no-such-program"),
         lambda w: "the item 'NOPE' is not in the list of run 'r1'",
         {"item": "NOPE"}),
        ("the start of an id", nothing,
         lambda w: "the item 'IT' is not in the list of run 'r1'", {"item": "IT"}),
        ("an id with a space after it", nothing,
         lambda w: "the item 'IT-1 ' is not in the list of run 'r1'",
         {"item": "IT-1 "}),
        ("an id in another case", nothing,
         lambda w: "the item 'it-1' is not in the list of run 'r1'",
         {"item": "it-1"}),
        ("item twice", lambda w: w.freeze(
            [w.entry, {**w.entry, "repo": "/other"}]),
         lambda w: "the item 'IT-1' is in the list of run 'r1' more than once: "
                   f"{w.repo}, /other", {}),
        ("command not found, before the repo",
         lambda w: (command("no-such-program")(w), entry(repo="/nonexistent")(w)),
         lambda w: "'no-such-program' is not on the PATH", {}),
        ("{cepa} in the program", command("'{cepa}/no-such-program'"),
         lambda w: f"'{REPO}/no-such-program' is not on the PATH", {}),
        ("another placeholder in the program", command("'{dir}/x'"),
         lambda w: "'{dir}/x' is not on the PATH", {}),
        ("a directory for a config", lambda w: config_path(w, "d").mkdir(),
         lambda w: f"there is no configuration {config_path(w, 'd')}",
         {"config": "d"}),
        ("no repo", entry(repo="/nonexistent"),
         lambda w: "not a git repository: /nonexistent", {}),
        ("a directory that is no repo", entry(repo="/"),
         lambda w: "not a git repository: /", {}),
        ("no base commit", entry(base_commit="0" * 40),
         lambda w: f"bad base_commit '{'0' * 40}' in {w.repo}", {}),
    ]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda c: case(c[0], c[1], c[2], **c[3]), cases))

    whole = CONFIG.format(python=sys.executable, fake="x")
    lines = whole.split("command:")[0]
    command_of = "plugins: []\nmodel: m\ncommand: "

    def must(key, what):
        return lambda path: f"in the configuration {path}, `{key}` must be {what}"

    def lacks(key):
        return lambda path: f"the configuration {path} lacks the key `{key}`"

    strings, one = "a list of strings", "a non-empty string"
    cmd = "a non-empty list of strings, one of them with {task}"
    env = "a mapping of strings to strings"
    shapes = [
        ("not YAML", "a: [", lambda p: f"cannot read the configuration {p}: "),
        ("a date that does not exist", "model: 2026-13-45\n",
         lambda p: f"cannot read the configuration {p}: ValueError: "),
        ("not a mapping", "- a\n",
         lambda p: f"the configuration {p} is not a mapping"),
        ("unknown key", whole + "extra: 1\n",
         lambda p: f"the configuration {p} has an unknown key `extra`"),
        ("no plugins", "model: m\ncommand: ['{task}']\n", lacks("plugins")),
        ("no model", "plugins: []\ncommand: ['{task}']\n", lacks("model")),
        ("no command", lines, lacks("command")),
        ("plugins a string", whole.replace("[p2, p1]", "p1"),
         must("plugins", strings)),
        ("plugins of numbers", whole.replace("[p2, p1]", "[1]"),
         must("plugins", strings)),
        ("model a number", whole.replace("model: model-x", "model: 5"),
         must("model", one)),
        ("model empty", whole.replace("model: model-x", "model: ''"),
         must("model", one)),
        ("command a string", command_of + "'{task}'\n", must("command", cmd)),
        ("command empty", command_of + "[]\n", must("command", cmd)),
        ("command of numbers", command_of + "['{task}', 1]\n",
         must("command", cmd)),
        ("command without {task}", command_of + "[claude, task]\n",
         must("command", cmd)),
        ("env a list", command_of + "['{task}']\nenv: [a]\n", must("env", env)),
        ("env value a number", command_of + "['{task}']\nenv: {A: 1}\n",
         must("env", env)),
        ("env key a number", command_of + "['{task}']\nenv: {1: a}\n",
         must("env", env)),
    ]

    def shape(c):
        name, text, message = c
        case(f"config {name}", lambda w: w.config("toy", text),
             lambda w: message(config_path(w)))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(shape, shapes))

    # A failure after the tree exists still leaves nothing, even with the build
    # directory already gone.
    for rc, gone in ((1, ""), (128, ""), (1, "rmdir")):
        w = World(tmp)
        (w.bin / "git").write_text(
            '#!/bin/sh\ncase "$*" in *" fetch "*) printf %s "$2" > '
            f'"{w.root}/tree"; {gone or ":"} "{w.builds}"/*; echo boom >&2; '
            f'exit {rc} ;; esac\nexec "{shutil.which("git")}" "$@"\n')
        (w.bin / "git").chmod(0o755)
        p = w.rebuild()
        (w.bin / "git").unlink()
        name = f"fetch fails with {rc} {gone}".strip()
        refused(w, p, name, "cannot prepare the tree: boom")
        tree = w.root / "tree"
        check(f"{name}: the tree is removed",
              tree.is_file() and not os.path.lexists(tree.read_text()))


def test_checkout_fails(tmp):
    w = World(tmp)
    p = w.rebuild(env=broken_git(
        w, ["checkout"], FAILS.replace(repr(LINES), "'boom'")))
    refused(w, p, "checkout fails", "cannot prepare the tree: boom")


def test_id_retry(tmp):
    w = World(tmp)
    patch = w.root / "patch"
    patch.mkdir()
    ids = ["aaaaaaaa", "bbbbbbbb", "cccccccc", "dddddddd"]
    (patch / "sitecustomize.py").write_text(
        f"import secrets\n_ids = iter({ids!r})\n"
        "secrets.token_hex = lambda n=None: next(_ids)\n")
    w.builds.mkdir()
    (w.builds / "aaaaaaaa.json").write_text("{}")
    git(w.repo, "branch", "bench/bbbbbbbb")
    (w.builds / "cccccccc").mkdir()  # an interrupted build
    w.refs = w.ref_list()
    p = w.rebuild(env=w.env(PYTHONPATH=str(patch)))
    check("an id with a record, a branch or a directory is not reused",
          p.returncode == 0 and p.stdout.startswith("valid id=dddddddd "),
          p.stdout + p.stderr)


def test_shipped_configs(tmp):
    loaded = {n: bench.read_config(n) for n in ("no-cepa", "build-solo")}
    none, solo = loaded["no-cepa"], loaded["build-solo"]
    equal("shipped: the files", sorted(p.name for p in CONFIGS.iterdir()),
          ["build-solo.yaml", "no-cepa.yaml"])
    equal("shipped: plugins", (none["plugins"], solo["plugins"]),
          ([], ["common", "build-solo"]))
    equal("shipped: the same model", (none["model"], solo["model"]),
          ("claude-opus-5-6", "claude-opus-5-6"))
    equal("shipped: env", (none["env"], solo["env"]),
          ({"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"},
           {"CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
            "CEPA_AUTONOMOUS_RUN_ID": "unattended"}))
    stripped = list(solo["command"])
    for name in ("common", "build-solo"):
        at = stripped.index("{cepa}/" + name)
        equal(f"shipped: --plugin-dir {name}", stripped[at - 1], "--plugin-dir")
        del stripped[at - 1:at + 1]
    at = stripped.index("/build-solo:plan-build-validate {task}")
    stripped[at] = "{task}"
    equal("shipped: they differ in plugins and prompt prefix only",
          stripped, none["command"])

    for name in ("no-cepa", "build-solo"):
        w = World(tmp)
        (w.bin / "claude").write_text(FAKE)
        (w.bin / "claude").chmod(0o755)
        plugins = [{"name": n, "path": str(REPO / n), "source": f"{n}@inline",
                    "version": "1"} for n in loaded[name]["plugins"]]
        hooks = 0
        for p in plugins:
            manifest = json.loads(
                (REPO / p["name"] / ".claude-plugin" / "plugin.json").read_text())
            hooks += sum(len(g["hooks"]) for groups in
                         manifest.get("hooks", {}).values() for g in groups)
        w.scenario["events"] = [{**w.init(), "plugins": plugins}, HOOK_EVENT, RESULT]
        w.scenario["debug"] = f"Registered {hooks} hooks from 9 plugins\n"
        w.scenario["hook_inputs"] = ['{"file_path": "{tree}/CLAUDE.md"}',
                                     '{"file_path": "{tree}/b/CLAUDE.md"}']
        env = w.env()
        del env["CEPA_BENCH_CONFIGS"]
        p = w.rebuild(config=name, env=env)
        j = w.record()
        check(f"{name}: valid with a fake claude on the PATH",
              p.returncode == 0, p.stdout + p.stderr)
        d = w.builds / str(j.get("id"))
        tree = os.path.realpath(j.get("tree", ""))
        equal(f"{name}: the hook of --settings records each instruction file",
              j.get("instructions"), [f"{tree}/CLAUDE.md", f"{tree}/b/CLAUDE.md"])
        dirs = [] if name == "no-cepa" else [
            "--plugin-dir", f"{REPO}/common", "--plugin-dir", f"{REPO}/build-solo"]
        argv = w.captured().get("argv", [None] * 3)
        task = TASK if name == "no-cepa" else (
            "/build-solo:plan-build-validate " + TASK)
        settings = {"disableAllHooks": False, "hooks": {"InstructionsLoaded": [
            {"hooks": [{"type": "command", "command":
                        f"{{ cat; echo; }} >> '{d}/instructions.jsonl'"}]}]}}
        if "--settings" in argv:
            at = argv.index("--settings") + 1
            argv[at] = json.loads(argv[at])
        equal(f"{name}: the command", argv,
              ["-p", task, *dirs, "--model", "claude-opus-5-6",
               "--setting-sources", "project,local", "--strict-mcp-config",
               "--dangerously-skip-permissions",
               "--disallowedTools", "Bash(git push:*)",
               "--output-format", "stream-json", "--verbose",
               "--include-hook-events", "--debug-file", f"{d}/debug.log",
               "--settings", settings])
        equal(f"{name}: auto memory is off",
              w.captured().get("env", {}).get("CLAUDE_CODE_DISABLE_AUTO_MEMORY"),
              "1")


TESTS = (test_declared_red_test, test_task_without_spec_or_red_test, test_invalid,
         test_hook_shapes, test_instructions_inside, test_commits,
         test_only_untracked, test_git_that_fails_after_the_session,
         test_config_env_wins, test_instructions_of_the_base,
         test_submodule_of_the_base, test_token_shapes, test_claude_md_after_the_base,
         test_program_by_relative_path, test_timeout_zero, test_config_without_env,
         test_clock, test_settings_of_the_base, test_empty_configs_variable,
         test_file_named_with_question_marks, test_old_git_protocol,
         test_file_named_like_a_gitlink, test_program_planted_in_the_tree,
         test_file_name_not_utf8, test_ignored_by_the_user,
         test_models_out_of_order, test_short_base_commit,
         test_debug_log_not_utf8, test_git_dir_moved, test_publication,
         test_submodule_touched, test_hook_runs, test_bare_client,
         test_no_room_for_the_tree, test_config_in_another_locale,
         test_unreadable_instructions_of_the_base,
         test_queue_and_remote_of_the_client, test_default_timeout,
         test_timeout, test_signal, test_signal_before_the_launch,
         test_refusals, test_checkout_fails, test_id_retry, test_shipped_configs)


def run(test, tmp):
    try:
        test(tmp)
    except Exception as e:
        check(f"{test.__name__} ran to the end", False,
              f"{type(e).__name__}: {str(e)[:500]}")


if __name__ == "__main__":
    tmp = tempfile.mkdtemp(prefix="bench-rebuild-")
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            list(pool.map(lambda t: run(t, tmp), TESTS))
    finally:
        subprocess.run(["chmod", "-R", "u+rwx", tmp])
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    sys.exit(1 if FAILURES else 0)
