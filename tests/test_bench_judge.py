#!/usr/bin/env python3
"""`tests/eval/bench judge` (CS-1 of docs/spec/bancada-de-medicao.md), offline.

A fake `claude` on the PATH plays the judging session: it records what it was
given and emits the stream, the debug log and the files the scenario asks for.
The plugin manifests are the real ones of this tree. What only a real session
shows is in `tests/test_bench_judge_real_claude.py`.

    python3 tests/test_bench_judge.py
"""

import hashlib
import itertools
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "tests" / "eval" / "bench"
# No directory with a `claude` in it: a broken `bench` must not reach a real one.
SAFE_PATH = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                            if not os.path.exists(os.path.join(d, "claude")))
FAILURES = []

FAKE = r'''#!/usr/bin/env python3
import json, os, signal, stat, subprocess, sys, time
from pathlib import Path

# Before anything else: a `bench` that is broken may launch this in a real repo.
# It writes and runs `git worktree add` only from inside the throwaway dir.
here = os.path.realpath(os.getcwd())
if not here.startswith(os.path.realpath("/tmp/cepa-bench") + os.sep):
    sys.exit(f"fake claude: refused to run in {here}, not under /tmp/cepa-bench")

s = json.loads(Path(os.environ["FAKE_SCENARIO"]).read_text())
argv = sys.argv[1:]
git = lambda *a: subprocess.run(["git", *a], capture_output=True, text=True).stdout.strip()
Path(s["capture"]).write_text(json.dumps({
    "argv": argv, "env": dict(os.environ), "cwd": os.getcwd(),
    "stdin": sys.stdin.read(), "head": git("rev-parse", "HEAD"),
    "branch": git("branch", "--show-current"), "pid": os.getpid(),
    "pgid": os.getpgid(0)}))
Path(s["capture"] + ".repo").write_text(json.dumps({
    "remotes": git("remote"), "refs": git("for-each-ref", "--format=%(refname)")}))
# What the `session-checkpoint` hook of `common` does: it writes the handoff in
# the MAIN tree of the repo the session is in, found through git-common-dir.
handoff = Path(git("rev-parse", "--git-common-dir")).resolve().parent / ".claude" / "handoffs"
if not any(str(handoff).startswith(os.path.realpath(d) + os.sep)
           for d in (here, s["root"])):
    sys.exit(f"fake claude: refused to write the handoff in {handoff}")
handoff.mkdir(parents=True, exist_ok=True)
(handoff / "HEAD.md").write_text("handoff of the judge")
if s.get("reviewer_tree"):
    git("worktree", "add", "--detach", s["reviewer_tree"], "HEAD")
if s.get("reviewer_dir"):
    Path(s["reviewer_dir"]).mkdir()
for event in s["events"]:
    print(json.dumps(event) if isinstance(event, dict) else event, flush=True)
if s.get("junk"):  # bytes that are not UTF-8
    sys.stdout.buffer.write(b"\xff\xfe\n")
    sys.stdout.flush()
print("fake stderr", file=sys.stderr)
if s["debug"] is not None:
    Path(argv[argv.index("--debug-file") + 1]).write_text(s["debug"])
    if s.get("debug_junk"):  # a byte that is not UTF-8
        with open(argv[argv.index("--debug-file") + 1], "ab") as f:
            f.write(b"\xff\n")
for path, text in s["files"].items():
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="utf-8")
for path in s.get("swapped", ()):  # a directory where the file was
    os.remove(path)
    os.mkdir(path)
for path, target in s.get("links", {}).items():
    os.symlink(target, path)
for path in s.get("locked", ()):
    os.chmod(path, 0)
for path in s.get("frozen", ()):  # macOS: no `chmod` undoes it
    os.chflags(path, stat.UF_IMMUTABLE)
if s.get("moved_to"):  # the clone goes elsewhere and leaves a symlink
    os.rename(here, s["moved_to"])
    os.symlink(s.get("link_to", s["moved_to"]), here)
if s.get("sleep"):
    child = subprocess.Popen(["sleep", str(s["sleep"])])
    if s.get("stubborn"):  # after the child started: it still dies of SIGTERM
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if s.get("on_term"):  # a session that needs a moment to close
        def closing(*_):
            time.sleep(0.5)
            Path(s["capture"] + ".term").write_text("closed")
            sys.exit(0)
        signal.signal(signal.SIGTERM, closing)
    Path(s["capture"] + ".child").write_text(str(child.pid))
    if not s.get("leave"):
        child.wait()
    if s.get("stubborn"):
        time.sleep(s["sleep"])
sys.exit(s["rc"])
'''


def check(name, ok, detail=""):
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


def git(cwd, *args):
    return subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
                          cwd=str(cwd), capture_output=True, text=True,
                          check=True).stdout.strip()


def manifest_hooks(plugin_dir):
    data = json.loads((plugin_dir / ".claude-plugin" / "plugin.json").read_text())
    return sum(len(g["hooks"]) for groups in data["hooks"].values() for g in groups)


REGISTERED = manifest_hooks(REPO / "common") + manifest_hooks(REPO / "build-hex")


def plugin(name, path=None, source=None):
    return {"name": name, "path": str(path or REPO / name),
            "source": source or f"{name}@inline", "version": "9.9.9"}


BUILTIN = plugin("cowork", "/builtin/cowork", "cowork@builtin")


def init_event(plugins):
    return {"type": "system", "subtype": "init", "session_id": "sess-1",
            "claude_code_version": "2.1.358", "plugins": plugins}


HOOK_EVENT = {"type": "system", "subtype": "hook_started",
              "hook_name": "PreToolUse:Bash"}
RESULT_EVENT = {"type": "result", "subtype": "success", "total_cost_usd": 1.25,
                "modelUsage": {"claude-sonnet-x": {}, "claude-haiku-x": {}}}


def tool_use(name="Agent", subagent="build-hex:proof-reviewer", kind="tool_use"):
    return {"type": "assistant", "message": {"content": [
        {"type": kind, "name": name, "input": {"subagent_type": subagent}}]}}


DELEGATION = tool_use()


class World:
    """A toy repo, a bench home and a fake claude."""

    numbers = itertools.count(1)  # `next` of it is safe across the threads

    def __init__(self, tmp, topology="build-solo\n", extra_files=None,
                 links=None, branch="bench/x1", base_files=None, base_links=None):
        """`extra_files` and `links` come with the build, `base_files` and
        `base_links` are in the base already. `{id}` and `{ID}` in a path of any
        of them are the build id, as is and in upper case."""
        self.id = f"tbj-{os.getpid()}-{next(World.numbers)}"
        names = {"id": self.id, "ID": self.id.upper()}
        self.root = Path(tmp) / self.id
        self.repo = self.root / "repo"
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.capture = self.root / "capture.json"
        self.reviewer = Path("/tmp") / f"proof-{self.id}"
        for d in (self.repo, self.home / "r1" / "builds", self.bin):
            d.mkdir(parents=True)
        # `judge` needs a frozen list; what is in it is `test_bench_list.py`'s.
        (self.home / "r1" / "list.json").write_text("{}")
        (self.home / "r1" / "list.sha256").write_text(
            hashlib.sha256(b"{}").hexdigest())
        (self.bin / "claude").write_text(FAKE)
        (self.bin / "claude").chmod(0o755)
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.py").write_text("x = 1\n")
        if topology is not None:
            (self.repo / ".claude").mkdir()
            (self.repo / ".claude" / "topology").write_bytes(
                topology if isinstance(topology, bytes) else topology.encode())
        def put(files, links):
            for path, text in (files or {}).items():
                path = path.format(**names)
                (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / path).write_text(text)
            for path, target in (links or {}).items():
                path = path.format(**names)
                (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
                (self.repo / path).symlink_to(target)

        put(base_files, base_links)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-qc", branch)
        (self.repo / "a.py").write_text("x = 2\n")
        (self.repo / "b file.py").write_text("y = 1\n")
        put(extra_files, links)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "change")
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "branch", "other")
        git(self.repo, "tag", "v1")
        if "/" not in branch:  # a tag of the same name, elsewhere
            git(self.repo, "tag", branch, self.base)
        self.refs = self.ref_list()
        self.listed = self.worktree_list()
        self.record = {"id": self.id, "repo": str(self.repo),
                       "base_commit": self.base[:12], "branch": branch,
                       "item_text": "AC1: x is 2 {braces}",
                       "config": "SECRET-ARM-NAME"}
        self.write_record(self.record)
        self.scenario = {
            "capture": str(self.capture), "root": str(self.root), "rc": 0,
            "events": ["not json", init_event([plugin("common"), BUILTIN,
                                               plugin("build-hex")]),
                       HOOK_EVENT, DELEGATION, RESULT_EVENT],
            "debug": f"x\nRegistered {REGISTERED} hooks from 9 plugins\n",
            "files": {f"docs/proof/{self.id}.yaml": "verdict: proven\n",
                      f".claude/acceptance/{self.id}.yaml": "status: complete\n"},
        }

    def write_record(self, record):
        path = self.home / "r1" / "builds" / f"{self.id}.json"
        path.write_text(record if isinstance(record, str) else json.dumps(record))

    def env(self, **extra):
        path = self.root / "scenario.json"
        path.write_text(json.dumps(self.scenario))
        env = dict(os.environ)
        env.update(PATH=f"{self.bin}{os.pathsep}{SAFE_PATH}",
                   CEPA_BENCH_HOME=str(self.home), FAKE_SCENARIO=str(path))
        env.update(extra)
        return env

    def argv(self, *extra, build_id=None, run="r1", python=()):
        return [sys.executable, *python, str(BENCH), "judge",
                build_id or self.id, "--run", run, *extra]

    def judge(self, *extra, env=None, **kw):
        return subprocess.run(self.argv(*extra, **kw), capture_output=True,
                              text=True, timeout=60, env=env or self.env(),
                              input="what the caller had on stdin")

    def jdir(self, n=1):
        return self.home / "r1" / "judgments" / self.id / str(n)

    def judgment(self, n=1):
        path = self.jdir(n) / "judgment.json"
        return json.loads(path.read_text()) if path.is_file() else {}

    def captured(self):
        return json.loads(self.capture.read_text()) if self.capture.is_file() else {}

    def ref_list(self):
        return git(self.repo, "for-each-ref") + git(self.repo, "symbolic-ref", "HEAD")

    def worktree_list(self):
        return git(self.repo, "worktree", "list", "--porcelain")

    def clean(self):
        """The judged repo is as before and no clone of this judgment is left."""
        left = list(Path("/tmp/cepa-bench").glob(f"{self.id}-*"))
        return (not left and self.worktree_list() == self.listed
                and git(self.repo, "status", "--porcelain",
                        "--untracked-files=all") == ""
                and not (self.repo / ".claude" / "handoffs").exists()
                and self.ref_list() == self.refs)


