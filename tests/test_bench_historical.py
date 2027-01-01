#!/usr/bin/env python3
"""`tests/eval/bench rebuild --config historical` (CS-4 of
docs/spec/bancada-de-medicao.md), offline, over toy repos with fake records, logs
and transcripts of `cepa run`.

    python3 tests/test_bench_historical.py
"""

import hashlib
import importlib.util
import json
import os
import re
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from importlib.machinery import SourceFileLoader

from test_bench_list import BENCH, FAILURES, START, World, check

sys.dont_write_bytecode = True
_loader = SourceFileLoader("bench_under_test", str(BENCH))
bench = importlib.util.module_from_spec(
    importlib.util.spec_from_loader("bench_under_test", _loader))
_loader.exec_module(bench)

SESSION = "sess-original"
RECORD = "2026-12-01-0800"
# Weighted: m-one 200 + 5*30 + 0.1*5000 + 1.25*100 + 2*200 = 1375,
# m-two 7 + 5*3 = 22.
USAGE = {
    "m-one": {"inputTokens": 200, "outputTokens": 30, "cacheReadInputTokens": 5000,
              "cacheCreationInputTokens": 300,
              "cacheCreationEphemeral5mInputTokens": 100,
              "cacheCreationEphemeral1hInputTokens": 200, "costUSD": 0.75,
              "contextWindow": 200000},
    "m-two": {"inputTokens": 7, "outputTokens": 3},
}
TOKENS = {"m-one": {k: v for k, v in USAGE["m-one"].items() if k != "contextWindow"},
          "m-two": USAGE["m-two"]}
# Deeper than any Python reads.
DEEP = "[" * 1_000_000 + "]" * 1_000_000


def equal(name, got, want):
    check(name, got == want, f"got  {got!r}\n       want {want!r}")


def cost_state(**changes):
    """The line of the transcript; a key given as `...` is left out."""
    line = {"type": "cost-state", "sessionId": SESSION, "totalCostUSD": 3.5,
            "totalDuration": 754_361, "startTime": 1_796_126_400_123,
            "modelUsage": USAGE, **changes}
    return {k: v for k, v in line.items() if v is not ...}


def init(session=SESSION, version="2.1.300", model="m-one", plugins=("common",)):
    return {"type": "system", "subtype": "init", "session_id": session,
            "claude_code_version": version, "model": model,
            "plugins": [{"name": "cowork", "path": "/b", "source": "cowork@builtin",
                         "version": "1"},
                        *({"name": n, "path": f"/p/{n}", "source": f"{n}@cepa",
                           "version": f"{n}-4.2"} for n in plugins)]}


def lines(*items):
    """Bytes stay as they are, a str is a line of text, the rest is JSON."""
    return b"".join(
        (i if isinstance(i, bytes) else
         (i if isinstance(i, str) else json.dumps(i, ensure_ascii=False)).encode())
        + b"\n" for i in items)


