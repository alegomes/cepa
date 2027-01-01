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
import threading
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


def message(ident="msg-1", at="2026-12-01T12:00:00.000Z", usage=None,
            content=()):
    """An assistant line of a transcript; the two default messages add up to
    `USAGE`."""
    return {"type": "assistant", "timestamp": at,
            "message": {"id": ident, "usage": usage or {}, "content": list(content)}}


def usage(entered=0, out=0, read=0, short=0, long=0):
    return {"input_tokens": entered, "output_tokens": out,
            "cache_read_input_tokens": read,
            "cache_creation_input_tokens": short + long,
            "cache_creation": {"ephemeral_5m_input_tokens": short,
                               "ephemeral_1h_input_tokens": long}}


# 1375 and 22 weighted, as `USAGE`.
MESSAGES = (message("msg-1", usage=usage(200, 30, 5000, 100, 200)),
            message("msg-2", usage=usage(7, 3)))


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
        self.transcript.write_bytes(lines(*MESSAGES, cost_state()))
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
            "first_pass_weighted_tokens": 1397.0,
            "judgeless_weighted_tokens": 1397.0, "tests_rewritten": 0,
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
        b"\xff not text", "[1]", DEEP, "cut {", *MESSAGES,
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
    h.transcript.write_bytes(lines(*MESSAGES, cost_state()))  # `start` touched it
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
    no_split = dict(first_pass_weighted_tokens=None,
                    judgeless_weighted_tokens=None, tests_rewritten=None)
    no_tokens = dict(no_split, tokens=None, weighted_tokens=None, models=None)
    no_cost = dict(no_tokens, cost_usd=None, started_at=None, duration_s=None)

    h.transcript.unlink()
    h.built("no transcript",
            [f"the transcript of session {SESSION} is not on disk"], **no_cost)
    h.transcript.mkdir()
    h.built("transcript not a file",
            ["cannot read {transcript} (no regular file there)"], **no_cost)
    h.transcript.rmdir()

    def transcript(*items):
        h.transcript.write_bytes(lines(*MESSAGES, *items))

    for name, items in (("no cost-state", [{"type": "assistant"}]),
                        ("empty transcript", [])):
        h.transcript.write_bytes(lines(*items))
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
            weighted_tokens=None, models=["m-zero"], **no_split)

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


def at(second):
    return f"2026-12-01T12:00:{second:02d}.000Z"


def called(ident, name, **given):
    return {"type": "tool_use", "id": ident, "name": name, "input": given}