def alive(pid):
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def gone(pid, wait=5.0):
    end = time.monotonic() + wait
    while alive(pid) and time.monotonic() < end:
        time.sleep(0.05)
    return not alive(pid)


def test_valid(tmp):
    w = World(tmp)
    # A hook of the user's global config would run in the clone.
    hook = w.root / "hooks" / "post-checkout"
    hook.parent.mkdir()
    monitor = hook.parent / "fsmonitor"
    template = w.root / "template" / "hooks"  # copied into a new clone
    template.mkdir(parents=True)
    (template / "post-checkout").write_text(f"#!/bin/sh\ntouch {w.root}/template-ran\n")
    (template / "post-checkout").chmod(0o755)
    (w.root / "gitconfig").write_text(
        f"[core]\n\thooksPath = {hook.parent}\n\tfsmonitor = {monitor}\n"
        f"[init]\n\ttemplateDir = {template.parent}\n")
    for script, mark in ((hook, "git-hook-ran"), (monitor, "fsmonitor-ran")):
        script.write_text(f"#!/bin/sh\ntouch {w.root}/{mark}\n")
        script.chmod(0o755)
    run_all = (REPO / "tests" / "run-all.sh").read_text()
    unset = re.search(r"^unset (CEPA_RUN(?:.*\\\n)+.*)$", run_all, re.M)
    session_vars = unset.group(1).replace("\\", " ").split()
    env = w.env(CLAUDE_CODE_OAUTH_TOKEN="tok", CLAUDE_CONFIG_DIR="/cfg",
                ANTHROPIC_API_KEY="key",
                GIT_CONFIG_GLOBAL=str(w.root / "gitconfig"), **{v: "leak" for v in session_vars})
    p = w.judge(env=env)
    check("valid: exit 0", p.returncode == 0, p.stdout + p.stderr)
    c, j = w.captured(), w.judgment()
    argv = c.get("argv", [])
    tail = argv[2:]
    want = ["--plugin-dir", str(REPO / "common"),
            "--plugin-dir", str(REPO / "build-hex"),
            "--setting-sources", "local",
            "--settings", '{"disableAllHooks": false}',
            "--strict-mcp-config", "--dangerously-skip-permissions",
            "--disallowedTools", "Bash(git push:*)", "--model", "sonnet",
            "--output-format", "stream-json", "--verbose",
            "--include-hook-events", "--debug-file",
            str(w.jdir().resolve() / "debug.log")]
    check("valid: the session flags", argv[:1] == ["-p"] and tail == want, str(tail))
    prompt = argv[1] if len(argv) > 1 else ""
    blind = j.get("head_commit", "")
    check("valid: the head of the judgment is not the builder's",
          re.fullmatch(r"[0-9a-f]{40}", blind) and blind != w.head, blind)
    for piece in (f"\nKey: {w.id}\n", f"\nBase commit: {w.base}\n",
                  f"\nHead commit: {blind}\n", "- a.py\n", "- b file.py\n",
                  "AC1: x is 2 {braces}", "run_in_background: false",
                  f"docs/proof/{w.id}.yaml", f".claude/acceptance/{w.id}.yaml",
                  "no queue item", "Do not fix any code", "not commit",
                  "not ask questions"):
        check(f"valid: the prompt has {piece!r}", piece in prompt or
              piece in " ".join(prompt.split()), prompt)
    flat = " ".join(prompt.split())
    for rule in ("Delegate twice, one after the other",
                 "Never run the two at the same time",
                 "Only after it returns, to the subagent `completion-auditor`",
                 "Pick each one in your list of subagents by the name below, "
                 "whatever prefix the list puts before it.",
                 "Do not write the proof file or the acceptance file yourself"):
        check(f"valid: the prompt rules {rule!r}", rule in flat, flat)
    check("valid: proof-reviewer is delegated first",
          0 <= prompt.find("`proof-reviewer`")
          < prompt.find("`completion-auditor`"), prompt)
    check("valid: the prompt names no plugin",
          "build-hex" not in prompt and "common:" not in prompt, prompt)
    check("valid: no extra record key, branch or expected verdict in the prompt",
          prompt and "SECRET-ARM-NAME" not in prompt and "bench/x1" not in prompt
          and not re.search(r"proven|unproven", prompt), prompt)
    cwd = c.get("cwd", "")
    for piece in ("only the orchestrator of an independent judgment",
                  "over the Docker ports.",
                  "Give each one everything between the <change> tags.",
                  "say what each returned.",
                  "\nTouched files:\n- a.py\n- b file.py\nThe proof goes to",
                  "\nItem text (the acceptance criteria):\nAC1: x is 2 {braces}\n"
                  "</change>\n"):
        check(f"valid: the prompt has {piece!r}",
              piece in prompt or piece in flat, prompt)
    check("valid: judgment.json is indented and ends in a newline",
          (w.jdir() / "judgment.json").read_text()
          == json.dumps(j, indent=2) + "\n")
    check("valid: a throwaway repo on the branch of the id, at the blind commit",
          cwd.startswith(os.path.realpath("/tmp/cepa-bench") + os.sep)
          and c.get("head") == blind and c.get("branch") == f"bench/{w.id}",
          str(c)[:300])
    seen = json.loads(Path(str(w.capture) + ".repo").read_text())
    check("valid: the session's repo has no remote", seen["remotes"] == "", str(seen))
    check("valid: no other branch or tag of the judged repo is there",
          seen["refs"] == f"refs/heads/bench/{w.id}", str(seen))
    check("valid: git hooks are off", not (w.root / "git-hook-ran").exists())
    check("valid: no hook of the clone's template runs",
          not (w.root / "template-ran").exists())
    check("valid: git fsmonitor is off", not (w.root / "fsmonitor-ran").exists())
    check("valid: stdin is empty", c.get("stdin") == "")
    check("valid: the session leads its own process group",
          c.get("pid") is not None and c["pid"] == c["pgid"])
    child = c.get("env", {})
    check("valid: agent-session variables are dropped",
          len(session_vars) > 15 and not [v for v in session_vars if v in child],
          str([v for v in session_vars if v in child]))
    check("valid: auth and config variables stay",
          (child.get("CLAUDE_CODE_OAUTH_TOKEN"), child.get("CLAUDE_CONFIG_DIR"),
           child.get("ANTHROPIC_API_KEY")) == ("tok", "/cfg", "key"))
    check("valid: common/bin of this tree is first on the PATH",
          child.get("PATH", "").split(os.pathsep)[0] == str(REPO / "common" / "bin"))
    check("valid: telemetry goes to the judgment dir",
          child.get("CEPA_TELEMETRY_DIR") == str(w.jdir().resolve() / "telemetry"))
    check("valid: background tasks are off",
          child.get("CLAUDE_CODE_DISABLE_BACKGROUND_TASKS") == "1")
    exact = {"id": w.id, "attempt": 1, "valid": True, "invalid_reasons": [],
             "verdict": "proven", "stopped_by": None,
             "acceptance_verdict": "complete",
             "topology": "build-solo", "base_commit": w.base,
             "head_commit": blind, "build_head_commit": w.head,
             "excluded_paths": [
                 ".claude", "docs/proof", "docs/acceptance", "docs/autonomous",
                 "docs/housekeeping", "docs/investigations", "docs/pair-review",
                 "docs/security-reviews", "docs/tasks", "docs/validation",
                 "docs/waivers"],
             "session_id": "sess-1",
             "claude_code_version": "2.1.358",
             "models": ["claude-haiku-x", "claude-sonnet-x"],
             "plugins": [{"name": n, "version": "9.9.9", "path": str(REPO / n)}
                         for n in ("common", "build-hex")],
             "hooks_registered": REGISTERED, "cost_usd": 1.25}
    for key, value in exact.items():
        check(f"valid: record {key}", j.get(key, "<absent>") == value,
              f"{j.get(key)!r}")
    hooks = j.get("hooks_loaded", [])
    check("valid: record hooks_loaded",
          "build-hex:PreToolUse:proof-verdict-guard.py" in hooks
          and "common:PreToolUse:proof-isolate-guard.py" in hooks
          and len(hooks) == len(set(hooks)), str(hooks))
    check("valid: record started_at and duration_s",
          re.match(r"\d{4}-\d\d-\d\dT.*\+00:00$", j.get("started_at", "")) is not None
          and isinstance(j.get("duration_s"), float))
    d = w.jdir()
    check("valid: stream, stderr, debug and both artifacts are kept",
          (d / "stream.jsonl").read_text().startswith("not json")
          and "fake stderr" in (d / "stderr.log").read_text()
          and "Registered" in (d / "debug.log").read_text()
          and (d / "proof.yaml").read_text() == "verdict: proven\n"
          and (d / "acceptance.yaml").read_text() == "status: complete\n")
    check("valid: the summary line",
          p.stdout == "valid verdict=proven acceptance=complete "
          f"dir={d.resolve()}\n", p.stdout)
    check("valid: no warning", "warning" not in p.stderr, p.stderr)
    check("valid: judged repo untouched, no clone left", w.clean())

    w.scenario["files"][f"docs/proof/{w.id}.yaml"] = "verdict: unproven\n"
    p = w.judge("--model", "opus")
    check("second: it is attempt 2", p.returncode == 0
          and w.judgment(2).get("attempt") == 2, p.stdout + p.stderr)
    check("second: the first one is not overwritten",
          w.judgment(1).get("verdict") == "proven"
          and w.judgment(2).get("verdict") == "unproven")
    check("second: --model reaches the session",
          "opus" in w.captured()["argv"] and "sonnet" not in w.captured()["argv"])


