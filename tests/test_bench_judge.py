#!/usr/bin/env python3
"""`tests/eval/bench judge` (CS-1 of docs/spec/bancada-de-medicao.md), offline.

A fake `claude` on the PATH plays the judging session: it records what it was
given and emits the stream, the debug log and the files the scenario asks for.
The plugin manifests are the real ones of this tree. What only a real session
shows is in `tests/test_bench_judge_real_claude.py`.

    python3 tests/test_bench_judge.py
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "tests" / "eval" / "bench"
FAILURES = []

FAKE = r'''#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
from pathlib import Path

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
handoff.mkdir(parents=True, exist_ok=True)
(handoff / "HEAD.md").write_text("handoff of the judge")
if s.get("reviewer_tree"):
    git("worktree", "add", "--detach", s["reviewer_tree"], "HEAD")
if s.get("reviewer_dir"):
    Path(s["reviewer_dir"]).mkdir()
for event in s["events"]:
    print(json.dumps(event) if isinstance(event, dict) else event, flush=True)
print("fake stderr", file=sys.stderr)
Path(argv[argv.index("--debug-file") + 1]).write_text(s["debug"])
for path, text in s["files"].items():
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text)
if s.get("sleep"):
    child = subprocess.Popen(["sleep", str(s["sleep"])])
    if s.get("stubborn"):  # after the child started: it still dies of SIGTERM
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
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

    count = 0

    def __init__(self, tmp, topology="build-solo\n", extra_files=None,
                 links=None):
        World.count += 1
        self.id = f"tbj-{os.getpid()}-{World.count}"
        self.root = Path(tmp) / self.id
        self.repo = self.root / "repo"
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.capture = self.root / "capture.json"
        self.reviewer = Path("/tmp") / f"proof-{self.id}"
        for d in (self.repo, self.home / "r1" / "builds", self.bin):
            d.mkdir(parents=True)
        (self.bin / "claude").write_text(FAKE)
        (self.bin / "claude").chmod(0o755)
        git(self.repo, "init", "-q", "-b", "main")
        (self.repo / "a.py").write_text("x = 1\n")
        if topology is not None:
            (self.repo / ".claude").mkdir()
            (self.repo / ".claude" / "topology").write_text(topology)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-qc", "bench/x1")
        (self.repo / "a.py").write_text("x = 2\n")
        (self.repo / "b file.py").write_text("y = 1\n")
        for path, text in (extra_files or {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        for path, target in (links or {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).symlink_to(target)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "change")
        self.head = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "main")
        git(self.repo, "branch", "other")
        git(self.repo, "tag", "v1")
        self.refs = self.ref_list()
        self.listed = self.worktree_list()
        self.record = {"id": self.id, "repo": str(self.repo),
                       "base_commit": self.base[:12], "branch": "bench/x1",
                       "item_text": "AC1: x is 2 {braces}",
                       "config": "SECRET-ARM-NAME"}
        self.write_record(self.record)
        self.scenario = {
            "capture": str(self.capture), "rc": 0,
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
        env.update(PATH=f"{self.bin}{os.pathsep}{env['PATH']}",
                   CEPA_BENCH_HOME=str(self.home), FAKE_SCENARIO=str(path))
        env.update(extra)
        return env

    def argv(self, *extra, build_id=None, run="r1"):
        return [sys.executable, str(BENCH), "judge", build_id or self.id,
                "--run", run, *extra]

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
    (w.root / "gitconfig").write_text(f"[core]\n\thooksPath = {hook.parent}\n")
    hook.write_text(f"#!/bin/sh\ntouch {w.root}/git-hook-ran\n")
    hook.chmod(0o755)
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
    for piece in (w.id, w.base, w.head, "- a.py\n", "- b file.py\n",
                  "AC1: x is 2 {braces}", "run_in_background: false",
                  f"docs/proof/{w.id}.yaml", f".claude/acceptance/{w.id}.yaml",
                  "no queue item", "Do not fix any code", "not commit",
                  "not ask questions"):
        check(f"valid: the prompt has {piece!r}", piece in prompt or
              piece in " ".join(prompt.split()), prompt)
    check("valid: proof-reviewer is delegated first",
          0 <= prompt.find("build-hex:proof-reviewer")
          < prompt.find("common:completion-auditor"), prompt)
    check("valid: no extra record key, branch or expected verdict in the prompt",
          prompt and "SECRET-ARM-NAME" not in prompt and "bench/x1" not in prompt
          and not re.search(r"proven|unproven", prompt), prompt)
    cwd = c.get("cwd", "")
    check("valid: a detached throwaway clone at the branch tip",
          cwd.startswith(os.path.realpath("/tmp/cepa-bench") + os.sep)
          and c.get("head") == w.head and c.get("branch") == "", str(c)[:300])
    seen = json.loads(Path(str(w.capture) + ".repo").read_text())
    check("valid: the session's repo has no remote", seen["remotes"] == "", str(seen))
    check("valid: no other branch or tag of the judged repo is there",
          seen["refs"] == "refs/heads/bench/x1", str(seen))
    check("valid: git hooks are off", not (w.root / "git-hook-ran").exists())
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
             "verdict": "proven", "acceptance_verdict": "complete",
             "topology": "build-solo", "base_commit": w.base,
             "head_commit": w.head, "session_id": "sess-1",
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
    check("valid: the summary names verdict and dir",
          "verdict=proven" in p.stdout and str(d.resolve()) in p.stdout, p.stdout)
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
    w.scenario["files"] = {f"docs/proof/{w.id}.yaml": "verdict: needs-human\n"}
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

    name = f"tbj-{os.getpid()}-{World.count + 1}"
    w = World(tmp, extra_files={f".claude/acceptance/{name}.yaml": "status: complete\n"})
    del w.scenario["files"][f".claude/acceptance/{name}.yaml"]
    p = w.judge()
    check("acceptance already on the branch does not count as this judgment",
          p.returncode == 0 and w.judgment().get("acceptance_verdict", 0) is None
          and not (w.jdir() / "acceptance.yaml").exists(), p.stdout + p.stderr)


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
    for key, value in expected.items():
        check(f"invalid {name}: {key}", j.get(key, "<absent>") == value,
              f"{j.get(key)!r}")
    check(f"invalid {name}: cleaned up", w.clean())


def test_invalid(tmp):
    def proof(text):
        return lambda w: w.scenario["files"].update({f"docs/proof/{w.id}.yaml": text})

    def plugins(*items):
        return lambda w: w.scenario["events"].__setitem__(1, init_event(list(items)))

    invalid(tmp, "rc", lambda w: w.scenario.update(rc=3), "exited with code 3",
            verdict="proven")
    invalid(tmp, "no init", lambda w: w.scenario["events"].pop(1),
            "no system/init event", session_id=None, hooks_loaded=[])
    invalid(tmp, "extra plugin",
            plugins(plugin("common"), plugin("build-hex"),
                    plugin("build-solo", source="build-solo@cepa")),
            "non-builtin plugins loaded are ['build-hex', 'build-solo', 'common']")
    invalid(tmp, "missing plugin", plugins(plugin("common")),
            "non-builtin plugins loaded are ['common']")
    invalid(tmp, "registered count",
            lambda w: w.scenario.update(
                debug=f"Registered {REGISTERED - 1} hooks from 9 plugins\n"),
            f"registered {REGISTERED - 1} hooks", hooks_loaded=[],
            hooks_registered=REGISTERED - 1)
    invalid(tmp, "no registered line", lambda w: w.scenario.update(debug="x\n"),
            "no `Registered N hooks` line", hooks_loaded=[], hooks_registered=None)
    invalid(tmp, "no hook ran", lambda w: w.scenario["events"].remove(HOOK_EVENT),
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
    invalid(tmp, "broken yaml", proof("verdict: [\n"), "unreadable", verdict=None)
    invalid(tmp, "list document", proof("- verdict: proven\n"), "unreadable",
            verdict=None)
    invalid(tmp, "open verdict", proof("verdict: PROVEN\n"),
            "`verdict` is 'PROVEN'", verdict=None)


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
            ("not an assistant event", ({**DELEGATION, "type": "user"},))):
        invalid(tmp, name, said(*events),
                "no delegation to build-hex:proof-reviewer", verdict="proven")

    w = World(tmp)
    odd = [{"type": "assistant"}, {"type": "assistant", "message": "text"},
           {"type": "assistant", "message": {"content": "text"}},
           {"type": "assistant", "message": {"content": [
               "text", {"type": "tool_use", "name": "Agent", "input": "text"}]}}]
    said(*odd, tool_use(name="Task"), *odd)(w)
    p = w.judge()
    check("delegation by `Task`, among events of other shapes: valid",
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
    w.scenario.update(sleep=60, reviewer_tree=str(w.reviewer))
    start = time.monotonic()
    p = w.judge("--timeout", "3")
    check("timeout: the session is killed in time", time.monotonic() - start < 30)
    check("timeout: invalid, with the reason",
          p.returncode == 1 and "timed out after 3s" in p.stdout, p.stdout + p.stderr)
    child = Path(str(w.capture) + ".child")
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
        check(f"{sig.name}: the session and its child die",
              gone(w.captured()["pid"]) and gone(int(child.read_text())))
        check(f"{sig.name}: the clone and the proof tree are removed",
              w.clean() and not w.reviewer.exists())


def test_cleanup(tmp):
    w = World(tmp)
    w.scenario["reviewer_dir"] = str(w.reviewer)
    try:
        p = w.judge()
        check("a /tmp/proof-<id> that is no worktree of the repo is left alone",
              p.returncode == 0 and w.reviewer.is_dir(), p.stdout + p.stderr)
    finally:
        shutil.rmtree(w.reviewer, ignore_errors=True)

    w = World(tmp)
    (w.home / "r1" / "judgments").write_text("a file where the dir goes")
    p = w.judge()
    check("an exception midway still removes the clone",
          p.returncode != 0 and not w.captured() and w.clean(), p.stderr)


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
    check(f"refused {name}: exit 2 with a message",
          p.returncode == 2 and message in p.stderr, f"rc={p.returncode} {p.stderr}")
    check(f"refused {name}: nothing launched or written",
          not w.captured() and not (w.home / "r1" / "judgments").exists()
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
        refused(w, f"missing {key}", f"lacks the key `{key}`")
    w.write_record({**good, "item_text": 5})
    refused(w, "non-string value", "lacks the key `item_text`")

    tree = git(w.repo, "rev-parse", "main^{tree}")
    orphan = git(w.repo, "commit-tree", tree, "-m", "orphan")
    for name, patch, message in (
            ("id mismatch", {"id": "other"}, "is for id 'other'"),
            ("not a repo", {"repo": str(w.root / "bin")}, "not a git repository"),
            ("unknown commit", {"base_commit": "0" * 40}, "bad base_commit"),
            ("commit by name", {"base_commit": "main"}, "bad base_commit"),
            ("unknown branch", {"branch": "nope"}, "bad branch"),
            ("revision as branch", {"branch": "bench/x1~0"}, "bad branch"),
            ("not an ancestor", {"base_commit": orphan}, "not an ancestor")):
        w.write_record({**good, **patch})
        refused(w, name, message)
    w.write_record(good)
    refused(w, "bad build id", "invalid build id", build_id="../x")
    refused(w, "bad run name", "invalid run name", run="..")
    refused(w, "zero timeout", "greater than zero", "--timeout", "0")
    w.reviewer.mkdir()
    try:
        refused(w, "leftover proof tree", "already exists")
        check("refused leftover proof tree: it is left alone", w.reviewer.is_dir())
    finally:
        shutil.rmtree(w.reviewer, ignore_errors=True)
    only_git = w.root / "only-git"
    only_git.mkdir()
    (only_git / "git").symlink_to(shutil.which("git"))
    refused(w, "no claude", "not on the PATH", env=w.env(PATH=str(only_git)))

    name = f"tbj-{os.getpid()}-{World.count + 1}"
    w = World(tmp, extra_files={f"docs/proof/{name}.yaml": "verdict: proven\n"})
    refused(w, "stale proof", "stale proof")

    name = f"tbj-{os.getpid()}-{World.count + 1}"
    w = World(tmp, links={f"docs/proof/{name}.yaml": "nowhere"})
    refused(w, "stale proof as a dangling link", "stale proof")

    for link in ("docs", "docs/proof"):
        w = World(tmp, links={link: "nowhere"})
        refused(w, f"{link} symlink", f"carries {link} as a symlink")

    name = f"tbj-{os.getpid()}-{World.count + 1}"
    w = World(tmp, extra_files={f"docs/proof/{name.upper()}.yaml": "verdict: proven\n"})
    w.scenario["files"] = {}
    if (w.repo.parent / "REPO").exists():
        refused(w, "stale proof in another case", "stale proof")
    else:
        print("  skip refused stale proof in another case (case-sensitive disk)")
        p = w.judge()
        check("a proof in another case is not this judgment's",
              p.returncode == 1 and w.judgment().get("verdict", 0) is None,
              p.stdout + p.stderr)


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


def main():
    with tempfile.TemporaryDirectory() as tmp:
        for test in (test_valid, test_variants, test_invalid, test_timeout,
                     test_signals, test_second_signal,
                     test_delegation, test_cleanup, test_leftovers,
                     test_refusals, test_default_home):
            try:
                test(tmp)
            except Exception as e:  # one broken case must not hide the others
                check(f"{test.__name__} ran to the end", False, repr(e))
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
