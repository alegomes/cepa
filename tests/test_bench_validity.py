#!/usr/bin/env python3
"""An invalid construction is redone once, and the item leaves every arm at the
second invalidity (CS-7 of docs/spec/bancada-de-medicao.md), offline.

The `Blind` world of `test_bench_judge_blind.py`, with a builder and a judge that
number their calls and take per call what differs. Unlike the other bench tests,
nothing here passes `--no-redo` unless the case says so.

    python3 tests/test_bench_validity.py
"""

import json
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_bounce import numbered
from test_bench_judge_blind import JUDGE, Blind, write
from test_bench_rebuild import (BENCH, CONFIG, FAILURES, FAKE, check, dies,
                                equal, git)

PER_CALL = '\ns.update(s.get("call", {}).get(str(n), {}))\n'
BUILDER = numbered(FAKE, PER_CALL)
SEQ_JUDGE = numbered(JUDGE, PER_CALL).replace(
    '"verdict: proven\\n"', 's.get("proof", "verdict: proven\\n")').replace(
    "Path(path).write_text(text)", "text and Path(path).write_text(text)")
assert 's.get("proof"' in SEQ_JUDGE and "text and Path" in SEQ_JUDGE
# The judge can be caught in the middle of a session, as the builder can.
SEQ_JUDGE = SEQ_JUDGE.replace('for event in s["events"]:', '''if s.get("sleep"):
    child = subprocess.Popen(["sleep", str(s["sleep"])])
    Path(s["capture"] + ".child").write_text(str(child.pid))
    child.wait()
for event in s["events"]:''')
assert 's.get("sleep")' in SEQ_JUDGE

EXIT = "the session exited with code 3"
LIMIT = "the account hit its usage limit"
BAD = "verdict: nope\n"
BAD_WHY = ("proof docs/proof/{}.yaml: `verdict` is 'nope', not one of proven, "
           "unproven, needs-human")
HEADER = "{} valid judgment(s), judge: build-hex 9.9.9, common 9.9.9"


def needs_human(stopped="none", said="the owner has to choose"):
    head = "verdict: needs-human\n"
    if stopped is not None:
        head += f"stopped_by: {stopped}\n"
    return f"{head}routing_reason: {said}\n"


class Redo(Blind):
    def __init__(self, tmp, items=("IT-1",)):
        super().__init__(tmp)
        self.fake.write_text(BUILDER)
        (self.bin / "claude").write_text(SEQ_JUDGE)
        self.freeze([{**self.entry, "id": ident} for ident in items])

    def argv(self, *extra, item="IT-1", config="toy", run="r1"):
        return [sys.executable, str(BENCH), "rebuild", item, "--run", run,
                "--config", config, *extra]

    def judge_argv(self, ident, *extra):
        return [sys.executable, str(BENCH), "judge", ident, "--run", "r1", *extra]

    def judge(self, ident, *extra, env=None):
        return subprocess.run(self.judge_argv(ident, *extra),
                              env=env or self.judge_env(), capture_output=True,
                              text=True, timeout=90)

    def table(self):
        """The summary; the measures and the decision after it are asserted in
        `test_bench_table.py`."""
        p = subprocess.run([sys.executable, str(BENCH), "table", "--run", "r1"],
                           env=self.env(), capture_output=True, text=True,
                           timeout=60)
        p.stdout = p.stdout.split("measures, per item and arm:\n")[0]
        return p

    def made(self, path):
        return len([p for p in path.parent.glob(path.name + ".*")
                    if p.suffix[1:].isdigit()])

    def builds_made(self):
        return self.made(self.capture)

    def judged(self):
        return self.made(self.judge_capture)

    def next_builds(self, *changes):
        """What the next calls of the builder do differently."""
        start = self.builds_made()
        self.scenario["call"] = {str(start + n): c for n, c in enumerate(changes)}

    def next_judgings(self, *changes):
        start = self.judged()
        self.judge_scenario["call"] = {str(start + n): c
                                       for n, c in enumerate(changes)}

    def ids(self):
        """The builds of the run, oldest first."""
        return [json.loads(line)["id"] for line in self.key().splitlines()]

    def record_of(self, ident):
        return json.loads((self.builds / f"{ident}.json").read_text())

    def build(self, item="IT-1", config="toy", judged=True):
        """A valid build, with a valid judgment; returns its id."""
        p = self.rebuild(item=item, config=config)
        assert p.returncode == 0, p.stdout + p.stderr
        ident = self.ids()[-1]
        if judged:
            p = self.judge(ident)
            assert p.returncode == 0, p.stdout + p.stderr
        return ident

    def jdir(self, ident, n):
        return self.home.resolve() / "r1" / "judgments" / ident / str(n)

    def bdir(self, ident):
        return self.builds.resolve() / ident


def build_line(w, ident, state="INVALID", item="IT-1", commits=1):
    return f"{state} id={ident} item={item} commits={commits} dir={w.bdir(ident)}"


def judged_line(w, ident, n, verdict="proven", state="valid"):
    return f"{state} verdict={verdict} acceptance=complete dir={w.jdir(ident, n)}"


def deferred_build(why, item="IT-1"):
    return (f"not redone now ({why}): the next `bench rebuild` of item {item} "
            "with this configuration is the redo, and the last try")