def test_variants(tmp):
    w = World(tmp, topology=None)
    w.scenario["files"] = {f"docs/proof/{w.id}.yaml":
                           "verdict: needs-human\nstopped_by: none\n"}
    p = w.judge()
    j = w.judgment()
    check("no topology, no acceptance: still valid", p.returncode == 0, p.stdout + p.stderr)
    check("no topology: null in the record", j.get("topology", 0) is None)
    check("needs-human is in the closed set", j.get("verdict") == "needs-human")
    check("missing acceptance: null and warned",
          j.get("acceptance_verdict", 0) is None and "warning: acceptance" in p.stderr,
          p.stderr)
    w.scenario["files"][f".claude/acceptance/{w.id}.yaml"] = "status: [\n"
    p = w.judge()
    check("unreadable acceptance: valid, null and warned",
          p.returncode == 0 and w.judgment(2).get("acceptance_verdict", 0) is None
          and "warning: acceptance" in p.stderr, p.stdout + p.stderr)

    w = World(tmp, base_files={".claude/acceptance/{id}.yaml": "status: complete\n"})
    del w.scenario["files"][f".claude/acceptance/{w.id}.yaml"]
    p = w.judge()
    check("acceptance already in the base does not count as this judgment",
          p.returncode == 0 and w.judgment().get("acceptance_verdict", 0) is None
          and not (w.jdir() / "acceptance.yaml").exists(), p.stdout + p.stderr)


def test_other_shapes(tmp):
    """Inputs of an unusual shape that still give a valid judgment."""
    w = World(tmp)
    w.scenario["files"][f".claude/acceptance/{w.id}.yaml"] = "status: incomplete\n"
    w.scenario["debug"] = ("Registered 1 hooks from 1 plugins\n"
                           + w.scenario["debug"])
    parent = w.jdir().parent
    (parent / "2").mkdir(parents=True)  # 1 was removed by hand
    (parent / ".DS_Store").write_text("")
    p = w.judge(python=("-I", "-S"))  # no site-packages: only the vendored yaml
    j = w.judgment(3)
    check("no site-packages: the vendored yaml reads the proof",
          p.returncode == 0 and j.get("verdict") == "proven", p.stdout + p.stderr)
    check("acceptance `incomplete` is recorded",
          j.get("acceptance_verdict") == "incomplete" and "warning" not in p.stderr,
          p.stderr)
    check("the last `Registered N hooks` line counts",
          j.get("hooks_registered") == REGISTERED, str(j))
    check("a numbering gap and a .DS_Store: the next number after the highest",
          j.get("attempt") == 3, p.stdout + p.stderr)

    w = World(tmp, topology=b"\xff\n")
    w.scenario["junk"] = True
    w.scenario["events"].append("[1]")
    p = w.judge()
    check("topology and stream that are not UTF-8, a non-object event: valid",
          p.returncode == 0 and w.judgment().get("topology") == "\ufffd",
          p.stdout + p.stderr)

    w = World(tmp, topology=None, base_files={".claude/topology/x": "y\n"})
    p = w.judge()
    check("a directory where the topology file goes: null, valid",
          p.returncode == 0 and w.judgment().get("topology", 0) is None,
          p.stdout + p.stderr)

    w = World(tmp, topology="")
    p = w.judge()
    check("an empty topology file: empty string in the record, valid",
          p.returncode == 0 and w.judgment().get("topology") == "",
          p.stdout + p.stderr)

    # The branch removes a file whose name is not UTF-8. macOS cannot check such
    # a file out, so the two commits are made without a working tree.
    w = World(tmp)

    def plumbing(*args, data=None):
        return subprocess.run(["git", *args], cwd=w.repo, input=data,
                              capture_output=True, check=True).stdout

    blob = git(w.repo, "rev-parse", "main:a.py").encode()
    tree = plumbing("mktree", "-z", data=plumbing("ls-tree", "-z", "main")
                    + b"100644 blob " + blob + b"\tcaf\xe9.py\0").decode().strip()
    base = git(w.repo, "commit-tree", tree, "-p", "main", "-m", "latin-1 name")
    head = git(w.repo, "commit-tree", "bench/x1^{tree}", "-p", base, "-m", "gone")
    git(w.repo, "update-ref", "refs/heads/bench/x1", head)
    # The client's HEAD has the file too: a clone that checks out would fail.
    git(w.repo, "update-ref", "refs/heads/main", base)
    w.refs = w.ref_list()
    w.write_record({**w.record, "base_commit": base})
    p = w.judge()
    check("a file name in the diff that is not UTF-8: valid",
          p.returncode == 0 and "- caf\ufffd.py" in w.captured()["argv"][1],
          p.stdout + p.stderr)

    w = World(tmp, branch="x1")
    p = w.judge()
    check("a branch without '/' with a tag of the same name: the branch is judged",
          p.returncode == 0 and w.judgment().get("build_head_commit") == w.head,
          p.stdout + p.stderr)

    w = World(tmp)
    w.write_record({**w.record, "base_commit": w.base[:7].upper()})
    p = w.judge()
    check("7 digits of the commit id, in upper case, are enough", p.returncode == 0,
          p.stdout + p.stderr)

    w = World(tmp)
    (w.root / "-repo").symlink_to(w.repo)
    w.write_record({**w.record, "repo": "-repo"})
    p = subprocess.run(w.argv(), env=w.env(), cwd=w.root, capture_output=True,
                       text=True, timeout=60)
    check("a relative repo that looks like an option", p.returncode == 0,
          p.stdout + p.stderr)

    w = World(tmp)
    p = subprocess.run(w.argv(), cwd=w.root, capture_output=True, text=True,
                       env=w.env(PATH=f"bin{os.pathsep}{SAFE_PATH}"), timeout=60)
    check("a `claude` found through a relative PATH entry runs from the clone",
          p.returncode == 0, p.stdout + p.stderr)

    w = World(tmp)
    (w.root / "bench").symlink_to(BENCH)
    argv = w.argv()
    argv[argv.index(str(BENCH))] = str(w.root / "bench")
    p = subprocess.run(argv, env=w.env(), capture_output=True, text=True, timeout=60)
    check("`bench` called through a symlink finds its tree",
          p.returncode == 0 and str(REPO / "common") in w.captured()["argv"],
          p.stdout + p.stderr)

    w = World(tmp)  # git warns in bytes that are not UTF-8
    (w.bin / "git").write_text(
        '#!/bin/sh\ncase "$*" in *" clone "*) printf "\\377\\n" >&2 ;; esac\n'
        f'exec "{shutil.which("git")}" "$@"\n')
    (w.bin / "git").chmod(0o755)
    p = w.judge()
    check("a clone warning that is not UTF-8: valid", p.returncode == 0,
          p.stdout + p.stderr)

    same = "status: complete\nverdict: proven\n"
    w = World(tmp, base_files={".claude/acceptance/{id}.yaml": same})
    w.scenario["files"] = {f"docs/proof/{w.id}.yaml": same}
    p = w.judge()
    check("a proof with the bytes of the carried acceptance is still the proof",
          p.returncode == 0 and w.judgment().get("verdict") == "proven",
          p.stdout + p.stderr)

    w = World(tmp)
    w.write_record({**w.record, "repo": "~/repo"})
    p = w.judge(env=w.env(HOME=str(w.root)))
    check("`~` in the repo of the record is expanded", p.returncode == 0,
          p.stdout + p.stderr)

    w = World(tmp)
    manifest = json.loads(
        (REPO / "build-hex" / ".claude-plugin" / "plugin.json").read_text())
    manifest["hooks"].setdefault("Stop", []).append({"hooks": [
        {"type": "command", "command": "true"}, {"type": "prompt"},
        {"type": "command", "command": "bash '/x/y.sh' --now"},
        {"type": "command", "command": "run.pyx"}]})
    other = w.root / "build-hex" / ".claude-plugin"
    other.mkdir(parents=True)
    (other / "plugin.json").write_text(json.dumps(manifest))
    w.scenario["events"][1] = init_event(
        [plugin("common"), plugin("build-hex", w.root / "build-hex")])
    w.scenario["debug"] = f"Registered {REGISTERED + 4} hooks from 9 plugins\n"
    p = w.judge()
    hooks = w.judgment().get("hooks_loaded", [])
    check("a hook with no script file, or no command, is listed: valid",
          p.returncode == 0 and "build-hex:Stop:true" in hooks
          and "build-hex:Stop:" in hooks, p.stdout + p.stderr)
    check("a shell hook is named by its script; `.pyx` is not a script",
          "build-hex:Stop:y.sh" in hooks and "build-hex:Stop:run.pyx" in hooks,
          str(hooks))