def failed(ident):
    return {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": ident, "is_error": True}]}}


def says(ident, second, tokens=0, *content):
    """A message of `tokens` weighted tokens."""
    return message(ident, at(second), usage(tokens), content)


class Session:
    """The transcript of the original session and its subagents."""

    def __init__(self, h):
        self.h = h
        self.folder = h.transcript.with_suffix("") / "subagents"

    def agent(self, ident, kind, *events, parent=None, folder="."):
        path = self.folder / folder / f"agent-{ident}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(lines(*events))
        path.with_suffix(".meta.json").write_text(json.dumps(
            {"agentType": kind, **({"parentAgentId": parent} if parent else {})}))
        return path

    def main(self, total, *events):
        """The main transcript, its cost-state saying `total` weighted tokens."""
        self.h.transcript.write_bytes(lines(
            *events, cost_state(modelUsage={"m": {"inputTokens": total}})))

    def built(self, name, first, judgeless, total, rewritten=0, **changes):
        self.h.built(name, tokens={"m": {"inputTokens": total}},
                     weighted_tokens=float(total), models=["m"],
                     first_pass_weighted_tokens=first,
                     judgeless_weighted_tokens=judgeless,
                     tests_rewritten=rewritten, **changes)


def test_judge_and_bounces(tmp):
    """Every kind of spending has its own figure, so the sums say which stayed."""
    h = History(tmp, "split")
    h.forgets = True
    s = Session(h)
    s.main(11111111, says("m1", 1, 1), says("m2", 22, 10),
           # The id repeats over several lines: the last one wins.
           says("m3", 30, 999), says("m3", 31, 100))
    s.agent("p1", "build-hex:proof-reviewer", says("a", 10, 1000),
            says("b", 20, 1000))
    s.agent("fix", "build-hex:qa-engineer", says("c", 25, 10000),
            # A copy of a message of its parent is counted once, as the parent's.
            says("m1", 25, 5))
    s.agent("p2", "proof-reviewer", says("d", 40, 100000))
    s.agent("child", "build-hex:qa-engineer", says("e", 11, 1000000), parent="p2",
            folder="workflows/wf")
    s.agent("grand", "general-purpose", says("f", 41, 1000000), parent="child")
    s.agent("val", "build-hex:validation-lead", says("g", 50, 10000000))
    s.agent("audit", "common:completion-auditor", says("h", 51, 20))
    total = 1 + 10 + 100 + 2000 + 10000 + 100000 + 2000000 + 10000000 + 20
    s.main(total, says("m1", 1, 1), says("m2", 22, 10), says("m3", 30, 999),
           says("m3", 31, 100))
    # Out of the first pass: the judge and its children, and what came between the
    # proofs (m2, m3 and `fix`).
    s.built("two proofs", 10000001.0, 10010111.0, total)


def reviewer(ident, second, tokens=0, stop="end_turn", content=()):
    """A message of a proof-reviewer; by default the last one of a round."""
    event = says(ident, second, tokens, *content)
    event["message"]["stop_reason"] = stop
    return event


def prompt(second, origin="coordinator", text="Re-prove"):
    """A `user` event of a subagent that is not a tool result."""
    return {"type": "user", "timestamp": at(second), "message": {"content": text},
            **({"origin": {"kind": origin}} if origin else {})}


def split_of(tmp, name, reviewers, first, judge_tokens):
    """The main session builds 100 at second 5 and spends 900 at second 30, with
    the proof-reviewers of `reviewers`, each the events of one file."""
    h = History(tmp, name)
    s = Session(h)
    for n, events in enumerate(reviewers):
        s.agent(f"p{n}", "build-hex:proof-reviewer", *events)
    total = 1000 + judge_tokens
    s.main(total, says("m1", 5, 100), says("m2", 30, 900))
    s.built(name, first, 1000.0, total)


def test_rounds_of_one_file(tmp):
    """The coordinator resumes the same reviewer: one file, two proofs."""
    for name, last in (
            ("after end_turn", reviewer("a", 20, 7)),
            ("after stop_sequence", reviewer("a", 20, 7, "stop_sequence")),
            ("after a handback", reviewer("a", 20, 7, "tool_use", [
                called("h", "SubagentHandback")]))):
        split_of(tmp, name, [[prompt(10, None), last, prompt(40),
                              reviewer("b", 50, 11)]], 100.0, 18)


def test_no_new_round(tmp):
    tool = reviewer("a", 20, 7, "tool_use", [called("t", "Bash", command="ls")])
    for name, events in (
            ("a message in mid-round", [tool, prompt(40)]),
            ("the cut-off answer", [reviewer("a", 20, 7), prompt(
                40, None, "Your response above was cut off mid-stream")]),
            ("a task notification", [reviewer("a", 20, 7),
                                     prompt(40, "task-notification")]),
            # Woken after it ended, it is at work again when the message comes.
            ("a message after it went back to work", [
                reviewer("z", 15, 0), tool, prompt(40)])):
        split_of(tmp, name, [[prompt(10, None), *events, reviewer("b", 50, 11)]],
                 1000.0, 18)


def test_rounds_of_several_files(tmp):
    """The first reviewer is resumed after the second one ran: the bounces end
    at the start of that last round, and began at the end of the first one."""
    h = History(tmp, "rounds")
    s = Session(h)
    # The event injected at second 40 is not where the first round ended.
    s.agent("p1", "proof-reviewer", prompt(10, None), reviewer("a", 20, 7),
            prompt(40, None, "<system-reminder>"), prompt(60), reviewer("c", 70, 13))
    s.agent("p2", "proof-reviewer", prompt(35, None), reviewer("b", 36, 11))
    total = 1 + 10 + 100 + 1000 + 31
    s.main(total, says("m1", 5, 1), says("m2", 30, 10), says("m3", 50, 100),
           says("m4", 65, 1000))
    s.built("several files, the first resumed", 1001.0, 1111.0, total)


def test_round_without_an_answer(tmp):
    """A first reviewer that answered nothing ended where it started."""
    split_of(tmp, "no answer", [[prompt(10, None)],
                                [prompt(40, None), reviewer("b", 50, 11)]],
             100.0, 11)


def test_resume_without_timestamp(tmp):
    h = History(tmp, "resume-stamp")
    s = Session(h)
    resumed = prompt(0)
    del resumed["timestamp"]
    s.agent("p1", "proof-reviewer", reviewer("a", 20), resumed)
    s.main(100, says("m", 1, 100))
    s.built("a resume without timestamp", None, None, 100, rewritten=None,
            reasons=["a proof-reviewer of the session has no timestamp: the "
                     "bounces cannot be told apart"])


def test_rewrites_of_a_resumed_proof(tmp):
    h = History(tmp, "resumed-rewrites")
    s = Session(h)

    def write(ident, second):
        return says(f"m{ident}", second, 0,
                    called(ident, "Write", file_path="/w/tests/a.py"))

    s.agent("p1", "proof-reviewer", prompt(10, None), reviewer("a", 20),
            prompt(40), reviewer("b", 50))
    s.main(100, says("m", 1, 100), write("1", 2), write("2", 3), write("3", 30))
    s.built("the rework rewrites nothing of the first pass", 100.0, 100.0, 100,
            rewritten=1)


def test_one_proof(tmp):
    h = History(tmp, "oneproof")
    s = Session(h)
    s.agent("p1", "build-hex:proof-reviewer", says("a", 10, 1000))
    s.agent("val", "build-hex:validation-lead", says("b", 20, 300))
    s.main(1322, says("m1", 1, 2), says("m2", 30, 20))
    s.built("validation after the only proof stays", 322.0, 322.0, 1322)


def test_sum_that_does_not_match(tmp):
    h = History(tmp, "sum")
    h.forgets = True
    s = Session(h)
    for name, said_, total in (("2% below", 980, 1000), ("2% above", 1020, 1000)):
        s.main(total, says("m", 1, said_))
        s.built(name, float(said_), float(said_), total)
    for said_ in (979, 1021):
        s.main(1000, says("m", 1, said_))
        s.built(f"{said_} of 1000", None, None, 1000, rewritten=None, reasons=[
            f"the transcript adds up to {said_}.0 weighted tokens, more than 2% "
            "away from the 1000.0 of its cost-state line"])


def test_unreadable_subagent(tmp):
    h = History(tmp, "subagent")
    h.forgets = True
    s = Session(h)
    s.main(100, says("m", 1, 100))
    path = s.agent("x", "build-hex:qa-engineer", says("a", 2, 0))
    meta = path.with_suffix(".meta.json")
    none = dict(first=None, judgeless=None, total=100, rewritten=None)
    meta.unlink()
    s.built("no meta", **none,
            reasons=[f"cannot read {meta} (no regular file there)"])
    for name, text in (("not json", "{"), ("no type", "{}"), ("a list", "[]")):
        meta.write_text(text)
        s.built(f"meta {name}", **none,
                reasons=[f"cannot read {meta} (no `agentType` there)"])
    meta.write_text(json.dumps({"agentType": "qa"}))
    path.unlink()
    path.mkdir()
    s.built("subagent not a file", **none,
            reasons=[f"cannot read {path} (no regular file there)"])


def test_proof_without_timestamp(tmp):
    h = History(tmp, "stamps")
    s = Session(h)
    s.main(100, says("m", 1, 100))
    s.agent("p1", "proof-reviewer", message("a", at=""))
    s.agent("p2", "proof-reviewer", says("b", 2))
    s.built("no timestamp", None, None, 100, rewritten=None, reasons=[
        "a proof-reviewer of the session has no timestamp: the bounces cannot be "
        "told apart"])


def test_tests_rewritten(tmp):
    h = History(tmp, "rewritten")
    s = Session(h)

    def write(ident, second, path, name="Write", key="file_path"):
        return says(f"m{ident}", second, 0, called(ident, name, **{key: path}))

    def shell(ident, second, command):
        return says(f"m{ident}", second, 0, called(ident, "Bash", command=command))

    s.main(
        100, says("m", 1, 100),
        write("1", 2, "/w/tests/a.py"),                    # first write
        write("2", 3, "/w/tests/a.py", "Edit"),            # 1
        write("2", 3, "/w/tests/a.py", "Edit"),            # the same call
        write("3", 4, "/w/src/FooTest.java"),              # first write
        write("4", 5, "/w/src/FooTest.java", "MultiEdit"),  # 2
        write("5", 6, "/w/n/test_n.py", key="notebook_path"),
        write("6", 7, "/w/n/test_n.py", "NotebookEdit", "notebook_path"),  # 3
        write("7", 8, "/w/src/Foo.java"), write("8", 9, "/w/src/Foo.java"),
        write("9", 10, "/w/tests/a.py", "Edit"), failed("9"),
        write("10", 11, "/w/tests/b.py"),
        shell("11", 12, "cd /w && rm -f tests/b.py src/Foo.java 2>/dev/null"),  # 4
        shell("12", 13, "rm tests/b.py"),                  # already removed
        shell("13", 14, "echo 'rm tests/a.py'; ls tests/a.py"),
        shell("14", 15, "rm tests/never_written.py"),
        write("15", 16, "/w/tests/b.py"),                  # 5: written before
        shell("16", 17, 'echo "x\ny"\ngit -C /w rm -q /w/tests/b.py'),  # 6
        shell("17", 18, "rm -r src"),                      # 7: FooTest
        shell("18", 19, "rm n/test_*.py"),                 # 8
        shell("22", 19, "rm tests/c.py"),
        # Nothing but glob characters names no file: 2 files are alive here.
        shell("23", 22, "rm -rf * ./* ?? [*]"))
    # A subagent rewrites what the main session wrote: 9. And it wrote, before
    # the removal, what the main session removes: 10, by the time of the calls.
    s.agent("dev", "build-hex:adapter-dev", write("19", 20, "/w/tests/a.py"),
            write("21", 2, "/w/tests/c.py"))
    # The judge of the time is not the construction.
    s.agent("p1", "build-hex:proof-reviewer", write("20", 21, "/w/tests/a.py"))
    s.built("rewritten", 100.0, 100.0, 100, rewritten=10)


def test_rewrites_by_input(tmp):
    """(the paths written first, the events after them, the count)."""
    def tool(ident, name, given):
        return says(f"m{ident}", 5, 0, called(ident, name, **given)
                    if isinstance(given, dict) else
                    {"type": "tool_use", "id": ident, "name": name, "input": given})

    def shell(command):
        return tool("s", "Bash", {"command": command})

    def succeeded(ident):
        return {"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": ident}]}}

    a = "/w/tests/a.py"
    for name, path, events, count in (
            ("a result that is no error", a, [
                succeeded("w"), tool("2", "Write", {"file_path": a})], 1),
            ("after another command", a, [shell("cd /w && rm tests/a.py")], 1),
            ("before another command", a, [shell("rm tests/a.py; echo done")], 1),
            ("a plus in the name", "/w/tests/a+b.test.ts",
             [shell("rm tests/a+b.test.ts")], 1),
            ("brackets in the name", "/w/app/[id]/page.test.tsx",
             [shell("rm '/w/app/[id]/page.test.tsx'")], 1),
            ("a path from here", a, [shell("rm ./tests/a.py")], 1),
            ("an absolute directory", a, [shell("rm -r /w/tests")], 1),
            ("the rm of another program", a, [shell("docker rm tests/a.py")], 0),
            ("an input that is no mapping", a, [tool("x", "Write", "text")], 0)):
        first = says("m0", 1, 0, called("w", "Write", file_path=path))
        try:
            got = bench.tests_rewritten([("", "", None, [first, *events])])
        except Exception as e:
            got = type(e).__name__
        equal(f"rewrites, {name}", got, count)