def deferred_judgment(why):
    return (f"not redone now ({why}): the next `bench judge` of this build is the "
            "redo, and the last try")


def gone(item="IT-1"):
    return (f"item {item} is discarded: a construction of it was invalid twice, "
            "it leaves every arm")


def refusal(item="IT-1"):
    return (f"bench: refused: the item '{item}' is discarded from run 'r1': a "
            "construction of it was invalid twice (`bench table --run r1` says "
            "why)\n")


def lines(*text):
    return "".join(f"{line}\n" for line in text)


def said(name, p, code, *out, err=""):
    equal(name, (p.returncode, p.stdout, p.stderr), (code, lines(*out), err))


def test_declared_red_test(tmp):
    """The red test CS-7 declares."""
    w = Redo(tmp, items=("IT-1", "IT-2"))
    for item in ("IT-1", "IT-2"):
        w.build(item, "toy")
        w.build(item, "no-cepa")
    w.build("IT-2", "build-solo")
    w.next_builds({"rc": 3}, {"rc": 3})
    before = w.builds_made()
    p = w.rebuild(config="build-solo")
    equal("fails twice: two builds by one command",
          (p.returncode, w.builds_made() - before), (1, 2))
    said("fails twice: the table discards it in the three arms", w.table(), 0,
         HEADER.format(5),
         "item IT-1: discarded, out of every arm (toy, no-cepa, build-solo): "
         "invalid twice in build-solo",
         f"  - build: {EXIT}",
         f"  - build: {EXIT}",
         "item IT-2: counted",
         "  - toy: proven, redos=0",
         "  - no-cepa: proven, redos=0",
         "  - build-solo: proven, redos=0",
         "counted: 1 of 2 item(s)",
         "toy: proven at the first pass: 1 of 1",
         "no-cepa: proven at the first pass: 1 of 1",
         "build-solo: proven at the first pass: 1 of 1")

    w = Redo(tmp)
    w.build(config="toy")
    w.build(config="no-cepa")
    w.next_builds({"rc": 3})
    p = w.rebuild(config="build-solo")
    first, second = w.ids()[-2:]
    said("fails once: both attempts printed, exit of the last", p, 0,
         build_line(w, first), f"  - {EXIT}", build_line(w, second, "valid"))
    equal("fails once: the record shows one redo, of the first",
          [(w.record_of(i)["valid"], w.record_of(i)["redo_of"])
           for i in (first, second)], [(False, None), (True, first)])
    w.judge(second)
    said("fails once: the item counts", w.table(), 0,
         HEADER.format(3),
         "item IT-1: counted",
         "  - toy: proven, redos=0",
         "  - no-cepa: proven, redos=0",
         "  - build-solo: proven, redos=1",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 1 of 1",
         "no-cepa: proven at the first pass: 1 of 1",
         "build-solo: proven at the first pass: 1 of 1")


def test_discarded_build(tmp):
    """The output of the second invalidity, and nothing else of the item runs."""
    w = Redo(tmp)
    good = w.build(config="toy", judged=False)
    w.next_builds({"rc": 3}, {"rc": 3})
    p = w.rebuild(config="build-solo")
    first, second = w.ids()[-2:]
    said("two invalid builds: said", p, 1,
         build_line(w, first), f"  - {EXIT}",
         build_line(w, second), f"  - {EXIT}", gone())
    made, judged = w.builds_made(), w.judged()
    for name, run in (
            ("rebuild, the arm that failed", lambda: w.rebuild(config="build-solo")),
            ("rebuild, another arm", lambda: w.rebuild(config="no-cepa")),
            ("rebuild, historical", lambda: w.rebuild(config="historical")),
            ("judge of the good build", lambda: w.judge(good)),
            ("judge of an invalid build", lambda: w.judge(first)),
            ("judge --bounce", lambda: w.judge(good, "--bounce"))):
        said(f"discarded: {name} refused", run(), 2, err=refusal())
    equal("discarded: nothing launched or written",
          (w.builds_made(), w.judged(), len(w.ids()),
           list(w.home.glob("r1/judgments/*/*")),
           len(list(w.builds.iterdir()))), (made, judged, 3, [], 6))
    said("only a discarded item: the table shows it with no valid judgment",
         w.table(), 0,
         "0 valid judgment(s)",
         "item IT-1: discarded, out of every arm (toy, build-solo): invalid twice "
         "in build-solo",
         f"  - build: {EXIT}",
         f"  - build: {EXIT}",
         "counted: 0 of 1 item(s)",
         "toy: proven at the first pass: 0 of 0",
         "build-solo: proven at the first pass: 0 of 0")