def invalid(tmp, name, change, reason, **expected):
    w = World(tmp)
    change(w)
    p = w.judge()
    j = w.judgment()
    got = " | ".join(j.get("invalid_reasons", []))
    check(f"invalid {name}: exit 1 and record written",
          p.returncode == 1 and j.get("valid") is False, p.stdout + p.stderr)
    check(f"invalid {name}: reason recorded and printed",
          reason in got and reason in p.stdout, f"{got} // {p.stdout}")
    summary = (f"INVALID verdict={j.get('verdict')} "
               f"acceptance={j.get('acceptance_verdict')} dir={w.jdir().resolve()}")
    printed = [f"  - {r}".encode(errors="backslashreplace").decode()
               for r in j.get("invalid_reasons", [])]
    check(f"invalid {name}: the summary line, then one line per reason, once",
          p.stdout.split("\n")[:-1] == [summary, *printed]
          and len(printed) == len(set(printed)), p.stdout)
    for key, value in expected.items():
        check(f"invalid {name}: {key}", j.get(key, "<absent>") == value,
              f"{j.get(key)!r}")
    check(f"invalid {name}: cleaned up", w.clean())


def test_invalid(tmp):
    def proof(text):
        return lambda w: w.scenario["files"].update({f"docs/proof/{w.id}.yaml": text})

    def plugins(*items):
        return lambda w: w.scenario["events"].__setitem__(1, init_event(list(items)))

    invalid(tmp, "rc", lambda w: w.scenario.update(rc=1), "exited with code 1",
            verdict="proven")
    invalid(tmp, "no init", lambda w: w.scenario["events"].pop(1),
            "no system/init event", session_id=None, hooks_loaded=[])
    invalid(tmp, "extra plugin",
            plugins(plugin("common"), plugin("build-hex"),
                    plugin("build-solo", source="build-solo@cepa")),
            "non-builtin plugins loaded are ['build-hex', 'build-solo', 'common']")
    invalid(tmp, "missing plugin", plugins(plugin("common")),
            "non-builtin plugins loaded are ['common'], expected "
            "['build-hex', 'common']")
    invalid(tmp, "registered count",
            lambda w: w.scenario.update(
                debug=f"Registered {REGISTERED - 1} hooks from 9 plugins\n"),
            f"registered {REGISTERED - 1} hooks", hooks_loaded=[],
            hooks_registered=REGISTERED - 1)
    invalid(tmp, "more hooks registered than declared",
            lambda w: w.scenario.update(
                debug=f"Registered {REGISTERED + 1} hooks from 9 plugins\n"),
            f"registered {REGISTERED + 1} hooks", hooks_loaded=[],
            hooks_registered=REGISTERED + 1)
    invalid(tmp, "no debug log", lambda w: w.scenario.update(debug=None),
            "no `Registered N hooks` line", hooks_loaded=[], hooks_registered=None)
    for name, text in (("not JSON", "{nope"), ("hooks a list", '{"hooks": []}'),
                       ("groups a number", '{"hooks": {"Stop": 5}}'),
                       ("group without hooks", '{"hooks": {"Stop": [{}]}}')):
        def malformed(w, text=text):
            fake = w.root / "build-hex" / ".claude-plugin"
            fake.mkdir(parents=True)
            (fake / "plugin.json").write_text(text)
            plugins(plugin("common"), plugin("build-hex", w.root / "build-hex"))(w)
        invalid(tmp, f"manifest {name}", malformed, "cannot read the hooks of",
                hooks_loaded=[], hooks_registered=REGISTERED)

    def no_hooks_key(w):
        fake = w.root / "build-hex" / ".claude-plugin"
        fake.mkdir(parents=True)
        (fake / "plugin.json").write_text("{}")
        plugins(plugin("common"), plugin("build-hex", w.root / "build-hex"))(w)
    invalid(tmp, "manifest with no hooks", no_hooks_key,
            f"the manifests declare {manifest_hooks(REPO / 'common')}")
    invalid(tmp, "no registered line", lambda w: w.scenario.update(debug="x\n"),
            "no `Registered N hooks` line", hooks_loaded=[], hooks_registered=None)
    other = {"type": "system", "subtype": "hook_response"}  # not a hook started
    invalid(tmp, "no hook ran",
            lambda w: w.scenario["events"].__setitem__(
                w.scenario["events"].index(HOOK_EVENT), other),
            "no hook_started event", hooks_loaded=[])
    invalid(tmp, "unreadable manifest",
            plugins(plugin("common"), plugin("build-hex", "/nonexistent")),
            "cannot read the hooks of /nonexistent", hooks_loaded=[])

    for guard, owner in (("proof-verdict-guard", "build-hex"),
                         ("proof-isolate-guard", "common")):
        def without(w, guard=guard, owner=owner):
            manifest = json.loads(
                (REPO / owner / ".claude-plugin" / "plugin.json").read_text())
            for groups in manifest["hooks"].values():
                for g in groups:
                    for h in g["hooks"]:
                        h["command"] = h["command"].replace(guard, "other")
            fake = w.root / owner / ".claude-plugin"
            fake.mkdir(parents=True)
            (fake / "plugin.json").write_text(json.dumps(manifest))
            other = "common" if owner == "build-hex" else "build-hex"
            plugins(plugin(owner, w.root / owner), plugin(other))(w)
        invalid(tmp, f"no {guard}", without, f"{guard} is not in hooks_loaded")

    invalid(tmp, "no proof", lambda w: w.scenario.update(files={}), "no file",
            verdict=None)
    invalid(tmp, "broken yaml", proof("verdict: [\n"), "unreadable (ParserError)",
            verdict=None)
    invalid(tmp, "list document", proof("- verdict: proven\n"),
            "unreadable (AttributeError)", verdict=None)
    invalid(tmp, "open verdict", proof("verdict: PROVEN\n"),
            "`verdict` is 'PROVEN', not one of proven, unproven, needs-human",
            verdict=None)


# Deep enough for the JSON parser to give up.
DEEP = "[" * 1_000_000 + "]" * 1_000_000  # 3.14.10 reads 100,000


def test_locked_artifacts(tmp):
    """A file the session left unreadable does not cost the record."""
    def lock(path):
        return lambda w: w.scenario.update(locked=[path.format(w.id)])

    invalid(tmp, "unreadable proof", lock("docs/proof/{}.yaml"),
            "cannot be copied (PermissionError)", verdict=None,
            acceptance_verdict="complete")

    w = World(tmp)
    lock(".claude/acceptance/{}.yaml")(w)
    p = w.judge()
    j = w.judgment()
    check("unreadable acceptance file: valid, null and warned",
          p.returncode == 0 and j.get("verdict") == "proven"
          and j.get("acceptance_verdict", 0) is None
          and "warning: acceptance" in p.stderr
          and "cannot be copied (PermissionError)" in p.stderr,
          p.stdout + p.stderr)
    check("unreadable acceptance file: cleaned up", w.clean())


def test_unreadable_after_launch(tmp):
    """A log or a carried file that cannot be read: invalid, record written."""
    for name in ("debug.log", "stream.jsonl"):
        for how, key, why in (("locked", "locked", "PermissionError"),
                              ("a directory", "swapped", "no regular file there")):
            invalid(tmp, f"{name} {how}",
                    lambda w: w.scenario.update(
                        {key: [str(w.jdir().resolve() / name)]}),
                    f"{name} ({why})", verdict="proven")

    target = Path(tmp) / "locked-target"
    target.write_text("status: complete\n")
    target.chmod(0)
    for name, path in (("topology", ".claude/topology"),
                       ("carried acceptance", ".claude/acceptance/{id}.yaml")):
        w = World(tmp, topology=None, base_links={path: str(target)})
        del w.scenario["files"][f".claude/acceptance/{w.id}.yaml"]
        p = w.judge()
        j = w.judgment()
        reason = f"{path.format(id=w.id)} (PermissionError)"
        check(f"unreadable {name}: invalid, record written with the reason",
              p.returncode == 1 and j.get("verdict") == "proven"
              and reason in " | ".join(j.get("invalid_reasons", [])),
              p.stdout + p.stderr)

    w = World(tmp)  # nothing can be read from or written to the judgment dir
    jdir = w.jdir().resolve()
    w.scenario["locked"] = [str(jdir)]
    w.scenario["files"] = {}  # nothing to copy: the dir itself is what is read
    try:
        p = w.judge()
    finally:
        if jdir.is_dir():
            jdir.chmod(0o755)
    last = (p.stderr.splitlines() or [""])[-1]
    check("a locked judgment dir: one line naming judgment.json, exit 1",
          p.returncode == 1 and last.startswith("bench: error after the launch: ")
          and "judgment.json" in last and "Traceback" not in p.stderr
          and w.clean(), f"rc={p.returncode} {p.stderr}")


def stays(w):
    return (f"warning: {w.reviewer} stayed after the session: remove it before "
            "judging this build again\n")