def test_rounds_by_input(tmp):
    """(the events of a reviewer, its rounds as pairs of seconds)."""
    start, done = prompt(10, None), reviewer("a", 20)
    text = reviewer("t", 21, stop=None)
    unstamped = reviewer("u", 0)
    del unstamped["timestamp"]
    for name, events, rounds in (
            ("a text after the report", [start, done, text, prompt(40)],
             [(10, 21), (40, 40)]),
            ("an answer without timestamp", [start, done, unstamped, prompt(40)],
             [(10, 20), (40, 40)]),
            ("two messages before it works", [start, done, prompt(40), prompt(50)],
             [(10, 20), (40, 40)])):
        equal(f"rounds, {name}", bench.rounds_of(events),
              [(at(a), at(b)) for a, b in rounds])


def test_bounce_bounds(tmp):
    events = [prompt(10, None), reviewer("a", 20), prompt(40), reviewer("b", 50)]
    reasons = []
    _, bounced = bench.judges_and_bounces(
        [("p", "proof-reviewer", None, events)], reasons)
    equal("bounces: strictly between the two rounds",
          [bounced(at(s)) for s in (15, 20, 30, 40, 45)],
          [False, False, True, False, False])
    bench.judges_and_bounces(
        [("p", "proof-reviewer", None, [message("a", at="")])], reasons)
    equal("bounces: a lone proof needs no timestamp", reasons, [])

    found = []
    cycle = [("x", "qa", "y", []), ("y", "qa", "x", [])]
    walk = threading.Thread(target=lambda: found.append(
        bench.judges_and_bounces(cycle, [])[0]), daemon=True)
    walk.start()
    walk.join(5)
    equal("parents in a circle: the walk ends", found, [set()])


