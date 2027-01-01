#!/usr/bin/env python3
"""`tests/eval/bench judge --bounce` (CS-6 of docs/spec/bancada-de-medicao.md),
offline.

The `Blind` world of `test_bench_judge_blind.py`, with a builder and a judge that
number their calls: call 0 of the builder is the `rebuild`, the next ones are the
bounces; the judge answers the verdicts of the scenario in order.

    python3 tests/test_bench_bounce.py
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_judge_blind import JUDGE, Blind, commit, historical, write
from test_bench_rebuild import (BENCH, CONFIG, FAILURES, FAKE, bench, check, dies,
                                equal, git)

# Each call of a fake writes `<capture>.<n>` and knows its own n.
NUMBER = r'''
n = len([p for p in Path(s["capture"]).parent.glob(Path(s["capture"]).name + ".*")
         if p.suffix[1:].isdigit()])
s["capture"] += f".{n}"
'''


def numbered(script, more):
    loaded = next(line for line in script.split("\n") if line.startswith("s = json."))
    changed = script.replace(loaded, loaded + NUMBER + more, 1)
    assert changed != script
    return changed


BUILDER = numbered(FAKE, r'''
if n:
    s["shell"] = s.get("resumed", {}).get(str(n), [
        f"echo 'x = {n + 2}' > a.py",
        f"git -c user.name=b -c user.email=b@b commit -qam fix{n}"])
    s.update(s.get("call", {}).get(str(n), {}))
''')

SEQ_JUDGE = numbered(JUDGE, r'''
import time
said = s["verdicts"][min(n, len(s["verdicts"]) - 1)]
stopped = "stopped_by: none\n" if said == "needs-human" else ""
''').replace('"verdict: proven\\n"',
             'f"verdict: {said}\\n{stopped}why: call {n} says {{dir}} is wrong\\n"') + r'''
if n in s.get("hang", []):
    Path(s["capture"] + ".hung").write_text("")
    time.sleep(60)
if n in s.get("fail", []):
    sys.exit(3)
'''


class Chain(Blind):
    def __init__(self, tmp, *verdicts):
        super().__init__(tmp)
        self.fake.write_text(BUILDER)
        (self.bin / "claude").write_text(SEQ_JUDGE)
        self.judge_scenario["verdicts"] = list(verdicts)

    def judge_argv(self, ident, *extra):
        return [*super().judge_argv(ident), "--bounce", *extra]

    def bounce(self, ident, *extra, env=None):
        return subprocess.run(self.judge_argv(ident, *extra),
                              env=env or self.judge_env(), capture_output=True,
                              text=True, timeout=90)

    def calls(self, path):
        found = [p for p in path.parent.glob(path.name + ".*")
                 if p.suffix[1:].isdigit()]
        return [json.loads(p.read_text())
                for p in sorted(found, key=lambda p: int(p.suffix[1:]))]

    def builds_made(self):
        return self.calls(self.capture)

    def judged(self):
        return self.calls(self.judge_capture)

    def chain_path(self, ident):
        return self.home / "r1" / "judgments" / ident / "bounces.json"

    def chain(self, ident):
        path = self.chain_path(ident)
        return json.loads(path.read_text()) if path.is_file() else {}


    def chain_bytes(self, ident):
        path = self.chain_path(ident)
        return path.read_bytes() if path.is_file() else None

    def record_of(self, ident):
        return json.loads((self.builds / f"{ident}.json").read_text())

    def edit_record(self, ident, **changes):
        record = {**self.record_of(ident), **changes}
        (self.builds / f"{ident}.json").write_text(json.dumps(
            {k: v for k, v in record.items() if v is not ...}))

    def bounce_dirs(self, ident):
        return sorted(p.name for p in (self.builds / ident / "bounces").glob("*"))

    def bounce_record(self, ident, n):
        path = self.builds / ident / "bounces" / str(n) / "bounce.json"
        return json.loads(path.read_text()) if path.is_file() else {}

    def branches(self):
        return git(self.repo, "for-each-ref", "--format=%(refname:short)",
                   "refs/heads/bench").split()

    def judgments_made(self, ident):
        return sorted(p.name for p in self.chain_path(ident).parent.glob("*")
                      if p.name.isdecimal())


def a_pass(w, ident, number, verdict, n=None):
    branch = f"bench/{ident}" + (f"-{n}" if n else "")
    return {"build_head": git(w.repo, "rev-parse", branch), "branch": branch,
            "judgment": number, "verdict": verdict, "bounce": n}


def chain_record(ident, first, bounces, final, passes, repo_first=None):
    return {"id": ident, "first_pass_verdict": first, "bounces": bounces,
            "final_verdict": final, "repo_first_verdict": repo_first,
            "passes": passes}


def chain_line(w, ident, first, bounces, final):
    return (f"chain id={ident} first_pass={first} bounces={bounces} "
            f"final={final} record={w.chain_path(ident).resolve()}\n")


def judged_line(w, ident, n, verdict):
    path = w.chain_path(ident).resolve().parent / str(n)
    return f"valid verdict={verdict} acceptance=complete dir={path}\n"


def frame(verdict, blind):
    return ("An independent reviewer judged your work on this item and did not "
            f"accept it.\nVerdict: {verdict}.\n\n"
            "This directory holds your work as it was judged; anything done after "
            "that is not\nhere. The reviewer saw it as a single commit, "
            f"{blind}, which does not exist here.\n\n"
            "Fix what the reviewer points at and commit on the current branch. Do "
            "not push.\nNobody will answer questions: decide and go on.\n\n"
            "What the reviewer wrote:\n\n")


def said(verdict, call):
    stopped = "stopped_by: none\n" if verdict == "needs-human" else ""
    return (f"--- proof.yaml ---\nverdict: {verdict}\n{stopped}why: call {call} says "
            "{dir} is wrong\n\n\n--- acceptance.yaml ---\nstatus: complete\n")


def test_each_step(tmp):
    """What a bounce launches and what is written of it."""
    w = Chain(tmp, "unproven", "needs-human", "proven")
    w.scenario["events"][1] = w.init("p1", "p2")
    ident = w.built()
    first_record = (w.builds / f"{ident}.json").read_bytes()
    first_tip = w.tip(ident)
    first_head = git(w.repo, "rev-parse", first_tip)
    built = w.builds_made()[0]
    p = w.bounce(ident)
    passes = [a_pass(w, ident, 1, "unproven"),
              a_pass(w, ident, 2, "needs-human", 1),
              a_pass(w, ident, 3, "proven", 2)]
    equal("steps: the record, whole", w.chain(ident),
          chain_record(ident, "unproven", 2, "proven", passes))
    equal("steps: indented JSON, no partial left",
          (w.chain_bytes(ident), list(w.chain_path(ident).parent.glob("*.tmp"))),
          ((json.dumps(w.chain(ident), indent=2) + "\n").encode(), []))
    equal("steps: stdout", (p.stdout, p.stderr),
          (judged_line(w, ident, 1, "unproven")
           + judged_line(w, ident, 2, "needs-human")
           + judged_line(w, ident, 3, "proven")
           + chain_line(w, ident, "unproven", 2, "proven"), ""))
    builds, judged = w.builds_made(), w.judged()
    bdir = w.builds.resolve() / ident / "bounces" / "1"
    blind = w.judgment(ident, 1)["head_commit"]
    one = builds[1]
    equal("steps: the text, whole", one["argv"][0],
          frame("unproven", blind) + said("unproven", 0))
    equal("steps: the second text has the second verdict and commit",
          builds[2]["argv"][0],
          frame("needs-human", w.judgment(ident, 2)["head_commit"])
          + said("needs-human", 1))
    equal("steps: the command of the configuration, the task replaced, resumed",
          one["argv"][1:],
          [*(a.replace(str(w.builds.resolve() / ident), str(bdir))
             for a in built["argv"][1:]), "--resume", "sess-1"])
    equal("steps: the environment is that of the configuration",
          [one["env"].get(k) for k in ("BUILD_DIR", "CEPA_AUTONOMOUS_RUN_ID",
                                       "CEPA_TELEMETRY_DIR")],
          [f"{bdir}/x", "unattended", f"{bdir}/telemetry"])
    equal("steps: the same directory, on `item`, at the tip judged",
          [(b["cwd"], b["branch"], b["head"], b["status"], b["remotes"])
           for b in builds[1:]],
          [(built["cwd"], "item", first_head, "", ""),
           (built["cwd"], "item", passes[1]["build_head"], "", "")])
    equal("steps: each pass on its own branch, the first where it was",
          (w.branches(), w.tip(ident), w.show(f"bench/{ident}:a.py"),
           w.show(f"bench/{ident}-1:a.py"), w.show(f"bench/{ident}-2:a.py")),
          (sorted([f"bench/{ident}", f"bench/{ident}-1", f"bench/{ident}-2"]),
           first_tip, "x = 2", "x = 3", "x = 4"))
    record = w.bounce_record(ident, 1)
    equal("steps: the bounce record",
          [record.get(k) for k in (
              "id", "bounce", "resumed_from", "branch", "valid",
              "invalid_reasons", "session_id", "head_commit", "weighted_tokens",
              "cost_usd", "model")],
          [ident, 1, first_head, f"bench/{ident}-1", True, [], "sess-1",
           passes[1]["build_head"], 431.0, 1.25, "model-x"])
    equal("steps: the commits of the bounce record are all since the base",
          record.get("commits"),
          git(w.repo, "rev-list", "--reverse",
              f"{w.base}..bench/{ident}-1").split())
    equal("steps: the logs of a bounce",
          (w.bounce_dirs(ident), sorted(f.name for f in bdir.glob("*.*"))),
          (["1", "2"], ["bounce.json", "debug.log", "stderr.log", "stream.jsonl"]))
    equal("steps: the build record and the key file as `rebuild` left them",
          ((w.builds / f"{ident}.json").read_bytes(), w.key().count("\n")),
          (first_record, 1))
    check("steps: no arm or configuration in the record",
          "toy" not in w.chain_bytes(ident).decode().replace(str(w.home), ""))
    equal("steps: no tree left", w.left(ident), [])
    # The later judgings are as blind as the first.
    for n, (seen, one) in enumerate(zip(judged, passes), 1):
        head = w.judgment(ident, n)["head_commit"]
        equal(f"judging {n}: branch, refs, clean, alone",
              (seen["branch"], seen["refs"], seen["status"], seen["remotes"],
               seen["siblings"]),
              (f"bench/{ident}", f"refs/heads/bench/{ident}", "", "",
               [seen["cwd"]]))
        commits = [line for line in seen["log"].split("\n") if "|" in line]
        equal(f"judging {n}: one commit on the base, the same message",
              (commits[0].split("|")[:2], commits[0].split("|")[-1],
               [c.split("|")[0] for c in commits[1:]]),
              ([head, w.base], "The change under review",
               git(w.repo, "rev-list", w.base).split()))
        equal(f"judging {n}: the prompt differs from the first only in the commit",
              seen["prompt"], judged[0]["prompt"].replace(
                  w.judgment(ident, 1)["head_commit"], head))
        equal(f"judging {n}: of the tip of its pass",
              (w.judgment(ident, n)["build_head_commit"],
               w.judgment(ident, n)["attempt"]), (one["build_head"], n))

    before = (w.chain_bytes(ident), w.branches())
    shutil.rmtree(w.configs)  # a finished chain asks for nothing
    p = w.bounce(ident)
    equal("finished: the result, exit 0, nothing launched",
          (p.returncode, p.stdout, p.stderr, len(w.builds_made()),
           len(w.judged()), (w.chain_bytes(ident), w.branches())),
          (0, chain_line(w, ident, "unproven", 2, "proven"), "", 3, 3, before))


def test_proven_at_once(tmp):
    w = Chain(tmp, "proven")
    ident = w.built()
    p = w.bounce(ident)
    equal("first proven: no bounce",
          (p.returncode, w.chain(ident), len(w.builds_made()),
           w.bounce_dirs(ident)),
          (0, chain_record(ident, "proven", 0, "proven",
                           [a_pass(w, ident, 1, "proven")]), 1, []))


def test_reuse(tmp):
    """The first pass is a judgment that is already there, of the same tip."""
    w = Chain(tmp, "proven", "unproven", "proven", "proven")
    ident = w.built()
    plain = [sys.executable, str(BENCH), "judge", ident, "--run", "r1"]
    for _ in range(3):
        subprocess.run(plain, env=w.judge_env(), capture_output=True, timeout=60)
    first = w.chain_path(ident).parent / "1" / "judgment.json"

    def change(**changes):
        first.write_text(json.dumps({**json.loads(first.read_text()), **changes}))

    change(build_head_commit=w.base)  # of another tip
    second = w.chain_path(ident).parent / "2" / "judgment.json"
    # The order is that of the numbers: 10 is not before 2.
    shutil.copytree(second.parent, second.parent.parent / "10")
    later = second.parent.parent / "10" / "judgment.json"
    later.write_text(json.dumps({**json.loads(later.read_text()),
                                 "verdict": "proven"}))
    w.bounce(ident)
    equal("reuse: the first valid one of the tip; then one judging per bounce",
          (w.chain(ident)["passes"][0]["judgment"],
           w.chain(ident)["first_pass_verdict"], len(w.judged()),
           w.chain(ident)["passes"][1]["judgment"]),
          (2, "unproven", 4, 11))

    w = Chain(tmp, "proven", "proven")
    ident = w.built()
    subprocess.run([sys.executable, str(BENCH), "judge", ident, "--run", "r1"],
                   env=w.judge_env(), capture_output=True, timeout=60)
    first = w.chain_path(ident).parent / "1" / "judgment.json"
    change(valid=False)
    w.bounce(ident)
    equal("reuse: not an invalid one",
          (w.chain(ident)["passes"][0]["judgment"], len(w.judged())), (2, 2))

    w = Chain(tmp, "unproven", "proven")
    w.scenario["resumed"] = {"1": []}  # the bounce commits nothing
    ident = w.built()
    w.bounce(ident)
    equal("a bounce with no commit is judged again, not read from the last pass",
          (w.chain(ident)["final_verdict"], w.chain(ident)["bounces"],
           len(w.judged()), [p["judgment"] for p in w.chain(ident)["passes"]]),
          ("proven", 1, 2, [1, 2]))


def refused(w, ident, name, line, env=None):
    p = w.bounce(ident, env=env)
    check(f"{name}: refused with the line",
          p.returncode == 2 and p.stdout == ""
          and p.stderr == f"bench: refused: {line}\n",
          f"{p.returncode} {p.stderr!r}")
    equal(f"{name}: nothing launched or written",
          (len(w.builds_made()), w.judged(), w.chain_bytes(ident),
           w.bounce_dirs(ident), w.judgments_made(ident)), (1, [], None, [], []))


def test_refusals(tmp):
    w = Chain(tmp, "unproven")
    ident = w.built()
    record = w.record_of(ident)
    path = w.builds / f"{ident}.json"
    original = path.read_bytes()

    def case(name, line, **changes):
        w.edit_record(ident, **changes)
        refused(w, ident, name, line)
        path.write_bytes(original)

    case("invalid build", "the build is not valid: there is nothing to resume",
         valid=False)
    for key in ("session_id", "tree"):
        for value in (..., None, "", 5):
            case(f"{key} = {value!r}", f"the build record has no `{key}`",
                 **{key: value})
    scratch = Path("/tmp/cepa-bench").resolve()
    for name, tree in (("outside", w.root / f"{ident}-x"),
                       ("deeper", scratch / "a" / f"{ident}-x"),
                       ("another build", scratch / "ffffffff-x"),
                       ("no dash", scratch / ident)):
        case(f"a tree {name}", f"the tree of the build record, {tree}, is not one "
             "of this build in /tmp/cepa-bench", tree=str(tree))
    Path(record["tree"]).mkdir()
    refused(w, ident, "a tree that is there",
            f"{record['tree']} already exists: another bounce of this build is "
            "running or left it behind. Remove it and run again")
    check("a tree that is there stays", Path(record["tree"]).is_dir())
    Path(record["tree"]).rmdir()

    key = w.home / "r1" / "key.jsonl"
    line = key.read_text()
    none = (f"no line of {ident} in {key.resolve()}: which configuration built it "
            "is not known")
    for name, text in (("another id", line.replace(ident, "ffffffff")),
                       ("no config", json.dumps({"id": ident}) + "\n")):
        key.write_text(text)
        refused(w, ident, f"key file, {name}", none)
    key.unlink()
    refused(w, ident, "no key file", none)
    key.write_text(line)

    config = w.configs / "toy.yaml"
    text = config.read_text()
    changed = ("the configuration no longer has the model and plugins the build "
               "was made with: model-x, ['p1', 'p2']")
    for name, old, new in (("model", "model: model-x", "model: model-y"),
                           ("plugins", "[p2, p1]", "[p1]")):
        config.write_text(text.replace(old, new))
        refused(w, ident, f"another {name}", changed)
    config.write_text(text.replace(sys.executable, "no-such-program"))
    refused(w, ident, "no program", "'no-such-program' is not on the PATH")
    config.unlink()
    refused(w, ident, "no configuration",
            f"there is no configuration {config.resolve()}")
    config.write_text(text)

    claude = w.bin / "claude"
    claude.rename(w.bin / "kept")
    refused(w, ident, "no claude", "`claude` is not on the PATH")
    (w.bin / "kept").rename(claude)
    reviewer = Path("/tmp") / f"proof-{ident}"
    reviewer.mkdir()
    refused(w, ident, "a reviewer tree",
            f"{reviewer} already exists: another proof of this key is running or "
            "left it behind. Remove it and run again")
    reviewer.rmdir()
    p = subprocess.run([sys.executable, str(BENCH), "judge", "../x", "--run", "r1",
                        "--bounce"], env=w.judge_env(), capture_output=True,
                       text=True, timeout=60)
    equal("a bad id", (p.returncode, p.stderr),
          (2, "bench: refused: invalid build id '../x': use letters, digits, '.', "
              "'_', '-', starting with a letter or digit\n"))
    (w.home / "r1" / "list.json").write_text("{}")
    refused(w, ident, "a changed list",
            f"the item list {(w.home / 'r1' / 'list.json').resolve()} changed "
            "after it was frozen")


def test_invalid_judgment(tmp):
    w = Chain(tmp, "unproven", "unproven", "proven")
    w.judge_scenario["fail"] = [1]
    ident = w.built()
    p = w.bounce(ident)
    waiting = a_pass(w, ident, None, None, 1)
    equal("invalid judgment: the chain stops, the bounce counts, no final",
          (p.returncode, w.chain(ident)),
          (1, chain_record(ident, "unproven", 1, None,
                           [a_pass(w, ident, 1, "unproven"), waiting])))
    bad = w.chain_path(ident).resolve().parent / "2"
    equal("invalid judgment: the reasons are printed", p.stdout,
          judged_line(w, ident, 1, "unproven")
          + f"INVALID verdict=unproven acceptance=complete dir={bad}\n"
          "  - claude exited with code 3\n"
          + chain_line(w, ident, "unproven", 1, None))
    p = w.bounce(ident)
    equal("continued: judged, not built again",
          (p.returncode, len(w.builds_made()), len(w.judged()), w.chain(ident)),
          (0, 2, 3, chain_record(ident, "unproven", 1, "proven", [
              a_pass(w, ident, 1, "unproven"), a_pass(w, ident, 3, "proven", 1)])))

    w = Chain(tmp, "unproven", "proven")
    w.judge_scenario["fail"] = [0]
    ident = w.built()
    p = w.bounce(ident)
    equal("an invalid first pass: no verdict, no bounce",
          (p.returncode, w.chain(ident), len(w.builds_made())),
          (1, chain_record(ident, None, 0, None,
                           [a_pass(w, ident, None, None)]), 1))


def test_invalid_bounce(tmp):
    for name, call, reason in (
            ("failed", {"rc": 1}, "the session exited with code 1"),
            ("another session", None,
             "the session is sess-2, not the one resumed, sess-1")):
        w = Chain(tmp, "unproven", "proven")
        if call is None:
            call = {"events": [{**w.init("p1", "p2"), "session_id": "sess-2"},
                               *w.scenario["events"][2:]]}
        w.scenario["call"] = {"1": call}
        ident = w.built()
        p = w.bounce(ident)
        first = [a_pass(w, ident, 1, "unproven")]
        equal(f"{name}: the chain stops, the bounce does not count",
              (p.returncode, w.chain(ident), w.bounce_record(ident, 1)["valid"],
               w.bounce_record(ident, 1)["invalid_reasons"], w.left(ident)),
              (1, chain_record(ident, "unproven", 0, None, first), False,
               [reason], []))
        bdir = w.builds.resolve() / ident / "bounces" / "1"
        equal(f"{name}: the reasons are printed", p.stdout,
              judged_line(w, ident, 1, "unproven")
              + f"INVALID bounce=1 dir={bdir}\n  - {reason}\n"
              + chain_line(w, ident, "unproven", 0, None))
        p = w.bounce(ident)
        builds = w.builds_made()
        equal(f"{name}: continued from the last judged tip, on the next branch",
              (p.returncode, len(builds), builds[2]["head"], len(w.judged()),
               w.chain(ident)),
              (0, 3, first[0]["build_head"], 2, chain_record(
                  ident, "unproven", 1, "proven",
                  [*first, a_pass(w, ident, 2, "proven", 2)])))


def test_bounce_timeout(tmp):
    w = Chain(tmp, "unproven")
    w.scenario["call"] = {"1": {"sleep": 60}}
    ident = w.built()
    p = w.bounce(ident, "--bounce-timeout", "2")
    equal("--bounce-timeout kills the resumed session",
          (p.returncode, w.bounce_record(ident, 1).get("invalid_reasons", [""])[:1]),
          (1, ["the session timed out after 2s"]))
    p = w.bounce(ident, "--bounce-timeout", "0")
    check("--bounce-timeout 0: usage", p.returncode == 2
          and "--bounce-timeout: must be from 1 to 10000000" in p.stderr, p.stderr)
    p = subprocess.run([sys.executable, str(BENCH), "judge", "--help"],
                       env=w.judge_env(COLUMNS="200"), capture_output=True,
                       text=True, timeout=60)
    helped = " ".join(p.stdout.split())
    check("help: both flags, and the default of the resumed session",
          "--bounce while not proven, resume the build session and judge again "
          "--bounce-timeout BOUNCE_TIMEOUT seconds before a resumed session is "
          "killed (default 7200)" in helped, helped)


def test_signal(tmp):
    """In a later pass: the resumed build, then its judging."""
    for sig, where in ((signal.SIGINT, "build"), (signal.SIGTERM, "judge"),
                       (signal.SIGHUP, "build")):
        w = Chain(tmp, *["unproven", "unproven", "proven"])
        if where == "build":
            w.scenario["call"] = {"1": {"sleep": 60}}
            mark = Path(f"{w.capture}.1.child")
        else:
            w.judge_scenario["hang"] = [1]
            mark = Path(f"{w.judge_capture}.1.hung")
        ident = w.built()
        proc = subprocess.Popen(w.judge_argv(ident), env=w.judge_env(),
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                text=True)
        end = time.monotonic() + 30
        while not (mark.is_file() and (where == "judge" or mark.read_text())) \
                and time.monotonic() < end:
            time.sleep(0.05)
        proc.send_signal(sig)
        out, err = proc.communicate(timeout=30)
        name = f"{sig.name} in the {where}"
        equal(f"{name}: exit 128+N, one line", (proc.returncode, err),
              (128 + sig, f"bench: interrupted by signal {sig.value}\n"))
        passes = [a_pass(w, ident, 1, "unproven")]
        if where == "judge":
            passes.append(a_pass(w, ident, None, None, 1))
        equal(f"{name}: no tree, the record as far as it got",
              (w.left(ident), w.chain(ident)),
              ([], chain_record(ident, "unproven", len(passes) - 1, None, passes)))
        if where == "build":
            check(f"{name}: the group is killed", dies(int(mark.read_text())))
        w.scenario.pop("call", None)
        w.judge_scenario.pop("hang", None)
        p = w.bounce(ident)
        equal(f"{name}: the same command goes on",
              (p.returncode, w.chain(ident)["final_verdict"],
               w.chain(ident)["bounces"], len(w.builds_made())),
              # The builder that was interrupted was called once more.
              (0, "proven", 2 if where == "build" else 1,
               4 if where == "build" else 2))


def test_refused_after_the_launch(tmp):
    """What would be a refusal before any session is an error after one, and
    leaves no empty judgment or bounce."""
    w = Chain(tmp, "unproven")
    ident = w.built()
    reviewer = Path("/tmp") / f"proof-{ident}"
    w.scenario["resumed"] = {"1": [f"mkdir {reviewer}"]}
    p = w.bounce(ident)
    equal("a reviewer tree before a later judging",
          (p.returncode, p.stderr, w.judgments_made(ident), len(w.judged())),
          (1, f"bench: error after the launch: {reviewer} already exists: another "
              "proof of this key is running or left it behind. Remove it and run "
              "again\n", ["1"], 1))
    reviewer.rmdir()

    w = Chain(tmp, "unproven")
    git(w.repo, "rm", "-qr", "docs")
    git(w.repo, "commit", "-qm", "no docs")
    w.base_is_head()
    ident = w.built()
    w.scenario["resumed"] = {"1": ["ln -s x docs",
                                   "git add -A && git -c user.name=b -c "
                                   "user.email=b@b commit -qm link"]}
    p = w.bounce(ident)
    equal("a later judging that is refused: no judgment dir, no tree",
          (p.returncode, p.stderr.startswith(
              "bench: error after the launch: the branch carries docs"),
           w.judgments_made(ident), w.left(ident)), (1, True, ["1"], []))

    w = Chain(tmp, "unproven")
    ident = w.built()
    real = shutil.which("git")
    (w.bin / "git").write_text(
        '#!/bin/sh\ncase "$*" in *" checkout --quiet -B item "*) echo boom >&2; '
        f'exit 1 ;; esac\nexec "{real}" "$@"\n')
    (w.bin / "git").chmod(0o755)
    p = w.bounce(ident)
    equal("a tree that cannot be prepared: no bounce dir, no tree",
          (p.returncode, p.stderr, w.bounce_dirs(ident), w.left(ident)),
          (1, "bench: error after the launch: cannot prepare the tree: boom\n",
           [], []))


def test_slash_prefix(tmp):
    w = Chain(tmp, "unproven", "proven")
    config = w.configs / "toy.yaml"
    config.write_text(config.read_text().replace('"{task}"', '"/build:go {task}"'))
    ident = w.built()
    w.bounce(ident)
    builds = w.builds_made()
    equal("the element with {task} is replaced whole: no slash command again",
          (builds[0]["argv"][0][:21], builds[1]["argv"][0][:30]),
          ("/build:go Implement t", "An independent reviewer judged"))


def test_only_the_bounce_launched(tmp):
    """The first pass is already there: the bounce is the first session."""
    w = Chain(tmp, "unproven")
    ident = w.built()
    subprocess.run([sys.executable, str(BENCH), "judge", ident, "--run", "r1"],
                   env=w.judge_env(), capture_output=True, timeout=60)
    reviewer = Path("/tmp") / f"proof-{ident}"
    w.scenario["resumed"] = {"1": [f"mkdir {reviewer}"]}
    p = w.bounce(ident)
    reviewer.rmdir()
    check("after a bounce alone, a refusal is an error after the launch",
          p.returncode == 1 and p.stderr.startswith(
              f"bench: error after the launch: {reviewer} already exists"),
          f"{p.returncode} {p.stderr}")


def test_judge_cannot_start_later(tmp):
    w = Chain(tmp, "unproven")
    ident = w.built()
    w.scenario["resumed"] = {"1": [f"chmod 644 '{w.bin / 'claude'}'"]}
    p = w.bounce(ident)
    equal("a later judge that cannot start leaves no judgment dir",
          (p.returncode, p.stderr.startswith(
              "bench: error after the launch: PermissionError: "),
           w.judgments_made(ident), w.left(ident)), (1, True, ["1"], []))


def test_long_reason(tmp):
    w = Chain(tmp, "unproven", "proven")
    ident = w.built()
    subprocess.run([sys.executable, str(BENCH), "judge", ident, "--run", "r1"],
                   env=w.judge_env(), capture_output=True, timeout=60)
    jdir = w.chain_path(ident).parent / "1"
    head = frame("unproven", w.judgment(ident)["head_commit"])
    (jdir / "acceptance.yaml").unlink()
    mark = "\n[cut: the rest does not fit on the command line]"
    text = "--- proof.yaml ---\n"
    room = 100_000 - len(head.encode()) - len(text)
    for name, proof, want in (
            ("at the limit", "v" * room, head + text + "v" * room),
            ("one over", "v" * (room + 1),
             head + text + "v" * (room - len(mark)) + mark),
            ("cut inside a character",
             "v" * (room - len(mark) - 1) + "\u00e9" * 100,
             head + text + "v" * (room - len(mark) - 1) + mark),
            ("accented: fewer characters than the limit, more bytes",
             "\u00e9" * (room // 2 + 100),
             head + text + "\u00e9" * ((room - len(mark)) // 2) + mark),
            ("null bytes are dropped before the cut", "v" * room + "\0" * 50,
             head + text + "v" * room)):
        (jdir / "proof.yaml").write_text(proof, encoding="utf-8")
        equal(f"long reason, {name}", bench.bounce_text(jdir), want)
    (jdir / "proof.yaml").write_bytes(b"\xff" + b"v" * 200_000)
    p = w.bounce(ident)
    got = w.builds_made()[1]["argv"][0]
    equal("long reason: bounced all the same, within the limit",
          (p.returncode, got.startswith(head + text + "\ufffdvvv"),
           got.endswith(mark), len(got.encode())), (0, True, True, 100_000))


def test_hostile_reason(tmp):
    """Nothing in the files of the judge may leave a text that cannot be launched:
    the chain would stop there for ever."""
    w = Chain(tmp, "unproven", "proven")
    ident = w.built()
    subprocess.run([sys.executable, str(BENCH), "judge", ident, "--run", "r1"],
                   env=w.judge_env(), capture_output=True, timeout=60)
    jdir = w.chain_path(ident).parent / "1"
    (jdir / "proof.yaml").write_bytes(b"why: a\0b \xed\xa0\x80\n")  # a surrogate
    (jdir / "acceptance.yaml").write_bytes(b"\0status: complete\0\n")
    p = w.bounce(ident)
    builds = w.builds_made()
    equal("a null byte and a surrogate: bounced all the same " + p.stderr,
          (p.returncode, w.chain(ident)["final_verdict"],
           [b["argv"][0] for b in builds[1:]]),
          (0, "proven", [frame("unproven", w.judgment(ident)["head_commit"])
                         + "--- proof.yaml ---\nwhy: ab \ufffd\ufffd\ufffd\n\n\n"
                         "--- acceptance.yaml ---\nstatus: complete\n"]))


def test_excluded_paths_of_the_run(tmp):
    """`--bounce` hides from the judge what the run says, every time."""
    w = Chain(tmp, "unproven", "proven")
    (w.home / "r1" / "excluded-paths.txt").write_text("docs/guide.md\n")
    w.scenario["shell"] = [write("a.py", "docs/guide.md", "docs/tasks/t.yaml"),
                           commit("patch")]
    w.scenario["resumed"] = {"1": [write("a.py", "docs/guide.md", text="again"),
                                   commit("fix")]}
    ident = w.built()
    p = w.bounce(ident)
    seen = w.judged()
    equal("excluded paths of the run: in both judgments " + p.stderr,
          [(w.judgment(ident, n).get("excluded_paths"), j["diff"])
           for n, j in enumerate(seen, 1)],
          [([".claude", "docs/proof", "docs/guide.md"],
            ["a.py", "docs/tasks/t.yaml"])] * 2)


# `bench` with one function changed, for what another process or a death would do.
HOOKED = """\
import os, sys
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
sys.dont_write_bytecode = True
loader = SourceFileLoader("hooked", sys.argv[1])
bench = module_from_spec(spec_from_loader("hooked", loader))
loader.exec_module(bench)
{hook}
sys.argv = sys.argv[1:]
sys.exit(bench.main())
"""


def hooked(w, ident, hook):
    return subprocess.run(
        [sys.executable, "-c", HOOKED.replace("{hook}", hook),
         *w.judge_argv(ident)[1:]],
        env=w.judge_env(), capture_output=True, text=True, timeout=90)


def test_two_bounces_at_once(tmp):
    """The tree of another bounce appears after this one saw that there was none."""
    w = Chain(tmp, "unproven")
    ident = w.built()
    subprocess.run([sys.executable, str(BENCH), "judge", ident, "--run", "r1"],
                   env=w.judge_env(), capture_output=True, timeout=60)
    tree = Path(w.record_of(ident)["tree"])
    p = hooked(w, ident, f"""