def test_locked_clone(tmp):
    def left(w):
        return list(Path("/tmp/cepa-bench").glob(f"{w.id}-*"))

    def sweep(w):  # a broken `bench` must not leave the clone behind
        for clone in left(w):
            if hasattr(os, "chflags"):
                subprocess.run(["chflags", "-R", "nouchg", str(clone)])
            if clone.is_symlink():
                clone.unlink()
                continue
            subprocess.run(["chmod", "-R", "u+rwx", str(clone)])
            shutil.rmtree(clone, ignore_errors=True)

    w = World(tmp)
    outside = w.root / "outside"
    outside.mkdir()
    outside.chmod(0o500)
    w.scenario["files"]["shut/deeper/f"] = "x"
    w.scenario["links"] = {"way-out": str(outside)}
    w.scenario["locked"] = ["shut/deeper", "shut"]
    try:
        p = w.judge()
        check("chmod 000 directories in the clone: removed, no warning",
              p.returncode == 0 and not left(w) and "warning" not in p.stderr,
              p.stdout + p.stderr)
        check("a symlink in the clone is not followed",
              stat.S_IMODE(outside.stat().st_mode) == 0o500,
              oct(outside.stat().st_mode))
    finally:
        sweep(w)
        outside.chmod(0o755)

    w = World(tmp)
    w.scenario["locked"] = ["."]
    try:
        p = w.judge()
        check("a chmod 000 clone itself: removed",
              p.returncode == 1 and not left(w) and "warning: the clone" not in p.stderr,
              p.stdout + p.stderr)
    finally:
        sweep(w)

    for shut in (".", ".git"):
        w = World(tmp)
        w.scenario.update(reviewer_tree=str(w.reviewer), locked=[shut])
        try:
            p = w.judge()
            check(f"chmod 000 on {shut!r} of the clone: the reviewer's tree is "
                  "removed too", not left(w) and not os.path.lexists(w.reviewer)
                  and stays(w) not in p.stderr and "warning: the" not in p.stderr,
                  p.stdout + p.stderr)
        finally:
            sweep(w)
            shutil.rmtree(w.reviewer, ignore_errors=True)

    for shut in (".git/config", ".git/HEAD", ".git/worktrees/{}/gitdir"):
        w = World(tmp)  # git cannot read the clone, or no longer knows the tree
        shut = shut.format(w.reviewer.name)
        w.scenario.update(reviewer_tree=str(w.reviewer), locked=[shut])
        try:
            p = w.judge()
            check(f"chmod 000 on {shut!r}: the reviewer's tree that stays is warned",
                  not left(w) and w.reviewer.is_dir()
                  and stays(w) in p.stderr, p.stdout + p.stderr)
        finally:
            sweep(w)
            shutil.rmtree(w.reviewer, ignore_errors=True)

    w = World(tmp)
    moved = w.root / "moved"
    w.scenario["files"]["inner/f"] = "x"
    w.scenario["locked"] = ["inner"]
    w.scenario["moved_to"] = str(moved)
    try:
        p = w.judge()
        check("a symlink where the clone was: not entered, and warned",
              stat.S_IMODE((moved / "inner").stat().st_mode) == 0
              and "warning: the clone" in p.stderr, p.stdout + p.stderr)
    finally:
        sweep(w)
        if (moved / "inner").is_dir():
            (moved / "inner").chmod(0o755)

    w = World(tmp)
    w.scenario.update(moved_to=str(w.root / "moved"),
                      link_to=str(w.root / "nowhere"))
    try:
        p = w.judge()
        check("a dangling symlink where the clone was: warned",
              len(left(w)) == 1 and "warning: the clone" in p.stderr,
              p.stdout + p.stderr)
    finally:
        sweep(w)

    # git follows the link and removes the tree behind it: the link stays.
    w = World(tmp)
    real = w.root / "reviewer-tree"
    w.scenario.update(reviewer_tree=str(real),
                      links={str(w.reviewer): str(real)})
    try:
        p = w.judge()
        check("a /tmp/proof-<id> left dangling by the removal: warned",
              w.reviewer.is_symlink() and not real.exists()
              and stays(w) in p.stderr, p.stdout + p.stderr)
    finally:
        w.reviewer.unlink(missing_ok=True)

    if not hasattr(os, "chflags"):
        print("  skip a clone that cannot be removed (no chflags)")
        return
    w = World(tmp)
    w.scenario["files"].update({"stuck": "x", "shut/f": "x"})
    w.scenario["frozen"] = ["stuck", "shut"]  # `shut` refuses the `chmod` too
    try:
        p = w.judge()
        stayed = left(w)
        warned = [f"warning: the clone {c} could not be removed"
                  for c in map(os.path.realpath, stayed)]
        check("a clone that cannot be removed: a warning with its path",
              p.returncode == 0 and len(stayed) == 1
              and warned[0].replace("/private", "")
              in p.stderr.replace("/private", ""), p.stderr)
    finally:
        sweep(w)

    w = World(tmp)
    w.scenario.update(reviewer_tree=str(w.reviewer),
                      frozen=[str(w.reviewer / "a.py")])
    try:
        p = w.judge()
        check("a reviewer's tree that cannot be removed: a warning with its path",
              p.returncode == 0 and w.reviewer.is_dir() and not left(w)
              and stays(w) in p.stderr, p.stdout + p.stderr)
    finally:
        subprocess.run(["chflags", "-R", "nouchg", str(w.reviewer)],
                       capture_output=True)
        shutil.rmtree(w.reviewer, ignore_errors=True)


def test_partial_clone(tmp):
    """The last check of this file has to see a clone that lost its `.git`."""
    Path("/tmp/cepa-bench").mkdir(exist_ok=True)
    partial = Path("/tmp/cepa-bench") / f"tbj-{os.getpid()}-0-partial"
    partial.mkdir()
    try:
        check("a partly removed clone counts as left", partial in clones_of(tmp))
    finally:
        partial.rmdir()


def test_stream_shapes(tmp):
    """Whatever the session emits, the record is written."""
    def event(index, value):
        return lambda w: w.scenario["events"].__setitem__(index, value)

    def usage(value):
        return event(-1, {**RESULT_EVENT, "modelUsage": value})

    good = [plugin("common"), plugin("build-hex")]
    for name, value in (("null", None), ("a string", "common"), ("a number", 5),
                        ("a list with a non-object", [*good, 1])):
        invalid(tmp, f"plugins {name}", event(1, init_event(value)),
                "`plugins` of system/init is not a list of objects", plugins=[],
                models=["claude-haiku-x", "claude-sonnet-x"])
    for name, value in (("null", None), ("a number", 7)):
        invalid(tmp, f"modelUsage {name}", usage(value),
                "`modelUsage` of the result event is not an object", models=[],
                cost_usd=1.25)

    def deep(w):
        w.scenario["events"][-1:-1] = [DEEP, DEEP]
    invalid(tmp, "nested stream line", deep, "nested too deep to read",
            verdict="proven")

    def cut(w, **how):
        w.scenario["events"].remove(RESULT_EVENT)
        w.scenario.update(how)
    for name, rc in (("exit 0", 0), ("crash", 1)):
        invalid(tmp, f"no result event, {name}", lambda w: cut(w, rc=rc),
                "the session ended without a result event", models=[],
                cost_usd=None)

    w = World(tmp)
    w.scenario["events"][-1] = {**RESULT_EVENT, "subtype": "error_max_turns"}
    w.scenario["rc"] = 1
    p = w.judge()
    j = w.judgment()
    check("an error result is still the result: cost and models recorded",
          j.get("cost_usd") == 1.25
          and j.get("models") == ["claude-haiku-x", "claude-sonnet-x"]
          and j.get("invalid_reasons") == ["claude exited with code 1"],
          p.stdout + p.stderr)

    w = World(tmp)
    w.scenario["events"].insert(-1, {**RESULT_EVENT, "total_cost_usd": 0.5,
                                     "modelUsage": {}})
    p = w.judge()
    check("two result events: the last one counts",
          p.returncode == 0 and w.judgment().get("cost_usd") == 1.25
          and len(w.judgment().get("models")) == 2, p.stdout + p.stderr)

    w = World(tmp)
    cut(w, sleep=60)
    p = w.judge("--timeout", "3")
    check("timeout with no result event: record written with both reasons",
          p.returncode == 1 and w.judgment().get("models") == []
          and "timed out after 3s" in p.stdout
          and "without a result event" in p.stdout, p.stdout + p.stderr)

    w = World(tmp)
    w.scenario["events"] = []
    p = w.judge()
    reasons = " | ".join(w.judgment().get("invalid_reasons", []))
    check("an empty stream: both events missed, no shape reason",
          p.returncode == 1 and "no system/init event" in reasons
          and "without a result event" in reasons
          and "is not a" not in reasons, p.stdout + p.stderr)

    w = World(tmp)
    w.scenario["debug_junk"] = True
    p = w.judge()
    j = w.judgment()
    check("a debug log with a byte that is not UTF-8: valid, hooks loaded",
          p.returncode == 0 and j.get("valid") is True
          and j.get("hooks_registered") == REGISTERED
          and "build-hex:PreToolUse:proof-verdict-guard.py"
          in j.get("hooks_loaded", []), p.stdout + p.stderr)

    def odd(w):
        w.scenario["events"][1] = {
            **init_event([{"name": 1, "version": [], "path": {}, "source": 2}]),
            "session_id": {"a": 1}, "claude_code_version": 3}
        w.scenario["events"][-1] = {**RESULT_EVENT, "total_cost_usd": "free"}
    invalid(tmp, "values of other types", odd, "plugins loaded are ['None']",
            session_id=None, claude_code_version=None, cost_usd=None,
            plugins=[{"name": None, "version": None, "path": None}])
    invalid(tmp, "integer cost",
            lambda w: (w.scenario["events"].__setitem__(
                -1, {**RESULT_EVENT, "total_cost_usd": 2}),
                w.scenario.update(rc=3)), "code 3", cost_usd=2)

    invalid(tmp, "a path that cannot be printed",
            event(1, init_event([plugin("common"),
                                 plugin("build-hex", "/x\ud800")])),
            "cannot read the hooks of /x")
    invalid(tmp, "huge registered count",
            lambda w: w.scenario.update(
                debug=f"Registered {'9' * 5000} hooks from 9 plugins\n"),
            "no `Registered N hooks` line")

    def deep_manifest(w):
        fake = w.root / "build-hex" / ".claude-plugin"
        fake.mkdir(parents=True)
        (fake / "plugin.json").write_text(DEEP)
        w.scenario["events"][1] = init_event(
            [plugin("common"), plugin("build-hex", w.root / "build-hex")])
    invalid(tmp, "nested manifest", deep_manifest, "cannot read the hooks of")

    for name, text in (("plain", "verdict: unproven\nverdict: proven\n"),
                       ("quoted", 'verdict: unproven\n"verdict": proven\n')):
        invalid(tmp, f"two verdict keys, {name}",
                lambda w: w.scenario["files"].update(
                    {f"docs/proof/{w.id}.yaml": text}),
                "more than one `verdict` key", verdict=None)

    w = World(tmp)
    w.scenario["files"].update({
        f"docs/proof/{w.id}.yaml":
            "verdict: proven\nx: {verdict: a}\nx: 1\n",
        f".claude/acceptance/{w.id}.yaml":
            "status: incomplete\nstatus: complete\n"})
    p = w.judge()
    check("a nested or other repeated key is fine; two status keys are not",
          p.returncode == 0 and w.judgment().get("verdict") == "proven"
          and w.judgment().get("acceptance_verdict", 0) is None
          and "more than one `status` key" in p.stderr, p.stdout + p.stderr)