class History:
    """An item proven twice: `unproven` at X (two commits on the base), then
    `proven` at Y. With `side`, a branch born before the base is merged into the
    first pass and X is the merge. The base is itself a merge, and has the commit
    that branch was born at only as a second parent. The dates are shaped for the
    order of `commits`: the branch takes the first commit of the pass in a commit
    dated before it (a skewed clock), and its own commit was authored long before
    it was committed."""

    def __init__(self, tmp, name, side=False):
        w = self.w = World(tmp, name)
        # Its own: every history has the same session id.
        w.config = w.root / "config"
        (w.config / "projects" / "p").mkdir(parents=True)
        w.queued("IT")
        w.accept("IT", {"text": "it works"})

        def merge(branch, at):
            w.git("merge", "-q", "--no-ff", "-m", f"merge {branch}", branch, at=at)
            return w.git("rev-parse", "HEAD")

        if side:
            w.git("checkout", "-q", "-b", "old")
            fork = w.commit("old", {"src/old.txt": "old\n"})
            w.git("checkout", "-q", "main")
            w.commit("before the item", {"src/before.txt": "before\n"})
            merge("old", w.now())
        self.base = w.git("rev-parse", "HEAD")
        w.start("IT", SESSION)
        self.first = w.work("IT", "one\n")
        if side:
            skewed = (START + timedelta(hours=w.hours, minutes=-30)).isoformat()
            w.git("checkout", "-q", "-b", "side", fork)
            (w.repo / "src" / "side.txt").write_text("side\n")
            w.git("add", "-A")
            w.git("commit", "-q", "-m", "side one", at=START.isoformat(),
                  committed=w.now())
            one = w.git("rev-parse", "HEAD")
            w.git("checkout", "-q", "main")
        self.x = w.commit("more work", {"src/more.txt": "more\n"})
        self.commits = [self.first, self.x]
        if side:
            w.git("checkout", "-q", "side")
            two = merge(self.first, skewed)
            w.git("checkout", "-q", "main")
            top = merge("side", w.now())
            # By commit date, not parents first: `two` comes before its parent.
            self.commits = [one, two, self.first, self.x, top]
            self.x = top
        w.proof("IT", self.x, "unproven")
        self.y = w.work("IT", "two, after the bounce\n")
        w.proof("IT", self.y, "proven")
        w.end("IT")
        self.configs = w.root / "configs"
        self.configs.mkdir()
        # The name is reserved: this is never read.
        (self.configs / "historical.yaml").write_text("not: [a configuration")
        self.transcript = w.config / "projects" / "p" / f"{SESSION}.jsonl"
        self.log = w.records / f"{RECORD}.log"
        self.transcript.write_bytes(lines(cost_state()))
        self.log.write_bytes(lines(init()))
        p = w.list()
        assert p.returncode == 0, p.stdout + p.stderr
        self.refs = w.git("for-each-ref")

    # Set where every case is to be the first build of the item: a second
    # invalid one would discard it.
    forgets = False

    def run(self, item="IT"):
        if self.forgets:
            (self.w.home / "r1" / "key.jsonl").unlink(missing_ok=True)
        return self.w.bench(
            "rebuild", item, "--run", "r1", "--config", "historical", "--no-redo",
            HOME=str(self.w.root), CEPA_BENCH_CONFIGS=str(self.configs))

    @property
    def builds(self):
        return self.w.home / "r1" / "builds"

    def record(self, p):
        found = re.search(r" id=([0-9a-f]{8}) ", p.stdout)
        path = self.builds / f"{found.group(1)}.json" if found else None
        return json.loads(path.read_text()) if path and path.is_file() else {}

    def record_of(self, ident):
        return json.loads((self.builds / f"{ident}.json").read_text())

    def whole(self, ident, **changes):
        """The record of a valid build, with `changes`."""
        return {
            "id": ident, "repo": str(self.w.repo.resolve()),
            "base_commit": self.base, "branch": f"bench/{ident}",
            "item_text": "A title\n\nbecause\n\nAcceptance criteria:\n- it works",
            "item": "IT", "redo_of": None, "valid": True,
            "invalid_reasons": [], "head_commit": self.x,
            "commits": self.commits, "leftover_commit": None,
            "session_id": SESSION,
            "plugins": [{"name": "common", "version": "common-4.2",
                         "path": "/p/common"}],
            "hooks_loaded": None, "hooks_registered": None, "hook_runs": None,
            "instructions": None, "claude_code_version": "2.1.300",
            "model": "m-one", "models": ["m-one", "m-two"], "tokens": TOKENS,
            "weighted_tokens": 1397.0, "cost_usd": 3.5,
            "started_at": "2026-12-01T12:00:00.123000+00:00", "duration_s": 754.4,
            "tree": None, **changes}

    def built(self, name, reasons=(), **changes):
        """Rebuilds and compares the exit, every line printed, the whole record
        and the branch."""
        p = self.run()
        j = self.record(p)
        ident = j.get("id", "")
        reasons = [r.format(log=self.log.resolve(), transcript=self.transcript)
                   for r in reasons]
        equal(f"{name}: the record", j, self.whole(
            ident, valid=not reasons, invalid_reasons=reasons, **changes))
        deferred = ("not redone now (--no-redo): the next `bench rebuild` of item "
                    "IT with this configuration is the redo, and the last try\n")
        equal(f"{name}: exit, stdout, stderr", (p.returncode, p.stdout, p.stderr), (
            1 if reasons else 0,
            "\n  - ".join([f"{'INVALID' if reasons else 'valid'} id={ident} item=IT "
                           f"commits={len(self.commits)} "
                           f"dir={self.builds.resolve() / ident}",
                           *reasons]) + "\n" + (deferred if reasons else ""), ""))
        check(f"{name}: the branch is at X", bool(ident) and self.w.git(
            "for-each-ref", "--format=%(objectname)", f"refs/heads/bench/{ident}")
            == self.x)
        return ident