real = bench.new_judgment_dir
def other_first(parent):
    if parent.name == "bounces":
        os.makedirs({str(tree)!r})
        Path({str(tree)!r}, "theirs").write_text("")
    return real(parent)
bench.new_judgment_dir = other_first
""")
    equal("two at once: the second leaves the tree of the first, launches nothing",
          (p.returncode, p.stderr.startswith("bench: refused: FileExistsError: "),
           (tree / "theirs").is_file(), len(w.builds_made()), w.bounce_dirs(ident)),
          (2, True, True, 1, []))
    shutil.rmtree(tree, ignore_errors=True)


def test_parent_of_the_tree_gone(tmp):
    """/tmp was cleared: the directory the trees are made in is made again."""
    w = Chain(tmp, "unproven", "proven")
    ident = w.built()
    absent = w.root.resolve() / "absent"  # not the shared one: others use it
    p = hooked(w, ident, f"""
bench.free_tree = lambda record: Path({str(absent / "x")!r})
""")
    equal("the parent of the tree is gone: made, and bounced " + p.stderr,
          (absent.is_dir(), w.bounce_dirs(ident)), (True, ["1"]))


def test_death_in_a_write(tmp):
    """The process dies with half of the new chain record written."""
    w = Chain(tmp, "proven")
    ident = w.built()
    p = hooked(w, ident, """