def test_invalid_judgment(tmp):
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": BAD})
    p = w.judge(ident)
    said("invalid judgment: judged again by the same command", p, 0,
         judged_line(w, ident, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}",
         judged_line(w, ident, 2))
    equal("invalid judgment: the same build, no second one paid",
          (w.judged(), w.builds_made()), (2, 1))
    said("invalid judgment redone: the item counts with one redo", w.table(), 0,
         HEADER.format(1),
         "item IT-1: counted",
         "  - toy: proven, redos=1",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 1 of 1")
    w.next_judgings({"proof": BAD})
    p = w.judge(ident)
    said("a later judging of a judged build: no redo, nothing spent of the item",
         p, 1, judged_line(w, ident, 3, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}")

    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": BAD}, {"proof": BAD})
    p = w.judge(ident)
    said("two invalid judgments: discarded", p, 1,
         judged_line(w, ident, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}",
         judged_line(w, ident, 2, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}", gone())
    equal("two invalid judgments: no third try", w.judged(), 2)
    said("two invalid judgments: refused after", w.judge(ident), 2, err=refusal())
    said("two invalid judgments: the table", w.table(), 0,
         "0 valid judgment(s)",
         "item IT-1: discarded, out of every arm (toy): invalid twice in toy",
         f"  - judgment: {BAD_WHY.format(ident)}",
         f"  - judgment: {BAD_WHY.format(ident)}",
         "counted: 0 of 1 item(s)",
         "toy: proven at the first pass: 0 of 0")


def test_invalid_judgings_after_a_valid_one(tmp):
    """They are no invalidity of the construction, however many."""
    w = Redo(tmp)
    ident = w.build()
    w.next_judgings({"proof": BAD}, {"proof": BAD})
    for n in (2, 3):
        said(f"judged build, invalid judging {n - 1}: no redo, no discard",
             w.judge(ident), 1, judged_line(w, ident, n, "None", "INVALID"),
             f"  - {BAD_WHY.format(ident)}")
    said("judged build, two later invalid judgings: the item counts", w.table(), 0,
         HEADER.format(1),
         "item IT-1: counted",
         "  - toy: proven, redos=0",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 1 of 1")
    said("judged build, two later invalid judgings: not refused", w.judge(ident), 0,
         judged_line(w, ident, 4))


def test_judgings_in_number_order(tmp):
    """Folder 10 comes after folder 2, whatever order the file system lists them
    in: by name 10 comes first, and APFS puts 11 and 16 before 10 and 2 after."""
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.jdir(ident, 1).mkdir(parents=True)  # a judging that was interrupted
    w.next_judgings({"proof": BAD})
    said("number order: the invalid judging in folder 2",
         w.judge(ident, "--no-redo"), 1,
         judged_line(w, ident, 2, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}", deferred_judgment("--no-redo"))
    for n in range(3, 10):
        w.jdir(ident, n).mkdir()  # interrupted too
    said("number order: the valid judging in folder 10", w.judge(ident), 0,
         judged_line(w, ident, 10))
    for n in (11, 16):
        for gap in range(len(list(w.jdir(ident, 1).parent.iterdir())) + 1, n):
            w.jdir(ident, gap).mkdir()
        w.next_judgings({"proof": BAD})
        said(f"number order: a later invalid judging in folder {n}",
             w.judge(ident), 1, judged_line(w, ident, n, "None", "INVALID"),
             f"  - {BAD_WHY.format(ident)}")
    said("number order: the table counts the one before the valid", w.table(), 0,
         HEADER.format(1),
         "item IT-1: counted",
         "  - toy: proven, redos=1",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 1 of 1")


def test_shared_budget(tmp):
    """An invalid build, a valid redo, an invalid judgment: discarded."""
    w = Redo(tmp)
    w.next_builds({"rc": 3})
    assert w.rebuild().returncode == 0
    first, second = w.ids()
    w.next_judgings({"proof": BAD})
    p = w.judge(second)
    said("redo then invalid judgment: discarded, no second judging", p, 1,
         judged_line(w, second, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(second)}", gone())
    said("redo then invalid judgment: the table", w.table(), 0,
         "0 valid judgment(s)",
         "item IT-1: discarded, out of every arm (toy): invalid twice in toy",
         f"  - build: {EXIT}",
         f"  - judgment: {BAD_WHY.format(second)}",
         "counted: 0 of 1 item(s)",
         "toy: proven at the first pass: 0 of 0")


def limit(w, how):
    """A build the usage limit cut, as the stream can say it."""
    init = w.init("p1", "p2")
    result = {"type": "result", "is_error": True, "modelUsage": {}}
    hook = {"type": "system", "subtype": "hook_started"}
    extra = []
    if how == "event":
        extra = [{"type": "rate_limit_event",
                  "rate_limit_info": {"status": "rejected"}}]
    else:
        result["result"] = "You've hit your session limit · resets 4pm"
    return {"rc": 1, "events": [init, hook, *extra, result]}


def test_usage_limit_of_a_build(tmp):
    reasons = ["the session exited with code 1", "the result event says `is_error`",
               "no token usage in the result event", LIMIT]
    for how in ("event", "result text"):
        w = Redo(tmp)
        w.next_builds(limit(w, how))
        p = w.rebuild()
        [first] = w.ids()
        said(f"{how}: the redo waits", p, 1, build_line(w, first),
             *(f"  - {r}" for r in reasons), deferred_build("usage limit"))
        equal(f"{how}: one launch, the reason on record",
              (w.builds_made(), w.record_of(first)["invalid_reasons"]),
              (1, reasons))
        said(f"{how}: the table says what is missing", w.table(), 2, err=(
            "bench: refused: no valid judgment in "
            f"{w.home.resolve() / 'r1' / 'judgments'}\n"))
        w.next_builds(limit(w, how))
        p = w.rebuild()
        second = w.ids()[-1]
        said(f"{how}: the next call is the redo, and the last", p, 1,
             build_line(w, second), *(f"  - {r}" for r in reasons), gone())
        equal(f"{how}: redo_of", w.record_of(second)["redo_of"], first)
        equal(f"{how}: two launches in all", w.builds_made(), 2)
        said(f"{how}: the table shows every reason of each build", w.table(), 0,
             "0 valid judgment(s)",
             "item IT-1: discarded, out of every arm (toy): invalid twice in toy",
             f"  - build: {'; '.join(reasons)}",
             f"  - build: {'; '.join(reasons)}",
             "counted: 0 of 1 item(s)",
             "toy: proven at the first pass: 0 of 0")

    # Not the wall: redone at once.
    for name, event in (
            ("allowed", {"type": "rate_limit_event",
                         "rate_limit_info": {"status": "allowed"}}),
            ("info of another shape", {"type": "rate_limit_event",
                                       "rate_limit_info": "rejected"}),
            ("text of a result that is no error",
             {"type": "result", "result": "usage limit reached"})):
        w = Redo(tmp)
        events = list(w.scenario["events"])
        events.insert(2, event)
        if event["type"] == "result":
            events = [*events[:2], *events[3:], event]
            events[-1] = {**events[-2], **event}
        w.next_builds({"rc": 3, "events": events}, {})
        p = w.rebuild()
        equal(f"{name}: redone at once", (p.returncode, w.builds_made()), (0, 2))

    w = Redo(tmp)
    events = w.scenario["events"]
    w.next_builds({"events": [*events[:2], {
        "type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
        *events[2:]]})
    p = w.rebuild()
    equal("a build that ended well stays valid",
          (p.returncode, w.record_of(w.ids()[0])["invalid_reasons"]), (0, []))


def test_usage_limit_as_the_stream_says_it(tmp):
    rejected, allowed = ({"type": "rate_limit_event",
                          "rate_limit_info": {"status": status}}
                         for status in ("rejected", "allowed"))
    for name, events, text in (
            ("rejected, then allowed", [rejected, allowed], None),
            ("usage limit reached", [],
             "Claude AI usage limit reached|1700000000"),
            ("limit reached, resets", [], "5-hour limit reached \u00b7 resets 4pm")):
        w = Redo(tmp)
        cut = limit(w, "event")
        *head, result = cut["events"][:2] + cut["events"][-1:]
        if text:
            result = {**result, "result": text}
        w.next_builds({**cut, "events": [*head, *events, result]})
        p = w.rebuild()
        first = w.ids()[0]
        said(f"{name}: the redo waits", p, 1, build_line(w, first),
             "  - the session exited with code 1",
             "  - the result event says `is_error`",
             "  - no token usage in the result event", f"  - {LIMIT}",
             deferred_build("usage limit"))
        equal(f"{name}: one launch", w.builds_made(), 1)


def stopped_by(w, ident, n):
    """The field as the judgment record has it, absent told apart from null."""
    record = json.loads((w.jdir(ident, n) / "judgment.json").read_text())
    return record.get("stopped_by", "<absent>")


def no_judgment(w):
    return ("bench: refused: no valid judgment in "
            f"{w.home.resolve() / 'r1' / 'judgments'}\n")


def test_stopped_by_the_environment(tmp):
    """The judge declares the cause. Docker and the usage limit would be hit
    again at once, so the redo waits for the next call."""
    for cause, wall in (("docker", "Docker down"), ("usage-limit", "usage limit")):
        w = Redo(tmp)
        ident = w.build(judged=False)
        why = f"needs-human because of the environment: `stopped_by` is {cause}"
        w.next_judgings({"proof": needs_human(cause)})
        p = w.judge(ident)
        said(f"{cause}: invalid, the redo waits", p, 1,
             judged_line(w, ident, 1, "needs-human", "INVALID"),
             f"  - {why}", deferred_judgment(wall))
        equal(f"{cause}: one judging, the cause on record",
              (w.judged(), stopped_by(w, ident, 1)), (1, cause))
        said(f"{cause}: the table says what is missing", w.table(), 2,
             err=no_judgment(w))
        w.next_judgings({"proof": needs_human(cause)})
        p = w.judge(ident)
        said(f"{cause}: the next call is the redo, and the last", p, 1,
             judged_line(w, ident, 2, "needs-human", "INVALID"),
             f"  - {why}", gone())
        said(f"{cause}: the table shows the cause", w.table(), 0,
             "0 valid judgment(s)",
             "item IT-1: discarded, out of every arm (toy): invalid twice in toy",
             f"  - judgment: {why}", f"  - judgment: {why}",
             "counted: 0 of 1 item(s)",
             "toy: proven at the first pass: 0 of 0")

    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": needs_human("dead-session")})
    p = w.judge(ident)
    said("dead-session: invalid, judged again at once", p, 0,
         judged_line(w, ident, 1, "needs-human", "INVALID"),
         "  - needs-human because of the environment: `stopped_by` is "
         "dead-session",
         judged_line(w, ident, 2))
    equal("dead-session: the cause on record, null on the redo",
          (stopped_by(w, ident, 1), stopped_by(w, ident, 2)),
          ("dead-session", None))


def test_needs_human_that_is_a_judgment(tmp):
    """`none` is a judgment, whatever the words of the proof say: they are about
    the product."""
    words = "; ".join((
        "o dono precisa decidir se a assinatura fica bloqueada quando o limite "
        "de uso atingido for o do plano gratuito",
        "should a dead session be renewed silently or ask for login again",
        "the log-in screen shows when the session crashed",
        "usage limit reached by the customer",
        "no Testcontainers-based test covers the path",
        "the shutdown hook is not asserted", "Docker is not running"))
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": needs_human(said=f'"{words}"')})
    p = w.judge(ident)
    said("none: valid, a verdict", p, 0,
         judged_line(w, ident, 1, "needs-human"))
    equal("none: on record", stopped_by(w, ident, 1), "none")
    said("none: counts as not proven", w.table(), 0,
         HEADER.format(1),
         "item IT-1: counted",
         "  - toy: needs-human (not proven), redos=0",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 0 of 1")


def test_unproven_in_the_table(tmp):
    """`(not proven)` is said of `needs-human` only."""
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": "verdict: unproven\n"})
    w.judge(ident)
    said("unproven: the line of the arm", w.table(), 0,
         HEADER.format(1),
         "item IT-1: counted",
         "  - toy: unproven, redos=0",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 0 of 1")


def test_stopped_by_unreadable(tmp):
    """It cannot be told which it is, and a guess would bias an arm."""
    closed = "not one of docker, usage-limit, dead-session, none"
    for name, proof, why in (
            ("missing", needs_human(None), f"`stopped_by` is None, {closed}"),
            ("unknown", needs_human("Docker"),
             f"`stopped_by` is 'Docker', {closed}"),
            ("repeated", needs_human("none\nstopped_by: none"),
             "more than one `stopped_by` key")):
        w = Redo(tmp)
        ident = w.build(judged=False)
        w.next_judgings({"proof": proof})
        p = w.judge(ident)
        said(f"{name}: invalid, judged again at once", p, 0,
             judged_line(w, ident, 1, "needs-human", "INVALID"),
             f"  - proof docs/proof/{ident}.yaml: {why}",
             judged_line(w, ident, 2))
        equal(f"{name}: null on record", stopped_by(w, ident, 1), None)

    for verdict, field in (("proven", "stopped_by: docker\n"),
                           ("unproven", "stopped_by: x\nstopped_by: y\n")):
        w = Redo(tmp)
        ident = w.build(judged=False)
        w.next_judgings({"proof": f"verdict: {verdict}\n{field}"})
        said(f"{verdict}: the field is not looked at", w.judge(ident), 0,
             judged_line(w, ident, 1, verdict))
        equal(f"{verdict}: null on record", stopped_by(w, ident, 1), None)


def test_usage_limit_of_a_judgment(tmp):
    """The stream of the judge says it: the redo of any invalidity waits."""
    for name, proof, verdict, why in (
            ("bad verdict", BAD, "None", BAD_WHY),
            ("no stopped_by", needs_human(None), "needs-human",
             "proof docs/proof/{}.yaml: `stopped_by` is None, not one of docker, "
             "usage-limit, dead-session, none")):
        w = Redo(tmp)
        ident = w.build(judged=False)
        stream = [*w.judge_scenario["events"][:-1],
                  {"type": "rate_limit_event",
                   "rate_limit_info": {"status": "rejected"}},
                  w.judge_scenario["events"][-1]]
        w.next_judgings({"proof": proof, "events": stream})
        p = w.judge(ident)
        said(f"{name}, usage limit in the stream: the redo waits", p, 1,
             judged_line(w, ident, 1, verdict, "INVALID"),
             f"  - {why.format(ident)}", f"  - {LIMIT}",
             deferred_judgment("usage limit"))

    w = Redo(tmp)
    ident = w.build(judged=False)
    events = w.judge_scenario["events"]
    w.next_judgings({"events": [*events[:-1], {
        "type": "rate_limit_event", "rate_limit_info": {"status": "rejected"}},
        events[-1]]})
    said("a judging that ended well stays valid", w.judge(ident), 0,
         judged_line(w, ident, 1))


def test_no_proof_file(tmp):
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": ""}, {"proof": ""})
    why = f"proof docs/proof/{ident}.yaml: no file"
    p = w.judge(ident)
    said("no proof file twice: judged twice, discarded", p, 1,
         judged_line(w, ident, 1, "None", "INVALID"), f"  - {why}",
         judged_line(w, ident, 2, "None", "INVALID"), f"  - {why}", gone())
    equal("no proof file: two judgings of one build",
          (w.judged(), w.builds_made()), (2, 1))
    said("no proof file: the table shows the reasons", w.table(), 0,
         "0 valid judgment(s)",
         "item IT-1: discarded, out of every arm (toy): invalid twice in toy",
         f"  - judgment: {why}", f"  - judgment: {why}",
         "counted: 0 of 1 item(s)",
         "toy: proven at the first pass: 0 of 0")


def test_prompt(tmp):
    w = Redo(tmp)
    w.build()
    prompt = json.loads(Path(f"{w.judge_capture}.0").read_text())["prompt"]
    asked = ("for this key. The proof file also has one more key at its top "
             "level, `stopped_by`: `docker`, `usage-limit` or `dead-session` when "
             "exactly that kept the proof from running, `none` in every other "
             "case, including a tool the project lacks, a build that fails, or an "
             "item whose subject is one of those things. Item text")
    check("the prompt asks for `stopped_by`, inside <change>",
          asked in " ".join(prompt.split("<change>\n")[-1].split()), prompt)


def test_no_redo(tmp):
    w = Redo(tmp)
    w.next_builds({"rc": 3})
    p = w.rebuild("--no-redo")
    [first] = w.ids()
    said("--no-redo, build", p, 1, build_line(w, first), f"  - {EXIT}",
         deferred_build("--no-redo"))
    equal("--no-redo, build: one launch", w.builds_made(), 1)
    p = w.rebuild("--no-redo")
    second = w.ids()[-1]
    said("--no-redo: the next call is the redo all the same", p, 0,
         build_line(w, second, "valid"))
    equal("--no-redo: redo_of", w.record_of(second)["redo_of"], first)
    third = w.build(judged=False)
    equal("after a valid build the next one is a new construction",
          w.record_of(third)["redo_of"], None)
    w.next_judgings({"proof": BAD})
    p = w.judge(third, "--no-redo")
    said("--no-redo, judge", p, 1, judged_line(w, third, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(third)}", deferred_judgment("--no-redo"))
    equal("--no-redo, judge: one judging", w.judged(), 1)


def test_redo_that_cannot_start(tmp):
    """The first build is paid: an error after the launch, and the redo still
    waits."""
    w = Redo(tmp)
    git_of_the_test = w.bin / "git"
    script = ('#!/bin/sh\ncase "$*" in *" checkout --quiet -B item "*) '
              f'echo boom >&2; exit 1 ;; esac\nexec "{shutil.which("git")}" "$@"\n')
    (w.root / "git").write_text(script)
    (w.root / "git").chmod(0o755)
    w.next_builds({"rc": 3, "shell": [f"mv '{w.root / 'git'}' '{git_of_the_test}'"]})
    p = w.rebuild()
    [first] = w.ids()
    said("a redo that cannot start", p, 1, build_line(w, first, commits=0),
         f"  - {EXIT}",
         err="bench: error after the launch: cannot prepare the tree: boom\n")
    equal("a redo that cannot start: no directory of it",
          sorted(f.name for f in w.builds.iterdir()), [first, f"{first}.json"])
    git_of_the_test.unlink()
    p = w.rebuild()
    equal("a redo that cannot start: the next call is it",
          (p.returncode, w.record_of(w.ids()[-1])["redo_of"]), (0, first))


def test_redo_of_the_arm_only(tmp):
    """The pending redo is of that item and configuration."""
    w = Redo(tmp, items=("IT-1", "IT-2"))
    w.next_builds({"rc": 3})
    w.rebuild("--no-redo")
    other_config = w.build(config="no-cepa", judged=False)
    other_item = w.build(item="IT-2", judged=False)
    equal("another arm or item: not a redo",
          [w.record_of(i)["redo_of"] for i in (other_config, other_item)],
          [None, None])


def test_judge_of_an_invalid_build(tmp):
    """Nothing of it is counted, so nothing is redone."""
    w = Redo(tmp)
    w.next_builds({"rc": 3})
    w.rebuild("--no-redo")
    [ident] = w.ids()
    w.next_judgings({"proof": BAD})
    p = w.judge(ident)
    said("invalid build: judged once", p, 1,
         judged_line(w, ident, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}")


def chain(w, ident, bounces=0, first="proven"):
    return (f"chain id={ident} first_pass={first} bounces={bounces} final=proven "
            f"record={w.jdir(ident, 1).parent / 'bounces.json'}")


def test_bounce(tmp):
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": BAD})
    p = w.judge(ident, "--bounce")
    said("--bounce: an invalid first pass is judged again", p, 0,
         judged_line(w, ident, 1, "None", "INVALID"),
         f"  - {BAD_WHY.format(ident)}",
         judged_line(w, ident, 2), chain(w, ident))

    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": BAD}, {"proof": BAD})
    p = w.judge(ident, "--bounce")
    equal("--bounce: two invalid first passes, discarded",
          (p.returncode, w.judged(), p.stdout.split("\n")[-3]), (1, 2, gone()))
    said("--bounce: refused after", w.judge(ident, "--bounce"), 2, err=refusal())

    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": BAD})
    p = w.judge(ident, "--bounce", "--no-redo")
    equal("--bounce --no-redo: one judging",
          (p.returncode, w.judged(), p.stdout.split("\n")[2]),
          (1, 1, deferred_judgment("--no-redo")))

    # After the first pass an invalid judgment only stops the chain.
    w = Redo(tmp)
    ident = w.build(judged=False)
    w.next_judgings({"proof": "verdict: unproven\n"}, {"proof": BAD},
                    {"proof": BAD})
    w.next_builds({"shell": [write("a.py", text="x = 3"),
                             "git -c user.name=b -c user.email=b@b commit -qam f"]})
    for n in (2, 3):
        p = w.judge(ident, "--bounce")
        equal(f"a later pass invalid, call {n - 1}: stops, no redo, no discard",
              (p.returncode, w.judged(), "discarded" in p.stdout,
               "redone" in p.stdout), (1, n, False, False))
    p = w.judge(ident, "--bounce")
    equal("the same command goes on", (p.returncode, w.judged()), (0, 4))
    said("a finished chain of a discarded item still prints its result",
         discard_then(w, ident), 0, chain(w, ident, 1, "unproven"))


def discard_then(w, ident):
    w.next_builds({"rc": 3}, {"rc": 3})
    w.rebuild()
    return w.judge(ident, "--bounce")


def test_historical(tmp):
    """No transcript: history cannot be measured, twice."""
    w = Redo(tmp)
    git(w.repo, "switch", "-qc", "first-pass", w.base)
    (w.repo / "a.py").write_text("x = 3\n")
    git(w.repo, "commit", "-qam", "by hand")
    first_pass = git(w.repo, "rev-parse", "HEAD")
    git(w.repo, "switch", "-q", "main")
    w.freeze([{**w.entry, "first_pass_commit": first_pass,
               "session_id": "sess-old"}])
    p = w.rebuild(config="historical",
                  env=w.env(CLAUDE_CONFIG_DIR=str(w.root / "none")))
    first, second = w.ids()
    why = "the transcript of session sess-old is not on disk"
    equal("historical: redone by the same command, discarded",
          (p.returncode, p.stdout.split("\n")[-2],
           [w.record_of(i)["redo_of"] for i in (first, second)],
           w.record_of(first)["invalid_reasons"][0]),
          (1, gone(), [None, first], why))


def test_two_constructions(tmp):
    """CS-8 needs two valid constructions of an arm; the first is the one shown."""
    w = Redo(tmp)
    one = w.build(judged=False)
    two = w.build(judged=False)
    w.next_judgings({"proof": "verdict: unproven\n"})
    w.judge(two)
    said("the first construction not judged yet: not finished", w.table(), 0,
         HEADER.format(1),
         "item IT-1: not finished",
         "  - toy: missing the judgment",
         "counted: 0 of 1 item(s)",
         "toy: proven at the first pass: 0 of 0")
    w.judge(one)
    said("two valid constructions: the first shown", w.table(), 0,
         HEADER.format(2),
         "item IT-1: counted",
         "  - toy: proven, redos=0",
         "counted: 1 of 1 item(s)",
         "toy: proven at the first pass: 1 of 1")
    w.next_builds({"rc": 3}, {"rc": 3})
    w.rebuild()
    equal("a later construction invalid twice discards the item",
          w.table().stdout.split("\n")[1],
          "item IT-1: discarded, out of every arm (toy): invalid twice in toy")


def test_redone_build_not_judged(tmp):
    """The invalidity of its build is no judgment to redo."""
    w = Redo(tmp, items=("IT-1", "IT-2"))
    w.next_builds({"rc": 3})
    p = w.rebuild()
    first, second = w.ids()
    said("redone build: the redo is valid", p, 0,
         build_line(w, first), f"  - {EXIT}", build_line(w, second, "valid"))
    w.build(item="IT-2")
    said("redone build, not judged: the judgment is what is missing",
         w.table(), 0,
         HEADER.format(1),
         "item IT-1: not finished",
         "  - toy: missing the judgment",
         "item IT-2: counted",
         "  - toy: proven, redos=0",
         "counted: 1 of 2 item(s)",
         "toy: proven at the first pass: 1 of 1")


def test_not_finished(tmp):
    w = Redo(tmp, items=("IT-1", "IT-2", "IT-3"))
    w.build(config="toy")
    w.next_builds({"rc": 3})
    w.rebuild("--no-redo", config="no-cepa")
    ident = w.build(item="IT-2", judged=False)
    w.next_judgings({"proof": BAD})
    w.judge(ident, "--no-redo")
    said("what is missing, per item and arm", w.table(), 0,
         HEADER.format(1),
         "item IT-1: not finished",
         "  - no-cepa: missing the redo of the build",
         "item IT-2: not finished",
         "  - toy: missing the redo of the judgment",
         "  - no-cepa: missing the build",
         "item IT-3: not finished",
         "  - toy: missing the build",
         "  - no-cepa: missing the build",
         "counted: 0 of 3 item(s)",
         "toy: proven at the first pass: 0 of 0",
         "no-cepa: proven at the first pass: 0 of 0")


def test_interrupted(tmp):
    """A directory with no record is no invalidity."""
    w = Redo(tmp)
    mark = Path(f"{w.capture}.0.child")
    w.next_builds({"sleep": 60})
    proc = subprocess.Popen(w.argv(), env=w.env(), stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    end = time.monotonic() + 30
    while not (mark.is_file() and mark.read_text()) and time.monotonic() < end:
        time.sleep(0.05)
    proc.send_signal(signal.SIGTERM)
    proc.communicate(timeout=30)
    equal("interrupted: a directory, no record",
          (proc.returncode, len(list(w.builds.iterdir())), w.records()),
          (128 + signal.SIGTERM, 1, []))
    ident = w.build(judged=False)
    equal("interrupted: the next one is no redo",
          w.record_of(ident)["redo_of"], None)
    (w.jdir(ident, 1)).mkdir(parents=True)  # a judging that was interrupted
    w.next_judgings({"proof": BAD})
    p = w.judge(ident)
    equal("interrupted judging: not counted, the redo still there",
          (p.returncode, w.judged()), (0, 2))


def terminate_when(mark, argv, env):
    """SIGTERM once the session has written `mark`: (the command, ended, its
    stdout and stderr). The session sleeps long enough to be caught and no
    longer than a command that ignores the signal may take to show it."""
    proc = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True)
    end = time.monotonic() + 30
    while (not (mark.is_file() and mark.read_text()) and proc.poll() is None
           and time.monotonic() < end):
        time.sleep(0.05)
    proc.send_signal(signal.SIGTERM)
    out, err = proc.communicate(timeout=60)
    return proc, out, err


def test_interrupted_redo(tmp):
    """The signals are armed again for the second session of a command."""
    stopped = f"bench: interrupted by signal {int(signal.SIGTERM)}\n"

    w = Redo(tmp)
    mark = Path(f"{w.capture}.1.child")
    w.next_builds({"rc": 3}, {"sleep": 10})
    proc, out, err = terminate_when(mark, w.argv(), w.env())
    first = w.ids()[0]
    equal("SIGTERM in the redo of a build",
          (proc.returncode, out, err),
          (128 + signal.SIGTERM,
           lines(build_line(w, first), f"  - {EXIT}"), stopped))
    check("SIGTERM in the redo of a build: its session is dead",
          mark.is_file() and dies(int(mark.read_text())))
    w.next_builds({})
    p = w.rebuild()
    equal("SIGTERM in the redo of a build: the redo is still there",
          (p.returncode, w.record_of(w.ids()[-1])["redo_of"]), (0, first))

    w = Redo(tmp)
    ident = w.build(judged=False)
    mark = Path(f"{w.judge_capture}.1.child")
    w.next_judgings({"proof": BAD}, {"sleep": 10})
    proc, out, err = terminate_when(mark, w.judge_argv(ident), w.judge_env())
    equal("SIGTERM in the redo of a judgment",
          (proc.returncode, out, err),
          (128 + signal.SIGTERM,
           lines(judged_line(w, ident, 1, "None", "INVALID"),
                 f"  - {BAD_WHY.format(ident)}"), stopped))
    check("SIGTERM in the redo of a judgment: its session is dead",
          mark.is_file() and dies(int(mark.read_text())))
    w.next_judgings({})
    p = w.judge(ident)
    equal("SIGTERM in the redo of a judgment: the redo is still there",
          (p.returncode, w.judged()), (0, 3))


def test_records_of_something_else(tmp):
    """A judgment of another tip spends nothing; a key line that names no build
    is skipped."""
    w = Redo(tmp)
    ident = w.build(judged=False)
    old = w.jdir(ident, 1)
    old.mkdir(parents=True)
    (old / "judgment.json").write_text(json.dumps(
        {"valid": False, "invalid_reasons": ["x"], "build_head_commit": "0" * 40}))
    outside = w.home / "r1" / "outside.json"
    outside.write_text("[]")
    with open(w.home / "r1" / "key.jsonl", "a") as key:
        key.write('noise\n{"id": "../outside", "config": "toy"}\n'
                  '{"id": 5, "config": "toy"}\n{"id": "x", "config": 5}\n')
    (w.builds / "x.json").write_text("[]")
    w.next_judgings({"proof": BAD})
    p = w.judge(ident)
    equal("another tip and junk in the key: judged again " + p.stderr,
          (p.returncode, w.judged()), (0, 2))


def test_unreadable_records(tmp):
    w = Redo(tmp)
    ident = w.build(judged=False)
    path = w.builds.resolve() / f"{ident}.json"
    other = w.build(config="no-cepa", judged=False)
    (w.builds / f"{other}.json").write_text("[]")
    other_path = w.builds.resolve() / f"{other}.json"
    said("a record that is no object: refused, named", w.judge(ident), 2, err=(
        f"bench: refused: cannot read {other_path}: not a JSON object\n"))
    (w.builds / f"{other}.json").write_text("{")
    p = w.table()
    check("a record that is not JSON: refused, named",
          p.returncode == 2 and p.stderr.startswith(
              f"bench: refused: cannot read {other_path}: "), p.stderr)
    (w.builds / f"{other}.json").chmod(0)
    said("a record that cannot be opened: refused, named", w.table(), 2, err=(
        f"bench: refused: cannot read {other_path}: [Errno 13] Permission denied: "
        f"'{other_path}'\n"))
    (w.builds / f"{other}.json").unlink()
    equal("a key line with no record is skipped",
          (w.judge(ident).returncode, path.is_file()), (0, True))


def test_help(tmp):
    w = Redo(tmp)
    for command in ("rebuild", "judge"):
        p = subprocess.run([sys.executable, str(BENCH), command, "--help"],
                           env=w.env(), capture_output=True, text=True, timeout=60)
        check(f"{command} --help says what --no-redo does",
              "--no-redo leave the redo of an invalid attempt to the next call"
              in " ".join(p.stdout.split()), p.stdout)


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    if sys.argv[1:]:
        tests = [t for t in tests if t.__name__ in sys.argv[1:]]
    tmp = tempfile.mkdtemp(prefix="bench-validity-")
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