def test_declared_red_test(tmp):
    """The red test CS-4 declares."""
    h = History(tmp, "declared")
    w = h.w
    hook = w.repo / ".git" / "hooks" / "reference-transaction"
    hook.parent.mkdir(exist_ok=True)
    hook.write_text(f"#!/bin/sh\ntouch {w.root}/hook-ran\n")
    hook.chmod(0o755)
    h.transcript.write_bytes(lines(
        b"\xff not text", "[1]", DEEP, "cut {",
        cost_state(totalCostUSD=99, modelUsage={"early": {"inputTokens": 5}}),
        # A line separator of Unicode is not the end of a line of JSON.
        cost_state(note="a\u2028b"),
        {"type": "assistant", "modelUsage": {"other": {"inputTokens": 9}}}))
    last = lines(init()).replace(b"/p/common", b"/p/comm\xffn")
    h.log.write_bytes(lines(
        "== run of the queue", b"\xfe", DEEP, "7",
        init("sess-before", "0.1", "m-before", ("before",)),
        init(version="2.0.0", model="m-old", plugins=("old",)),
        last.rstrip(b"\n"),
        {"type": "result", "session_id": SESSION, "total_cost_usd": 77,
         "modelUsage": {"in-log": {"inputTokens": 3}}},
        init("sess-after", "9.9", "m-after", ("after",))))
    before = (w.git("status", "--porcelain"), w.git("symbolic-ref", "HEAD"),
              w.git("rev-parse", "HEAD"), (w.repo / ".git" / "index").read_bytes())
    ident = h.built("declared", plugins=[
        {"name": "common", "version": "common-4.2", "path": "/p/comm\ufffdn"}])
    branch = f"bench/{ident}"
    equal("declared: the diff up to X and not to Y",
          (w.git("diff", "--name-only", h.base, branch).split(),
           w.git("show", f"{branch}:src/IT.txt")),
          (["src/IT.txt", "src/more.txt"], "one"))
    equal("declared: the only ref that changed", w.git("for-each-ref").split("\n"),
          sorted([*h.refs.split("\n"), f"{h.x} commit\trefs/heads/{branch}"],
                 key=lambda r: r.split("\t")[1]))
    equal("declared: tree, index and HEAD untouched", before, (
        w.git("status", "--porcelain"), w.git("symbolic-ref", "HEAD"),
        w.git("rev-parse", "HEAD"), (w.repo / ".git" / "index").read_bytes()))
    check("declared: no FETCH_HEAD, no hook of the client ran",
          not (w.repo / ".git" / "FETCH_HEAD").exists()
          and not (w.root / "hook-ran").exists())
    equal("declared: what is written", sorted(f.name for f in h.builds.rglob("*")),
          [ident, f"{ident}.json"])
    equal("declared: the key file", (w.home / "r1" / "key.jsonl").read_text(),
          json.dumps({"id": ident, "config": "historical"}) + "\n")
    equal("declared: indented JSON", (h.builds / f"{ident}.json").read_text(),
          json.dumps(h.record_of(ident), indent=2) + "\n")
    loaded = bench.load_build(w.home, "r1", ident)
    equal("declared: judge's load accepts it", loaded[1:],
          (w.repo.resolve(), h.base, h.x))

    # Never over a branch that is there.
    equal("publish: a new branch", bench.publish(w.repo, "new", h.x), [])
    said = bench.publish(w.repo, "new", h.y)
    check("publish: the branch is there, one reason",
          len(said) == 1 and said[0].startswith(
              "the branch bench/new was not published: fatal: ")
          and "reference already exists" in said[0], str(said))
    equal("publish: it stays where it was", w.git("rev-parse", "bench/new"), h.x)