real, writes = Path.write_text, []
def cut(path, text, *a, **kw):
    if path.name.startswith("bounces.json"):
        writes.append(path)
        if len(writes) == 2:
            real(path, text[:len(text) // 2])
            os._exit(9)
    return real(path, text, *a, **kw)
Path.write_text = cut
""")
    equal("a death in a write: the record of before, whole",
          (p.returncode, w.chain(ident)),
          (9, chain_record(ident, None, 0, None, [a_pass(w, ident, None, None)])))
    p = w.bounce(ident)
    equal("a death in a write: the same command goes on " + p.stderr,
          (p.returncode, w.chain(ident)["final_verdict"], len(w.judged())),
          (0, "proven", 1))


def test_cepa_in_the_program(tmp):
    """`{cepa}` in the program of a configuration, filled on resume too."""
    w = Chain(tmp, "unproven", "proven")
    program = "{cepa}/" + os.path.relpath(sys.executable,
                                          BENCH.resolve().parents[2])
    w.config("toy", CONFIG.format(python=f"'{program}'", fake=w.fake))
    ident = w.built()
    p = w.bounce(ident)
    equal("{cepa} in the program: resumed " + p.stderr,
          (p.returncode, len(w.builds_made())), (0, 2))


def test_relative_program_of_the_builder(tmp):
    """Found from where `bench` was called, not from inside the tree."""
    w = Chain(tmp, "unproven", "proven")
    (w.root / "run.sh").write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    (w.root / "run.sh").chmod(0o755)
    w.config("toy", CONFIG.format(python="./run.sh", fake=w.fake))
    built = subprocess.run(w.argv(), env=w.env(), cwd=w.root, capture_output=True,
                           text=True, timeout=60, stdin=subprocess.DEVNULL)
    ident = w.records()[0].stem
    p = subprocess.run(w.judge_argv(ident), env=w.judge_env(), cwd=w.root,
                       capture_output=True, text=True, timeout=90)
    equal("a builder by a relative path: resumed " + built.stderr + p.stderr,
          (p.returncode, len(w.builds_made())), (0, 2))


def proof(w, verdict, head, at, branch="proofs", text=None, committed=None):
    """One more version of the proof file of the item, in the client."""
    if git(w.repo, "branch", "--list", branch):
        git(w.repo, "switch", "-q", branch)
    else:
        git(w.repo, "switch", "-qc", branch, w.base)
    path = w.repo / "docs" / "proof" / "IT-1.yaml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text if text is not None else
                    f"at: {at}\nverdict: {verdict}\nhead_commit: {head[:12]}  # x\n")
    git(w.repo, "add", "-A")
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit",
                    "-qm", f"proof {at}"], cwd=w.repo, check=True,
                   env={**os.environ, "GIT_AUTHOR_DATE": f"{at} +0000",
                        **({"GIT_COMMITTER_DATE": f"{committed} +0000"}
                           if committed else {})})
    git(w.repo, "switch", "-q", "main")


def old_arm(tmp, verdict="unproven"):
    w = Chain(tmp, verdict)
    ident = historical(w)
    return w, ident, [git(w.repo, "rev-parse", r) for r in
                      (w.base, "first-pass", "main~1")]


def told(w, ident, name, first, bounces, final, verdict="unproven"):
    p = w.bounce(ident)
    equal(name, (p.returncode, w.chain(ident), len(w.builds_made())),
          (0, chain_record(ident, verdict, bounces, final,
                           [a_pass(w, ident, 1, verdict)], first), 0))


def test_history_bounces(tmp):
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "unproven", x, 1_700_000_100)
    proof(w, "unproven", y, 1_700_000_200)
    proof(w, "needs-human", z, 1_700_000_300)
    proof(w, "unproven", x, 1_700_000_400)
    proof(w, "unproven", y, 1_700_000_500)
    told(w, ident, "history: more than three bounces are written as they were",
         "unproven", 4, "unproven")
    w, ident, (x, y, z) = old_arm(tmp, "proven")
    proof(w, "unproven", x, 1_700_000_100)
    proof(w, "proven", y, 1_700_000_200)
    proof(w, "proven", z, 1_700_000_300)
    proof(w, "nonsense", z, 1_700_000_400)
    told(w, ident, "history: it ends at the first proven, whatever the bench said",
         "unproven", 1, "proven", "proven")


def test_history_same_commit(tmp):
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "unproven", x, 1_700_000_100)
    proof(w, "needs-human", x, 1_700_000_200)
    told(w, ident, "history: the same commit, another verdict: no bounce",
         "unproven", 0, "needs-human")
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "proven", x, 1_700_000_100)
    told(w, ident, "history: proven at once", "proven", 0, "proven")


def test_history_order(tmp):
    """By author date, not by where or when a version was committed; a rebase
    copy counts once."""
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "proven", y, 1_700_000_200)
    proof(w, "unproven", x, 1_700_000_100, branch="older")
    git(w.repo, "switch", "-qc", "rebased", w.base)
    git(w.repo, "cherry-pick", "older")
    git(w.repo, "switch", "-q", "main")
    told(w, ident, "history: the order of the author dates", "unproven", 1,
         "proven")


def test_history_same_author_date(tmp):
    """An amend keeps the author date: of two versions with the same one, the
    first committed comes first."""
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "unproven", x, 1_700_000_100, branch="original",
          committed=1_700_000_100)
    proof(w, "proven", y, 1_700_000_100, branch="amended",
          committed=1_700_000_200)
    told(w, ident, "history: the same author date, the order of the commits",
         "unproven", 1, "proven")


def test_history_merged_branch(tmp):
    """A version that came by a branch merged taking the other side, then deleted:
    the file of the tip does not lead to it."""
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "unproven", x, 1_700_000_100, branch="side")
    proof(w, "proven", y, 1_700_000_200)
    git(w.repo, "switch", "-q", "proofs")
    git(w.repo, "merge", "-q", "-s", "ours", "--no-edit", "side")
    git(w.repo, "switch", "-q", "main")
    git(w.repo, "branch", "-qD", "side")
    told(w, ident, "history: the version of a merged and deleted branch counts",
         "unproven", 1, "proven")


def test_history_bench_branch(tmp):
    w, ident, (x, y, z) = old_arm(tmp)
    proof(w, "proven", x, 1_700_000_100, branch="bench/ffffffff")
    proof(w, "unproven", x, 1_700_000_200)
    proof(w, "unproven", y, 1_700_000_300)
    told(w, ident, "history: a proof on a bench branch is not the item's",
         "unproven", 1, "unproven")


def test_history_unreadable(tmp):
    lacks = "lacks a `verdict` or a `head_commit` that git has"
    for name, text, why in (
            ("no verdict", "head_commit: {x}\n", lacks),
            ("a bad verdict", "verdict: yes\nhead_commit: {x}\n", lacks),
            ("no head", "verdict: proven\n", lacks),
            ("a head git has not", "verdict: proven\nhead_commit: " + "0" * 40,
             lacks),
            ("not a mapping", "- proven\n", lacks),
            ("not YAML", "verdict: [\n", "is unreadable (ParserError)")):
        w, ident, (x, y, z) = old_arm(tmp)
        proof(w, "unproven", x, 1_700_000_100)
        proof(w, "", "", 1_700_000_200, text=text.replace("{x}", x))
        commit = git(w.repo, "rev-parse", "proofs")[:12]
        p = w.bounce(ident)
        equal(f"history, {name}: invalid with the reason, no guess",
              (p.returncode, w.chain(ident), p.stdout),
              (1, chain_record(ident, "unproven", 0, None,
                               [a_pass(w, ident, 1, "unproven")]),
               judged_line(w, ident, 1, "unproven")
               + "INVALID history item=IT-1\n  - the version of "
               f"docs/proof/IT-1.yaml in {commit} {why}\n"
               + chain_line(w, ident, "unproven", 0, None)))
    w, ident, (x, y, z) = old_arm(tmp)
    p = w.bounce(ident)
    check("history, no version", p.returncode == 1
          and "\n  - no version of docs/proof/IT-1.yaml in git\n" in p.stdout,
          p.stdout + p.stderr)
    # Continued once history can tell.
    proof(w, "proven", x, 1_700_000_100)
    p = w.bounce(ident)
    equal("history, continued: not judged again",
          (p.returncode, len(w.judged()), w.chain(ident)["final_verdict"]),
          (0, 1, "proven"))

    w, ident, _ = old_arm(tmp)
    path = w.builds / f"{ident}.json"
    original = path.read_bytes()
    for value in (..., 5, "../x"):
        w.edit_record(ident, item=value)
        p = w.bounce(ident)
        equal(f"history, item {value!r}: refused",
              (p.returncode, p.stderr, w.judged()),
              (2, "bench: refused: the build record has no usable `item`\n", []))
        path.write_bytes(original)


def test_declared_red_test(tmp):
    """The red test CS-6 declares."""
    w = Chain(tmp, "unproven", "unproven", "proven")
    ident = w.built()
    p = w.bounce(ident)
    said = w.chain(ident)
    equal("declared: exit 0 " + p.stderr, p.returncode, 0)
    equal("declared: first pass, bounces, final",
          (said.get("first_pass_verdict"), said.get("bounces"),
           said.get("final_verdict")), ("unproven", 2, "proven"))
    builds = w.builds_made()
    equal("declared: built once and resumed twice", len(builds), 3)
    for n, build in enumerate(builds[1:]):
        check(f"declared: bounce {n + 1} got the text the judge wrote",
              f"why: call {n} says {{dir}} is wrong\n" in build["argv"][0],
              build["argv"][0])


def test_always_unproven(tmp):
    w = Chain(tmp, "unproven")
    ident = w.built()
    p = w.bounce(ident)
    said = w.chain(ident)
    equal("always unproven: stops at the third bounce",
          (p.returncode, said.get("bounces"), said.get("final_verdict"),
           len(w.builds_made()), len(w.judged())), (0, 3, "unproven", 4, 4))
    shutil.rmtree(w.configs)  # ended, whatever the verdict: it asks for nothing
    p = w.bounce(ident)
    equal("finished unproven: the result, exit 0, nothing launched",
          (p.returncode, p.stdout, p.stderr, len(w.builds_made()),
           len(w.judged()), w.chain(ident)),
          (0, chain_line(w, ident, "unproven", 3, "unproven"), "", 4, 4, said))


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    tmp = tempfile.mkdtemp(prefix="bench-bounce-")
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