def test_delegation(tmp):
    def said(*events):
        def change(w):
            w.scenario["events"].remove(DELEGATION)
            w.scenario["events"].extend(events)
        return change

    for name, events in (
            ("no delegation", ()),
            ("other subagent", (tool_use(subagent="common:completion-auditor"),)),
            ("other tool", (tool_use(name="Bash"),)),
            ("not a tool_use", (tool_use(kind="text"),)),
            ("empty content",
             ({"type": "assistant", "message": {"content": []}},)),
            ("not an assistant event", ({**DELEGATION, "type": "user"},))):
        invalid(tmp, name, said(*events),
                "no delegation to build-hex:proof-reviewer", verdict="proven")

    w = World(tmp)
    odd = [{"type": "assistant"}, {"type": "assistant", "message": "text"},
           {"type": "assistant", "message": {"content": "text"}},
           {"type": "assistant", "message": {"content": [
               "text", {"type": "tool_use", "name": "Agent", "input": "text"}]}}]
    beside_text = tool_use(name="Task")
    words = {"type": "text", "text": "now"}
    beside_text["message"]["content"][:] = [
        words, *beside_text["message"]["content"], words]
    said(*odd, beside_text, *odd)(w)
    p = w.judge()
    check("delegation by `Task` between text blocks, among other shapes: valid",
          p.returncode == 0, p.stdout + p.stderr)


def test_second_signal(tmp):
    w = World(tmp)
    w.scenario.update(sleep=60, stubborn=True)
    p = subprocess.Popen(w.argv(), env=w.env(), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    child = Path(str(w.capture) + ".child")
    end = time.monotonic() + 30
    while not (child.is_file() and child.read_text()) and time.monotonic() < end:
        time.sleep(0.05)
    p.send_signal(signal.SIGINT)
    # The child gone means the bench is now in the grace after its SIGTERM.
    in_grace = gone(int(child.read_text()))
    p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=30)
    pid = w.captured()["pid"]
    dead = gone(pid)
    if not dead:
        os.kill(pid, signal.SIGKILL)
    check("second signal: sent during the grace, exit is the first one's",
          in_grace and p.returncode == 128 + signal.SIGINT,
          f"rc={p.returncode} {out} {err}")
    check("second signal: the session that ignores SIGTERM dies", dead)
    check("second signal: cleaned up", w.clean())


def test_timeout(tmp):
    w = World(tmp)
    w.scenario.update(sleep=60, reviewer_tree=str(w.reviewer), on_term=True)
    w.scenario["files"][f"{w.reviewer}/broken.py"] = "left by the reviewer\n"
    start = time.monotonic()
    p = w.judge("--timeout", "3")
    check("timeout: the session is killed in time", time.monotonic() - start < 30)
    check("timeout: invalid, with the reason",
          p.returncode == 1 and "timed out after 3s" in p.stdout, p.stdout + p.stderr)
    child = Path(str(w.capture) + ".child")
    check("timeout: SIGTERM first, with time for the session to close",
          Path(str(w.capture) + ".term").is_file())
    check("timeout: the whole process group dies",
          child.is_file() and gone(int(child.read_text())))
    check("timeout: the clone and the proof tree are removed",
          w.clean() and not w.reviewer.exists())


def test_signals(tmp):
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        w = World(tmp)
        w.scenario.update(sleep=60, reviewer_tree=str(w.reviewer))
        p = subprocess.Popen(w.argv(), env=w.env(), stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        child = Path(str(w.capture) + ".child")
        end = time.monotonic() + 30
        while not (child.is_file() and child.read_text()) and time.monotonic() < end:
            time.sleep(0.05)
        p.send_signal(sig)
        out, err = p.communicate(timeout=30)
        check(f"{sig.name}: exit {128 + sig}", p.returncode == 128 + sig,
              f"rc={p.returncode} {out} {err}")
        check(f"{sig.name}: says it was interrupted",
              f"interrupted by signal {int(sig)}" in err, err)
        check(f"{sig.name}: the session and its child die",
              gone(w.captured()["pid"]) and gone(int(child.read_text())))
        check(f"{sig.name}: the clone and the proof tree are removed",
              w.clean() and not w.reviewer.exists())


def test_cleanup(tmp):
    w = World(tmp)
    w.scenario["reviewer_dir"] = str(w.reviewer)
    try:
        p = w.judge()
        check("a /tmp/proof-<id> that is no worktree of the repo is left alone, warned",
              p.returncode == 0 and w.reviewer.is_dir()
              and stays(w) in p.stderr, p.stdout + p.stderr)
    finally:
        shutil.rmtree(w.reviewer, ignore_errors=True)

    w = World(tmp)
    (w.home / "r1" / "judgments").write_text("a file where the dir goes")
    p = w.judge()
    check("a file where the judgments dir goes: refused, the clone removed",
          p.returncode == 2 and p.stderr.startswith("bench: refused: ")
          and p.stderr.count("\n") == 1 and not w.captured() and w.clean(),
          p.stderr)

    w = World(tmp)
    (w.bin / "claude").write_text("not a program")
    later = w.root / "later"  # a second `claude`, that would run if tried
    later.mkdir()
    (later / "claude").write_text(FAKE)
    (later / "claude").chmod(0o755)
    p = w.judge(env=w.env(PATH=os.pathsep.join(
        (str(w.bin), str(later), SAFE_PATH))))
    check("a `claude` that cannot be executed: refused",
          p.returncode == 2 and p.stderr.startswith("bench: refused: OSError: ")
          and p.stderr.count("\n") == 1 and not w.captured() and w.clean()
          and not w.jdir().exists(),
          f"rc={p.returncode} {p.stderr}")


def test_signal_during_cleanup(tmp):
    """Nothing was launched, so only the cleanup itself can ignore the signal.
    A `git` of the test sends it from inside the cleanup's first git call."""
    w = World(tmp, base_files={"docs/proof/{id}.yaml": "verdict: proven\n"})
    sent = w.root / "signal-sent"
    wrapper = w.bin / "git"
    wrapper.write_text(f'''#!/bin/sh
case "$*" in *"/cepa-bench/{w.id}-"*" worktree remove "*)
    : > "{sent}"; kill -INT "$PPID" ;;
esac
exec "{shutil.which("git")}" "$@"
''')
    wrapper.chmod(0o755)
    p = w.judge()
    check("a signal during the cleanup is ignored: the clone is removed",
          sent.is_file() and p.returncode == 2 and w.clean(),
          f"rc={p.returncode} {p.stderr}")


def test_fake_guard(tmp):
    """The fake claude does nothing outside the throwaway dir."""
    w = World(tmp)
    elsewhere = w.root / "elsewhere" / "cwd"
    elsewhere.mkdir(parents=True)
    w.scenario["reviewer_dir"] = str(w.root / "made-by-the-fake")
    p = subprocess.run([str(w.bin / "claude")], cwd=elsewhere, env=w.env(),
                       capture_output=True, text=True, timeout=60, input="")
    check("fake claude: refuses to run outside /tmp/cepa-bench",
          p.returncode != 0 and "refused to run" in p.stderr and not w.captured()
          and not (w.root / "made-by-the-fake").exists(), p.stderr)


def safe_env(tmp):
    """For a call of `bench` that needs no World."""
    return {**os.environ, "PATH": SAFE_PATH, "HOME": tmp}


def watch_bench_calls(tmp):
    """(calls of `bench` seen, those that could reach the real claude or HOME),
    both filled as this process starts them."""
    seen, unsafe = [], []
    home = os.environ.get("HOME")

    def hook(event, details):
        if event != "subprocess.Popen":
            return
        _, argv, _, env = details
        if not any(os.path.basename(str(a)) == "bench" for a in argv[:6]):
            return
        seen.append(argv)
        claude = env and shutil.which("claude", path=env.get("PATH", ""))
        if (env is None or (claude and not claude.startswith(tmp))
                or ("CEPA_BENCH_HOME" not in env and env.get("HOME") == home)):
            unsafe.append(argv[1:])

    sys.addaudithook(hook)
    return seen, unsafe


def test_usage(tmp):
    for name, argv in (("no --run", ["judge", "x"]), ("no subcommand", [])):
        p = subprocess.run([sys.executable, str(BENCH), *argv], env=safe_env(tmp),
                           capture_output=True, text=True, timeout=60)
        check(f"{name}: usage and exit 2",
              p.returncode == 2 and p.stderr.startswith("usage: bench")
              and "Traceback" not in p.stderr, f"rc={p.returncode} {p.stderr}")


def test_after_launch(tmp):
    w = World(tmp)  # a directory where the record goes: it cannot be written
    w.scenario["files"][f"{w.jdir().resolve()}/judgment.json/x"] = ""
    p = w.judge()
    check("an error after the launch is not reported as a refusal",
          p.returncode == 1 and "IsADirectoryError" in p.stderr
          and "refused" not in p.stderr and w.clean(), p.stderr)
    check("an error after the launch is one line",
          p.stderr.startswith("bench: error after the launch: ")
          and p.stderr.count("\n") == 1, p.stderr)


def dead_stream(argv, env, name, kind, **kw):
    """Starts `argv` with its stdout or stderr (`name`) unable to take a byte."""
    if kind == "closed":
        fd = {"stdout": 1, "stderr": 2}[name]
        argv = ["/bin/sh", "-c", f'exec "$@" {fd}>&-', "sh", *argv]
        end = subprocess.PIPE
    elif kind == "read-only":
        end = os.open(os.devnull, os.O_RDONLY)
    else:
        reader, end = os.pipe()
        os.close(reader)
    streams = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE, name: end}
    try:
        return subprocess.Popen(argv, env=env, stdin=subprocess.DEVNULL,
                                text=True, **streams)
    finally:
        if end != subprocess.PIPE:
            os.close(end)