def test_merge_in_the_first_pass(tmp):
    """Every commit since the base, those of a branch older than the base too, in
    the order of the commit dates."""
    History(tmp, "merged", side=True).built("merged")


def test_which_log(tmp):
    """The log is the one beside the last record that starts the session."""
    h = History(tmp, "logs")
    w = h.w
    w.hours += 100
    w.start("IT", SESSION, record="2026-12-09-0000")  # resumed
    h.transcript.write_bytes(lines(cost_state()))  # `start` touched it
    w.start("IT", "sess-rework", record="2026-12-31-0000")
    w.start("OTHER", SESSION, record="2027-01-01-0000")
    (w.records / "2026-12-31-0000.log").write_bytes(lines(init(version="rework")))
    (w.records / "2027-01-01-0000.log").write_bytes(lines(init(version="other")))
    (w.records / "2026-12-09-0000.log").write_bytes(lines(init(version="resumed")))
    h.built("resumed", claude_code_version="resumed")


def test_missing_data(tmp):
    """Each thing history cannot tell, alone: a record all the same."""
    h = History(tmp, "missing")
    h.forgets = True
    no_tokens = dict(tokens=None, weighted_tokens=None, models=None)
    no_cost = dict(no_tokens, cost_usd=None, started_at=None, duration_s=None)

    h.transcript.unlink()
    h.built("no transcript",
            [f"the transcript of session {SESSION} is not on disk"], **no_cost)
    h.transcript.mkdir()
    h.built("transcript not a file",
            ["cannot read {transcript} (no regular file there)"], **no_cost)
    h.transcript.rmdir()

    def transcript(*items):
        h.transcript.write_bytes(lines(*items))

    for name, items in (("no cost-state", [{"type": "assistant"}]),
                        ("empty transcript", [])):
        transcript(*items)
        h.built(name,
                [f"the transcript of session {SESSION} has no cost-state line"],
                **no_cost)
    no_usage = "no token usage in the cost-state line"
    for name, usage in (("modelUsage not an object", [1]), ("no modelUsage", ...),
                        ("no model", {})):
        transcript(cost_state(modelUsage=usage))
        h.built(name, [no_usage], **no_tokens)
    transcript(cost_state(modelUsage={"m-zero": {"inputTokens": 0}}))
    h.built("zero tokens", [no_usage], tokens={"m-zero": {"inputTokens": 0}},
            weighted_tokens=None, models=["m-zero"])

    for key, field in (("startTime", "started_at"),
                       ("totalDuration", "duration_s")):
        for name, value in (("missing", ...), ("a text", "5"), ("a bool", True),
                            ("negative", -1), ("too big", 1e14),
                            ("not a number", float("nan"))):
            transcript(cost_state(**{key: value}))
            h.built(f"{key} {name}", [f"no usable `{key}` in the cost-state line"],
                    **{field: None})
    transcript(cost_state(startTime=0, totalDuration=0))
    h.built("zero start and duration", started_at="1970-01-01T00:00:00+00:00",
            duration_s=0.0)
    transcript(cost_state(totalCostUSD=...))
    h.built("no cost in dollars", cost_usd=None)
    transcript(cost_state(totalCostUSD="3.5"))
    h.built("cost a text", cost_usd=None)

    transcript(cost_state())
    no_init = "no system/init event in the stream"
    no_session = dict(plugins=None, claude_code_version=None, model=None)
    h.log.write_bytes(lines(init("sess-other")))
    h.built("no init of the session", [no_init], **no_session)
    broken = init()
    broken["plugins"] = "common"
    h.log.write_bytes(lines(broken))
    h.built("plugins not a list",
            ["`plugins` of system/init is not a list of objects"], plugins=None)

    def told(name, reasons, drop=(), **changes):
        event = {k: v for k, v in init().items() if k not in drop}
        h.log.write_bytes(lines({**event, **changes}))
        nulls = {k: None for k in (*drop, *changes)}
        h.built(name, reasons, **nulls)

    no = {k: f"no `{k}` in the system/init event"
          for k in ("claude_code_version", "model")}
    for key, reason in no.items():
        told(f"{key} absent", [reason], drop=(key,))
        told(f"{key} not a string", [reason], **{key: 5})
        told(f"{key} empty", [reason], **{key: ""})
    told("no version and no model", [*no.values()], drop=tuple(no))
    no_plugin = "no plugin besides builtins in the system/init event"
    told("plugins empty", [no_plugin], plugins=[])
    told("plugins only builtins", [no_plugin], plugins=init(plugins=())["plugins"])
    told("plugins absent", ["`plugins` of system/init is not a list of objects"],
         drop=("plugins",))
    told("nothing told", [*no.values(), no_plugin], drop=tuple(no), plugins=[])
    h.log.unlink()
    h.built("no log", ["cannot read {log} (no regular file there)", no_init],
            **no_session)
    h.log.write_bytes(lines(init()))
    (h.w.records / f"{RECORD}.jsonl").unlink()
    h.built("no run record",
            [f"no run record of the item has the start of session {SESSION}",
             no_init], **no_session)