def test_spent_by_input(tmp):
    """(the lines of a transcript, how many messages they are)."""
    def line(kind="assistant", **keys):
        return {"type": kind, "message": {"usage": usage(1)}, **keys}

    for name, events, count in (
            ("one uuid, no message id", [line(uuid="u"), line(uuid="u")], 1),
            ("neither id nor uuid", [line(), line()], 2),
            ("usage on a line of another type", [line("user")], 0)):
        equal(f"spent, {name}", len(bench.spent([("", "", None, events)])), count)
    logs = [("p", "proof-reviewer", None, [says("a", 1, 100)])]
    equal("all spent by the judge: no figure, not 0",
          bench.first_pass_cost(logs, 100.0, {"p"}, lambda stamp: False, []),
          (None, None))


def test_rewritten_by(tmp):
    """The figure of a session just run, which never costs its record."""
    h = History(tmp, "just-run")
    os.environ["CLAUDE_CONFIG_DIR"] = str(h.w.config)
    h.transcript.write_bytes(lines(
        says("m1", 1, 0, called("1", "Write", file_path="/w/tests/a.py")),
        says("m2", 2, 0, called("2", "Write", file_path="/w/tests/a.py"))))
    equal("just run: counted", bench.rewritten_by(SESSION), 1)
    equal("just run: no transcript", [bench.rewritten_by(None),
                                      bench.rewritten_by("sess-none")], [None, None])
    (h.transcript.with_suffix("") / "subagents").mkdir(parents=True)
    (h.transcript.with_suffix("") / "subagents" / "agent-x.jsonl").write_text("")
    equal("just run: a subagent without meta", bench.rewritten_by(SESSION), None)
    # Too deep for the parser: an error nothing below catches.
    (h.transcript.with_suffix("") / "subagents" / "agent-x.meta.json").write_text(
        DEEP)
    try:
        got = bench.rewritten_by(SESSION)
    except Exception as e:
        got = type(e).__name__
    equal("just run: a meta no parser reads", got, None)


def test_test_files(tmp):
    for path in ("a/test/x", "tests/x", "a/__tests__/x", "FooTest.java",
                 "FooTests.java", "FooIT.java", "a/test_x.py", "x_test.go",
                 "x.test.ts", "x.spec.js"):
        check(f"a test file: {path}", bench.is_test(path))
    for path in ("src/Foo.java", "test", "tests.py", "a/testing/x", "Fooit.java",
                 "contest.py", ""):
        check(f"not a test file: {path!r}", not bench.is_test(path))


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