DEAD = ("a pipe nobody reads", "read-only", "closed")


def test_dead_streams(tmp):
    def run(w, case, code, name="stderr", kind=DEAD[0], sig=None):
        p = dead_stream(w.argv(), w.env(), name, kind)
        child = Path(str(w.capture) + ".child")
        end = time.monotonic() + 30
        while sig and not child.is_file() and time.monotonic() < end:
            time.sleep(0.05)
        if sig:
            p.send_signal(sig)
        out, err = p.communicate(timeout=60)
        left = list(Path("/tmp/cepa-bench").glob(f"{w.id}-*"))
        for link in filter(Path.is_symlink, left):  # the clone that was moved
            link.unlink()
            left.remove(link)
        shutil.rmtree(w.reviewer, ignore_errors=True)
        told = (err == "" if name == "stdout" else
                out.startswith("valid ") and out.count("\n") == 1)
        check(f"{name} is {kind}, {case}: as usual, the clone removed",
              p.returncode == code and not left
              and (code != 0 or (told and w.judgment().get("valid") is True)),
              f"rc={p.returncode} left={left} {out} {err}")

    for kind in DEAD:
        run(World(tmp), "valid", 0, "stdout", kind)
        w = World(tmp)
        del w.scenario["files"][f".claude/acceptance/{w.id}.yaml"]
        w.scenario["reviewer_dir"] = str(w.reviewer)
        run(w, "two warnings", 0, "stderr", kind)
    w = World(tmp)
    del w.scenario["files"][f".claude/acceptance/{w.id}.yaml"]
    run(w, "no acceptance", 0)
    w = World(tmp)
    w.scenario["reviewer_dir"] = str(w.reviewer)
    run(w, "a /tmp/proof-<id> stays", 0)
    w = World(tmp)
    w.scenario["moved_to"] = str(w.root / "moved")
    run(w, "a symlink where the clone was", 0)
    w = World(tmp)
    w.write_record("not json")
    run(w, "refused", 2)
    w = World(tmp)
    w.scenario["sleep"] = 60
    run(w, "interrupted", 128 + signal.SIGTERM, sig=signal.SIGTERM)

    ascii_only = {"LC_ALL": "en_US.US-ASCII", "PYTHONUTF8": "0",
                  "PYTHONCOERCECLOCALE": "0"}
    w = World(tmp)  # the warning quotes a character the locale does not have
    w.scenario["files"][f".claude/acceptance/{w.id}.yaml"] = "status: \u00c9\n"
    p = dead_stream(w.argv(), w.env(**ascii_only), "stderr", "closed")
    out, _ = p.communicate(timeout=60)
    check("stderr is closed, an ASCII locale: valid, record written",
          p.returncode == 0 and out.startswith("valid ")
          and w.judgment().get("valid") is True, f"rc={p.returncode} {out}")

    # Two messages, the second with such a character: while the clone is made
    # another process creates /tmp/proof-<id>, and then git fails.
    w = World(tmp)
    (w.bin / "git").write_text(
        f'#!/bin/sh\ncase " $* " in *" clone "*) mkdir {w.reviewer}; '
        f"printf '\\303\\211\\n' >&2; exit 1;; esac\n"
        f'exec {shutil.which("git", path=SAFE_PATH)} "$@"\n')
    (w.bin / "git").chmod(0o755)
    try:
        p = dead_stream(w.argv(), w.env(**ascii_only), "stderr", DEAD[0])
        p.communicate(timeout=60)
        check(f"stderr is {DEAD[0]}, an ASCII locale, a warning and a refusal: "
              "exit 2", p.returncode == 2 and w.reviewer.is_dir()
              and not w.captured(), f"rc={p.returncode}")
    finally:
        shutil.rmtree(w.reviewer, ignore_errors=True)

    not_utf8 = ["judge", "x", "--run", "r", os.fsdecode(b"--\xff")]
    p = dead_stream([sys.executable, str(BENCH), *not_utf8], safe_env(tmp),
                    "stderr", "closed")
    p.communicate(timeout=60)
    check("stderr is closed, an argument that is not UTF-8: exit 2",
          p.returncode == 2, f"rc={p.returncode}")

    for kind in DEAD:
        for name, args, code in (("stderr", ["judge"], 2), ("stdout", ["--help"], 0)):
            p = dead_stream([sys.executable, str(BENCH), *args], safe_env(tmp),
                            name, kind)
            out, err = p.communicate(timeout=60)
            check(f"{name} is {kind}, {args[0]}: exit {code} and nothing said",
                  p.returncode == code and not out and not err,
                  f"rc={p.returncode} {out} {err}")


def test_locale(tmp):
    """The record, the manifests and the artifacts are UTF-8 in any locale."""
    w = World(tmp)
    manifest = json.loads(
        (REPO / "build-hex" / ".claude-plugin" / "plugin.json").read_text())
    manifest["hooks"].setdefault("Stop", []).append(
        {"hooks": [{"type": "command", "command": "\u00c9.py"}]})
    other = w.root / "build-hex" / ".claude-plugin"
    other.mkdir(parents=True)
    (other / "plugin.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    w.scenario["events"][1] = init_event(
        [plugin("common"), plugin("build-hex", w.root / "build-hex")])
    w.scenario["debug"] = f"Registered {REGISTERED + 1} hooks from 9 plugins\n"
    w.scenario["files"][f"docs/proof/{w.id}.yaml"] = "verdict: proven # \u00c9\n"
    (w.home / "r1" / "builds" / f"{w.id}.json").write_text(
        json.dumps({**w.record, "item_text": "\u00c9"}, ensure_ascii=False),
        encoding="utf-8")
    p = w.judge(env=w.env(LC_ALL="en_US.ISO8859-1", PYTHONUTF8="0",
                          PYTHONCOERCECLOCALE="0"))
    check("a latin-1 locale: valid, with the names and the text intact",
          p.returncode == 0
          and "build-hex:Stop:\u00c9.py" in w.judgment().get("hooks_loaded", [])
          and "\n\u00c9\n</change>" in w.captured()["argv"][1],
          p.stdout + p.stderr)


def test_help(tmp):
    p = subprocess.run([sys.executable, str(BENCH), "judge", "--help"],
                       env=safe_env(tmp), capture_output=True, text=True, timeout=60)
    check("the default timeout is one hour",
          "(default 3600)" in " ".join(p.stdout.split()), p.stdout)
    helps = " ".join(p.stdout.split())
    check("help: says what each argument is",
          "name of the bench run" in helps
          and "seconds before the session is killed" in helps, p.stdout)
    p = subprocess.run([sys.executable, str(BENCH), "--help"],
                       env=safe_env(tmp), capture_output=True, text=True, timeout=60)
    top = " ".join(p.stdout.split())
    check("help: says what the bench and `judge` are",
          "Measurement bench." in top
          and "judge one build in its own session" in top, p.stdout)


def test_leftovers(tmp):
    w = World(tmp)
    w.scenario.update(sleep=60, leave=True)
    stale = w.root / "stale-tree"
    git(w.repo, "worktree", "add", "-q", "--detach", str(stale))
    shutil.rmtree(stale)
    w.listed = w.worktree_list()
    relative = os.path.relpath(w.home)
    p = w.judge(env=w.env(CEPA_BENCH_HOME=relative))
    check("a process the session left behind is killed",
          p.returncode == 0 and gone(int(Path(str(w.capture) + ".child").read_text())),
          p.stdout + p.stderr)
    check("a relative CEPA_BENCH_HOME works from the clone",
          w.judgment().get("valid") is True
          and w.captured()["env"]["CEPA_TELEMETRY_DIR"].startswith("/"))
    check("the judged repo is not pruned",
          "prunable" in w.worktree_list() and w.clean())

    # A subdirectory passes the checks of the record and cannot be cloned.
    w = World(tmp)
    (w.repo / ".git" / "info" / "exclude").write_text("sub/\n")
    (w.repo / "sub").mkdir()
    w.write_record({**w.record, "repo": str(w.repo / "sub")})
    refused(w, "clone that cannot be made", "cannot clone the build")