def test_not_published(tmp):
    h = History(tmp, "blocked")
    h.w.git("branch", "bench")  # no `bench/<id>` can be created next to it
    p = h.run()
    j = h.record(p)
    reasons = j.get("invalid_reasons") or [""]
    check("not published: exit 1, the record says why",
          p.returncode == 1 and j.get("valid") is False and len(reasons) == 1
          and reasons[0].startswith(
              f"the branch bench/{j.get('id')} was not published: ")
          and "\n" not in reasons[0], p.stdout + p.stderr)


def test_refused(tmp):
    h = History(tmp, "refused")
    w = h.w
    data = w.written()
    repo = w.repo.resolve()
    orphan = w.git("commit-tree", "-m", "orphan", f"{h.base}^{{tree}}")
    tree = w.git("rev-parse", f"{h.x}^{{tree}}")

    def refused(name, why, item="IT", **changes):
        changed = json.dumps({**data, "items": [{**data["items"][0], **changes}]})
        w.path.write_text(changed)
        w.path.with_name("list.sha256").write_text(
            hashlib.sha256(changed.encode()).hexdigest())
        p = h.run(item)
        equal(f"refused, {name}", (p.returncode, p.stdout, p.stderr),
              (2, "", f"bench: refused: {why}\n"))
        check(f"refused, {name}: nothing written",
              not h.builds.exists() and w.git("for-each-ref") == h.refs)

    refused("item not in the list", "the item 'NO' is not in the list of run 'r1'",
            item="NO")
    refused("bad base", f"bad base_commit 'nothing' in {repo}", base_commit="nothing")
    refused("first pass not in git", f"bad first_pass_commit '{'0' * 40}' in {repo}",
            first_pass_commit="0" * 40)
    refused("first pass not a commit", f"bad first_pass_commit '{tree}' in {repo}",
            first_pass_commit=tree)
    refused("first pass not on the base",
            f"first_pass_commit {orphan[:12]} does not descend from base_commit "
            f"{h.base[:12]}", first_pass_commit=orphan)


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