def refused(w, name, message, *extra, **kw):
    w.capture.unlink(missing_ok=True)
    p = w.judge(*extra, **kw)
    one_line = (p.stderr.startswith("bench: refused: ")
                and not p.stderr.startswith("bench: refused: Refused")
                and p.stderr.count("\n") == 1)
    check(f"refused {name}: exit 2 with a message",
          p.returncode == 2 and message in p.stderr
          and (one_line or p.stderr.startswith("usage: ")),
          f"rc={p.returncode} {p.stderr[:2000]}")
    check(f"refused {name}: nothing launched or written",
          not w.captured() and not list(w.home.glob("r1/judgments/*/*"))
          and w.clean())


def test_refusals(tmp):
    w = World(tmp)
    good = dict(w.record)
    record = w.home / "r1" / "builds" / f"{w.id}.json"
    record.unlink()
    refused(w, "missing record", "cannot read the build record")
    w.write_record("{nope")
    refused(w, "unparseable record", "cannot read the build record")
    w.write_record("[1]")
    refused(w, "non-object record", "not a JSON object")
    for key in ("id", "repo", "base_commit", "branch", "item_text"):
        w.write_record({k: v for k, v in good.items() if k != key})
        refused(w, f"missing {key}",
                f"lacks the key `{key}` (a non-empty string)")
    w.write_record({**good, "item_text": 5})
    refused(w, "non-string value", "lacks the key `item_text`")
    w.write_record({**good, "item_text": " \n "})
    refused(w, "blank item_text", "lacks the key `item_text`")

    for key in ("repo", "base_commit", "branch", "item_text"):
        for what, char, message in (("NUL", "\0", ""),
                                    ("a lone surrogate", "\udcff",
                                     "UnicodeEncodeError")):
            w.write_record({**good, key: good[key] + char})
            refused(w, f"{what} in {key}", message)
    w.write_record({**good, "repo": "~no-such-user-here/r"})
    refused(w, "unknown `~user`", "RuntimeError")
    w.write_record(DEEP)
    refused(w, "record nested too deep", "RecursionError")
    w.write_record({**good, "item_text": "\u00e9" * 50_001})
    refused(w, "item_text too large", "`item_text` is 100002 bytes, over the "
            "limit of 100000: it goes on the command line")
    w.write_record({**good, "branch": "b" * 100_001})
    refused(w, "only item_text has a size limit", "bad branch")
    w.write_record({**good, "base_commit": w.base[:6]})
    refused(w, "a commit id under 7 digits", "bad base_commit")
    w.write_record({**good, "branch": "a\nb"})
    refused(w, "a branch with a newline", "bad branch")
    w.write_record({**good, "repo": str(w.root / "a\nb")})
    refused(w, "a message with a newline", "not a git repository")

    tree = git(w.repo, "rev-parse", "main^{tree}")
    orphan = git(w.repo, "commit-tree", tree, "-m", "orphan")
    for name, patch, message in (
            ("id mismatch", {"id": "other"}, f"is for id 'other', not '{w.id}'"),
            ("not a repo", {"repo": str(w.root / "bin")}, "not a git repository"),
            ("unknown commit", {"base_commit": "0" * 40}, "bad base_commit"),
            ("commit by name", {"base_commit": "main"}, "bad base_commit"),
            ("unknown branch", {"branch": "nope"}, "bad branch"),
            ("revision as branch", {"branch": "bench/x1~0"}, "bad branch"),
            ("not an ancestor", {"base_commit": orphan},
             f"base_commit {orphan[:12]} is not an ancestor of the tip of "
             "bench/x1")):
        w.write_record({**good, **patch})
        refused(w, name, message)
    w.write_record(good)
    refused(w, "bad build id", "invalid build id", build_id="../x")
    refused(w, "bad run name", "invalid run name", run="..")
    refused(w, "run name with a path", "invalid run name", run="r/../x")
    refused(w, "run name too long", "invalid run name", run="r" * 101)
    refused(w, "zero timeout", "from 1 to 10000000", "--timeout", "0")
    refused(w, "huge timeout", "from 1 to 10000000", "--timeout", "10000001")
    w.write_record("[1]")
    for seconds in ("1", "10000000"):  # accepted: the refusal is the record's
        refused(w, f"record, timeout {seconds}", "not a JSON object",
                "--timeout", seconds)
    w.write_record(good)
    w.reviewer.mkdir()
    try:
        refused(w, "leftover proof tree", "already exists: another proof of this "
                "key is running or left it behind. Remove it and run again")
        check("refused leftover proof tree: it is left alone", w.reviewer.is_dir())
    finally:
        shutil.rmtree(w.reviewer, ignore_errors=True)
    w.reviewer.symlink_to("nowhere")
    try:
        refused(w, "leftover dangling link", "already exists")
    finally:
        w.reviewer.unlink()
    only_git = w.root / "only-git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    refused(w, "no claude", "not on the PATH", env=w.env(PATH=str(only_git)))

    w = World(tmp, base_files={"docs/proof/{id}.yaml": "verdict: proven\n"})
    refused(w, "stale proof", f"already carries docs/proof/{w.id}.yaml: a stale "
            "proof would pass as this judgment")

    w = World(tmp, base_links={"docs/proof/{id}.yaml": "nowhere"})
    refused(w, "stale proof as a dangling link", "stale proof")

    for name, link, where in (("docs", "docs", "links"),
                              ("docs of the base", "docs", "base_links"),
                              ("docs/proof of the base", "docs/proof", "base_links")):
        w = World(tmp, **{where: {link: "nowhere"}})
        refused(w, f"{name} symlink", f"carries {link} as a symlink: the proof "
                "could come from elsewhere")

    w = World(tmp, links={"docs/proof": "nowhere"})  # excluded with its path
    p = w.judge()
    check("docs/proof as a symlink of the build is not there to be followed",
          p.returncode == 0, p.stdout + p.stderr)

    w = World(tmp, base_files={"docs/proof/{ID}.yaml": "verdict: proven\n"})
    w.scenario["files"] = {}
    if (w.repo.parent / "REPO").exists():
        refused(w, "stale proof in another case", "stale proof")
    else:
        print("  skip refused stale proof in another case (case-sensitive disk)")
        p = w.judge()
        check("a proof in another case is not this judgment's",
              p.returncode == 1 and w.judgment().get("verdict", 0) is None,
              p.stdout + p.stderr)


# `bench` with a `mkdtemp` that fails: the real /tmp/cepa-bench is shared.
NO_SCRATCH = """
import runpy, sys, tempfile
def mkdtemp(*args, **kwargs):
    raise OSError("no space for the clone")
tempfile.mkdtemp = mkdtemp
del sys.argv[0]
runpy.run_path(sys.argv[0], run_name="__main__")
"""


def test_no_clone_dir(tmp):
    w = World(tmp)
    argv = w.argv()
    argv[1:1] = ["-c", NO_SCRATCH]
    p = subprocess.run(argv, env=w.env(), capture_output=True, text=True, timeout=60)
    check("no directory for the clone: refused with the real cause",
          p.returncode == 2 and p.stderr
          == "bench: refused: OSError: no space for the clone\n"
          and not w.captured() and w.clean(), f"rc={p.returncode} {p.stderr}")


def test_largest_item(tmp):
    w = World(tmp)
    w.write_record({**w.record, "item_text": "x" * 100_000})
    p = w.judge()
    check("an item_text at the limit is judged", p.returncode == 0,
          p.stdout + p.stderr[:2000])


def test_default_home(tmp):
    w = World(tmp)
    fake_home = w.root / "user"
    (fake_home / ".claude").mkdir(parents=True)
    shutil.move(str(w.home), str(fake_home / ".claude" / "cepa-bench"))
    env = w.env(HOME=str(fake_home))
    del env["CEPA_BENCH_HOME"]
    p = w.judge(env=env)
    check("default home is ~/.claude/cepa-bench",
          p.returncode == 0 and (fake_home / ".claude" / "cepa-bench" / "r1"
                                 / "judgments" / w.id / "1" / "judgment.json").is_file(),
          p.stdout + p.stderr)


def clones_of(tmp):
    """The clones in /tmp/cepa-bench of this run: by the name of the build id,
    which a partly removed one keeps, or, whatever their name, by where a shared
    clone borrows its objects from (a repo under `tmp`)."""
    root = os.path.realpath(tmp) + os.sep
    found = []
    for clone in Path("/tmp/cepa-bench").glob("*"):
        if clone.name.startswith(f"tbj-{os.getpid()}-"):
            found.append(clone)
            continue
        try:
            borrows = (clone / ".git" / "objects" / "info" / "alternates").read_text()
        except OSError:
            continue
        if borrows.startswith(root):
            found.append(clone)
    return found


def main():
    with tempfile.TemporaryDirectory() as tmp:
        seen, unsafe = watch_bench_calls(tmp)

        def run(test):
            try:
                test(tmp)
            except Exception as e:  # one broken case must not hide the others
                check(f"{test.__name__} ran to the end", False, repr(e))

        # The scenarios share nothing: each World has its own repo, home and id.
        with ThreadPoolExecutor(4) as pool:
            list(pool.map(run, (
                test_valid, test_variants, test_other_shapes, test_invalid,
                test_timeout, test_signals, test_second_signal,
                test_signal_during_cleanup, test_delegation, test_cleanup,
                test_leftovers, test_refusals, test_default_home,
                test_fake_guard, test_help, test_usage,
                test_stream_shapes, test_largest_item,
                test_after_launch, test_dead_streams, test_locale, test_locked_artifacts,
                test_unreadable_after_launch, test_locked_clone,
                test_partial_clone, test_no_clone_dir)))
        check("every call of `bench` has the safe env", seen and not unsafe,
              str(unsafe))
        left = clones_of(tmp)
        check("no clone of this run is left in /tmp/cepa-bench", not left, str(left))
        for clone in left:
            shutil.rmtree(clone, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
