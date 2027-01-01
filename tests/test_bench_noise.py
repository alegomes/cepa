#!/usr/bin/env python3
"""The noise step comes before the thirty items, and holds the rest back when
the noise arm disagrees with itself (CS-8 of docs/spec/bancada-de-medicao.md),
offline.

The `Redo` world of `test_bench_validity.py`, with what the `historical` arm
needs to be valid (a first pass, a transcript and a run log per item). Most cases
write the records of the noise step as files; one makes them with the real
`rebuild` and `judge`.

    python3 tests/test_bench_noise.py
"""

import itertools
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_judge_blind import REAL_GIT
from test_bench_rebuild import (BENCH, FAILURES, RESULT, WEIGHTED, check, dies,
                                equal, git)
from test_bench_validity import (EXIT, HEADER, LIMIT, Redo, limit, lines, said,
                                 terminate_when)

SOLO = "build-solo"
IDENTS = itertools.count(1)
NO_HEAD = "0" * 40


class Noise(Redo):
    def __init__(self, tmp, count=5):
        super().__init__(tmp)
        self.items = [f"IT-{n}" for n in range(1, count + 1)]
        self.claude = self.root / "claude-config"
        (self.claude / "projects" / "p").mkdir(parents=True)
        git(self.repo, "switch", "-qc", "first-pass", self.base)
        (self.repo / "a.py").write_text("x = 3\n")
        git(self.repo, "commit", "-qam", "historical work")
        self.first = git(self.repo, "rev-parse", "HEAD")
        git(self.repo, "switch", "-q", "main")
        records = self.repo / ".claude" / "queues" / "q" / "until"
        records.mkdir(parents=True)
        events, log = [], []
        for item in self.items:
            session = f"sess-{item}"
            # The message adds up to the cost-state, as in a real transcript.
            message = {"type": "assistant", "message": {"id": "m", "usage": {
                "input_tokens": WEIGHTED}}}
            self.transcript(item).write_text(json.dumps(message) + "\n" + json.dumps({
                "type": "cost-state", "startTime": 1_796_126_400_000,
                "totalDuration": 1000, "totalCostUSD": 1.25,
                "modelUsage": RESULT["modelUsage"]}) + "\n")
            events.append({"evento": "item_start", "id": item,
                           "quando": "2026-12-01T00:00:00+00:00",
                           "session_id": session})
            log.append({**self.init("p1"), "session_id": session,
                        "model": "m-old"})
        (records / "2026-12-01-0800.jsonl").write_text(
            "".join(json.dumps(e) + "\n" for e in events))
        (records / "2026-12-01-0800.log").write_text(
            "".join(json.dumps(e) + "\n" for e in log))
        self.freeze_items()

    def transcript(self, item):
        return self.claude / "projects" / "p" / f"sess-{item}.jsonl"

    def freeze_items(self, **changes):
        """`changes`: {item with `_` for `-`: keys of its entry}."""
        self.freeze([{**self.entry, "id": item, "first_pass_commit": self.first,
                      "session_id": f"sess-{item}",
                      **changes.get(item.replace("-", "_"), {})}
                     for item in self.items])

    def env(self, **extra):
        return super().env(CLAUDE_CONFIG_DIR=str(self.claude), **extra)

    def all_argv(self, *extra):
        return [sys.executable, str(BENCH), "rebuild", "--all", "--run", "r1",
                *extra]

    def all(self, *extra, env=None):
        return self.cli(*self.all_argv(*extra)[2:], env=env)

    def noise(self):
        return self.cli("table", "--run", "r1", "--noise")

    def cli(self, *args, env=None):
        return subprocess.run([sys.executable, str(BENCH), *args],
                              env=env or self.env(), capture_output=True,
                              text=True, timeout=240)

    # Records written by hand.

    def record_hand(self, item, *verdicts, config=SOLO, version="9.9.9"):
        """One valid build per verdict, judged with it; None: not judged.
        Returns their ids."""
        idents = []
        for verdict in verdicts:
            ident = f"f{next(IDENTS):07d}"
            idents.append(ident)
            self.builds.mkdir(parents=True, exist_ok=True)
            with open(self.home / "r1" / "key.jsonl", "a") as key:
                key.write(json.dumps({"id": ident, "config": config}) + "\n")
            (self.builds / f"{ident}.json").write_text(json.dumps(
                {"id": ident, "item": item, "redo_of": None, "valid": True,
                 "invalid_reasons": [], "head_commit": NO_HEAD}))
            if verdict:
                self.judgment(ident, 1, verdict, version=version)
        return idents

    def judgment(self, ident, n, verdict, valid=True, version="9.9.9"):
        jdir = self.jdir(ident, n)
        jdir.mkdir(parents=True)
        (jdir / "judgment.json").write_text(json.dumps(
            {"valid": valid, "verdict": verdict, "build_head_commit": NO_HEAD,
             "invalid_reasons": [] if valid else ["bad proof"],
             "plugins": [{"name": name, "version": version}
                         for name in ("build-hex", "common")]}))

    def pairs(self, *pairs):
        """The noise step of the first items of the list."""
        return [self.record_hand(item, *pair) for item, pair in zip(self.items, pairs)]

    def state(self):
        """Everything a refusal must leave as it was."""
        return (self.builds_made(), self.judged(),
                (self.home / "r1" / "key.jsonl").read_text()
                if (self.home / "r1" / "key.jsonl").is_file() else "",
                sorted(str(p) for p in self.home.rglob("*")), self.new_refs())

    def made_by_all(self, since=0):
        """(item, configuration) of each build from line `since` of the key."""
        return [(self.record_of(line["id"])["item"], line["config"])
                for line in map(json.loads, self.key().splitlines()[since:])]

    def report(self, ident, state="valid", commits=1):
        return (f"{state} id={ident} item={self.record_of(ident)['item']} "
                f"commits={commits} dir={self.bdir(ident)}")


AGREE = ("proven", "proven")
DIFFER = ("proven", "unproven")
ARMS = ("historical", SOLO, "no-cepa")
REVIEW = ("the noise step: {} of 5 items with different verdicts: over the limit "
          "of 1, the size of the experiment has to be reviewed (`bench table --run "
          "r1 --noise`)")


def refused(w, name, p, why):
    said(f"{name}: refused", p, 2, err=f"bench: refused: {why}\n")


def nothing(w, name, run, why):
    before = w.state()
    refused(w, name, run(), why)
    equal(f"{name}: nothing launched or written", w.state(), before)


def all_built(count, discarded=0):
    return (f"all built: {count} item(s), {discarded} discarded, the others with "
            "a valid build in historical, build-solo, no-cepa")


def stopped(item):
    return (f"stopped at item {item}: a build is still invalid; `bench rebuild "
            "--all --run r1` goes on from there")


def test_declared_red_test(tmp):
    """The red test CS-8 declares."""
    w = Noise(tmp)
    nothing(w, "no noise step on record", w.all,
            "the noise step is not finished: "
            + "; ".join(f"{item} lacks the first build, the second build"
                        for item in w.items)
            + " (`bench table --run r1 --noise` gives the commands)")

    w = Noise(tmp)
    w.pairs(DIFFER, AGREE, DIFFER, AGREE, AGREE)
    nothing(w, "2 of 5 differ", w.all, REVIEW.format(2))

    w = Noise(tmp)
    w.pairs(DIFFER, AGREE, AGREE, AGREE, AGREE)
    p = w.all()
    equal("1 of 5 differs: launches " + p.stderr,
          (p.returncode, w.builds_made()), (0, 5))


def test_end_to_end(tmp):
    """The noise step made by `rebuild` and `judge`, then the rest."""
    w = Noise(tmp, count=6)
    for n, item in enumerate(w.items[:5]):
        for build in (1, 2):
            p = w.rebuild(item=item, config=SOLO)
            assert p.returncode == 0, p.stdout + p.stderr
            ident = w.ids()[-1]
            if (n, build) == (0, 2):
                w.next_judgings({"proof": "verdict: unproven\n"})
            else:
                w.next_judgings({})
            p = w.judge(ident)
            assert p.returncode == 0, p.stdout + p.stderr
    said("real noise step: the table", w.noise(), 0,
         HEADER.format(10),
         "item IT-1: build-solo proven, unproven: differ",
         *(f"item IT-{n}: build-solo proven, proven: agree" for n in range(2, 6)),
         "noise step: 1 of 5 items with different verdicts: passed")
    launched, judged = w.builds_made(), w.judged()
    p = w.all()
    new = w.ids()[10:]
    said("real noise step: --all goes on", p, 0,
         *(w.report(ident) for ident in new), all_built(6))
    equal("real noise step: item by item, the noise builds not paid again",
          w.made_by_all(10),
          [*((item, arm) for item in w.items[:5]
             for arm in ("historical", "no-cepa")),
           *(("IT-6", arm) for arm in ARMS)])
    equal("real noise step: sessions launched, none judged",
          (w.builds_made() - launched, w.judged()), (7, judged))

    launched, key = w.builds_made(), w.key()
    said("a second call: nothing left to build", w.all(), 0, all_built(6))
    equal("a second call: nothing launched or written",
          (w.builds_made(), w.key()), (launched, key))


def test_what_is_missing(tmp):
    """Each thing that can be missing, and the command that supplies it."""
    w = Noise(tmp, count=6)
    ids = w.pairs(AGREE, ("proven", None), (None, None), ("proven",), DIFFER)
    second, (third, fourth) = ids[1][1], ids[2]
    nothing(w, "partial", w.all,
            f"the noise step is not finished: IT-2 lacks the judgment of build "
            f"{second}; IT-3 lacks the judgment of build {third}, the judgment of "
            f"build {fourth}; IT-4 lacks the second build (`bench table --run r1 "
            "--noise` gives the commands)")
    said("partial: the table gives the commands", w.noise(), 0,
         HEADER.format(6),
         "item IT-1: build-solo proven, proven: agree",
         "item IT-2: not finished",
         f"  - missing the judgment of build {second}: bench judge {second} "
         "--run r1",
         "item IT-3: not finished",
         f"  - missing the judgment of build {third}: bench judge {third} --run r1",
         f"  - missing the judgment of build {fourth}: bench judge {fourth} "
         "--run r1",
         "item IT-4: not finished",
         "  - missing the second build: bench rebuild IT-4 --run r1 --config "
         "build-solo",
         "item IT-5: build-solo proven, unproven: differ",
         "noise step: 2 of 5 items with both verdicts, 1 with different verdicts: "
         "not finished")

    w = Noise(tmp)
    build = "bench rebuild {} --run r1 --config build-solo"
    said("no record at all: the table shows what is missing", w.noise(), 0,
         "0 valid judgment(s)",
         *(line for item in w.items for line in (
             f"item {item}: not finished",
             f"  - missing the first build: {build.format(item)}",
             f"  - missing the second build: {build.format(item)}")),
         "noise step: 0 of 5 items with both verdicts, 0 with different verdicts: "
         "not finished")
    said("no record at all: plain table refuses as before", w.table(), 2, err=(
        "bench: refused: no valid judgment in "
        f"{w.home.resolve() / 'r1' / 'judgments'}\n"))

    # Over the limit already, and not finished: finishing comes first.
    w = Noise(tmp)
    w.pairs(DIFFER, DIFFER, AGREE, AGREE)
    equal("2 differ and one item to go: not finished",
          w.noise().stdout.split("\n")[-2],
          "noise step: 4 of 5 items with both verdicts, 2 with different "
          "verdicts: not finished")
    nothing(w, "2 differ and one item to go", w.all,
            "the noise step is not finished: IT-5 lacks the first build, the "
            "second build (`bench table --run r1 --noise` gives the commands)")


def test_pending_redo_and_order(tmp):
    """An invalid build waiting for its redo is none of the two, and the judgment
    that is missing comes before the build that is missing."""
    build = "bench rebuild IT-1 --run r1 --config build-solo"
    end = ("noise step: 4 of 5 items with both verdicts, 0 with different "
           "verdicts: not finished")
    rest = [f"item IT-{n}: build-solo proven, proven: agree" for n in range(2, 6)]
    why = ("the noise step is not finished: IT-1 lacks {} (`bench table --run r1 "
           "--noise` gives the commands)")

    w = Noise(tmp)
    for item in w.items[1:]:
        w.record_hand(item, *AGREE)
    w.next_builds({"rc": 3})
    p = w.rebuild("--no-redo", item="IT-1", config=SOLO)
    assert p.returncode == 1, p.stdout + p.stderr
    said("pending redo: the table asks for both builds", w.noise(), 0,
         HEADER.format(8),
         "item IT-1: not finished",
         f"  - missing the first build: {build}",
         f"  - missing the second build: {build}",
         *rest, end)
    nothing(w, "pending redo", w.all,
            why.format("the first build, the second build"))

    w = Noise(tmp)
    [ident] = w.record_hand("IT-1", None)
    for item in w.items[1:]:
        w.record_hand(item, *AGREE)
    said("one build, not judged: the judgment, then the second build", w.noise(), 0,
         HEADER.format(8),
         "item IT-1: not finished",
         f"  - missing the judgment of build {ident}: bench judge {ident} --run r1",
         f"  - missing the second build: {build}",
         *rest, end)
    nothing(w, "one build, not judged", w.all,
            why.format(f"the judgment of build {ident}, the second build"))


def test_over_and_passed(tmp):
    w = Noise(tmp)
    w.pairs(DIFFER, ("unproven", "proven"), AGREE, ("unproven", "unproven"),
            ("needs-human", "proven"))
    said("3 of 5: the table", w.noise(), 0,
         HEADER.format(10),
         "item IT-1: build-solo proven, unproven: differ",
         "item IT-2: build-solo unproven, proven: differ",
         "item IT-3: build-solo proven, proven: agree",
         "item IT-4: build-solo unproven, unproven: agree",
         "item IT-5: build-solo needs-human, proven: differ",
         "noise step: 3 of 5 items with different verdicts: over the limit of 1, "
         "the size of the experiment has to be reviewed")
    nothing(w, "3 of 5", w.all, REVIEW.format(3))

    # `needs-human` is not proven, as in the table.
    w = Noise(tmp)
    w.pairs(("needs-human", "unproven"), ("unproven", "needs-human"),
            ("needs-human", "needs-human"), AGREE, AGREE)
    said("needs-human beside unproven: they agree", w.noise(), 0,
         HEADER.format(10),
         "item IT-1: build-solo needs-human, unproven: agree",
         "item IT-2: build-solo unproven, needs-human: agree",
         "item IT-3: build-solo needs-human, needs-human: agree",
         "item IT-4: build-solo proven, proven: agree",
         "item IT-5: build-solo proven, proven: agree",
         "noise step: 0 of 5 items with different verdicts: passed")
    p = w.all()
    equal("0 of 5: launches " + p.stderr, (p.returncode, w.builds_made()), (0, 5))


def test_third_construction(tmp):
    """Only the first two of the noise arm count, and only those of that arm."""
    w = Noise(tmp)
    w.record_hand("IT-1", "unproven", config="no-cepa")
    w.pairs(("proven", "proven", "unproven"), ("unproven", "proven", "proven"),
            AGREE, AGREE, AGREE)
    said("third build: ignored", w.noise(), 0,
         HEADER.format(13),
         "item IT-1: build-solo proven, proven: agree",
         "item IT-2: build-solo unproven, proven: differ",
         *(f"item IT-{n}: build-solo proven, proven: agree" for n in range(3, 6)),
         "noise step: 1 of 5 items with different verdicts: passed")


def lose(w, item):
    """Two invalid judgments of a third build: the item leaves every arm."""
    [ident] = w.record_hand(item, None)
    w.judgment(ident, 1, None, valid=False)
    w.judgment(ident, 2, None, valid=False)


def test_discarded(tmp):
    skip = ("item IT-2: discarded before both verdicts, the next item of the list "
            "takes its place")
    w = Noise(tmp, count=7)
    w.record_hand("IT-1", *AGREE)
    w.record_hand("IT-2", "proven")
    lose(w, "IT-2")
    for item, pair in zip(w.items[2:6], (DIFFER, AGREE, AGREE, AGREE)):
        w.record_hand(item, *pair)
    said("discarded before both verdicts: replaced", w.noise(), 0,
         HEADER.format(11),
         "item IT-1: build-solo proven, proven: agree",
         skip,
         "item IT-3: build-solo proven, unproven: differ",
         *(f"item IT-{n}: build-solo proven, proven: agree" for n in range(4, 7)),
         "noise step: 1 of 5 items with different verdicts: passed")
    p = w.all()
    equal("discarded before both verdicts: the batch skips it " + p.stderr,
          (p.returncode, p.stdout.split("\n")[-2], w.builds_made(),
           sorted({item for item, _ in w.made_by_all(12)})),
          (0, all_built(7, 1), 7, ["IT-1", "IT-3", "IT-4", "IT-5", "IT-6", "IT-7"]))

    # With both verdicts it stays, and the window does not move.
    w = Noise(tmp, count=6)
    w.pairs(DIFFER, AGREE, AGREE, AGREE, AGREE)
    lose(w, "IT-1")
    said("discarded after both verdicts: it stays", w.noise(), 0,
         HEADER.format(10),
         "item IT-1: build-solo proven, unproven: differ",
         *(f"item IT-{n}: build-solo proven, proven: agree" for n in range(2, 6)),
         "noise step: 1 of 5 items with different verdicts: passed")
    p = w.all()
    equal("discarded after both verdicts: the gate stays open, nothing of it built "
          + p.stderr,
          (p.returncode, p.stdout.split("\n")[-2],
           "IT-1" in [item for item, _ in w.made_by_all(11)]),
          (0, all_built(6, 1), False))


def test_too_few_items(tmp):
    w = Noise(tmp, count=4)
    w.pairs(AGREE, AGREE, AGREE, AGREE)
    why = ("the list has only 4 item(s) it can use, of 5: the noise step can "
           "never finish")
    said("4 items: the table", w.noise(), 0,
         HEADER.format(8),
         *(f"item IT-{n}: build-solo proven, proven: agree" for n in range(1, 5)),
         f"noise step: {why}")
    nothing(w, "4 items", w.all, why)

    # Discards can leave fewer than five too.
    w = Noise(tmp)
    lose(w, "IT-3")
    equal("5 items, one discarded", w.noise().stdout.split("\n")[-2],
          f"noise step: {why}")


def test_judge_versions(tmp):
    w = Noise(tmp)
    ids = w.pairs(AGREE, AGREE, AGREE, AGREE)
    [(other,)] = [w.record_hand("IT-5", "proven", version="1.0")]
    w.record_hand("IT-5", "proven")
    where = ", ".join(f"{i}/1" for i in sorted(
        [i for pair in ids for i in pair] + [w.ids()[-1]]))
    why = ("the judgments of this run used different versions of the judge: "
           f"build-hex 9.9.9, common 9.9.9 in {where}; build-hex 1.0, common "
           f"1.0 in {other}/1")
    nothing(w, "two judge versions, --all", w.all, why)
    refused(w, "two judge versions, table --noise", w.noise(), why)
    refused(w, "two judge versions, table", w.table(), why)


def test_arguments(tmp):
    w = Noise(tmp)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    takes = "--all builds every item in the three arms: it does not take {}"
    for name, extra, what in (
            ("item", ("IT-1",), "an item"),
            ("--config", ("--config", SOLO), "--config"),
            ("--no-redo", ("--no-redo",), "--no-redo"),
            ("the three", ("IT-1", "--config", SOLO, "--no-redo"),
             "an item, --config, --no-redo")):
        nothing(w, f"--all with {name}", lambda: w.all(*extra),
                takes.format(what))
    for name, args in (("no item", ("--config", SOLO)), ("no --config", ("IT-1",)),
                       ("neither", ())):
        nothing(w, f"without --all, {name}",
                lambda: w.cli("rebuild", *args, "--run", "r1"),
                "give an item and --config, or --all")
    p = w.cli("rebuild", "--help")
    check("rebuild --help says what --all does",
          "--all build every item of the list in the three arms, after the noise "
          "step" in " ".join(p.stdout.split()), p.stdout)
    p = w.cli("table", "--help")
    check("table --help says what --noise does",
          "--noise print the noise step that holds `rebuild --all` back"
          in " ".join(p.stdout.split()), p.stdout)


def test_no_option_skips_the_refusal(tmp):
    w = Noise(tmp)
    w.pairs(DIFFER, AGREE, DIFFER, AGREE, AGREE)
    nothing(w, "2 of 5 differ, --timeout", lambda: w.all("--timeout", "60"),
            REVIEW.format(2))
    text = w.cli("rebuild", "--help").stdout
    options = [name for line in text.splitlines() if line.startswith("  -")
               for name in re.findall(r"--?[a-z][a-z-]*",
                                      line.strip().split("  ")[0])]
    equal("the options of rebuild", sorted(options),
          sorted(["-h", "--help", "--run", "--config", "--all", "--timeout",
                  "--no-redo"]))


NO_TRANSCRIPT = ("none of the original transcripts of the list of run 'r1' is on "
                 "disk: it looks like the wrong CLAUDE_CONFIG_DIR")


def test_wrong_config_dir(tmp):
    """`historical` reads the original transcripts: with none of them in sight the
    batch would discard every item of the list."""
    w = Noise(tmp)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    empty = w.root / "other-config"
    empty.mkdir()
    nothing(w, "wrong CLAUDE_CONFIG_DIR",
            lambda: w.all(env={**w.env(), "CLAUDE_CONFIG_DIR": str(empty)}),
            NO_TRANSCRIPT)
    p = w.all()
    equal("the right CLAUDE_CONFIG_DIR: works " + p.stderr,
          (p.returncode, p.stdout.splitlines()[-1:]), (0, [all_built(5)]))


def test_last_transcript_pruned(tmp):
    """The whole list is asked about, not only what is left: an item whose
    transcript is gone is discarded, it does not hold the batch."""
    w = Noise(tmp, count=6)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    for item in w.items[:5]:
        w.record_hand(item, None, config="historical")
    w.transcript("IT-6").unlink()
    p = w.all()
    equal("only the last item lacks its transcript " + p.stderr,
          (p.returncode, p.stdout.splitlines()[-1:]), (0, [all_built(6, 1)]))


def test_no_historical_left(tmp):
    """With nothing historical to build, the transcripts are not asked about."""
    w = Noise(tmp)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    for item in w.items:
        w.record_hand(item, None, config="historical")
        w.transcript(item).unlink()
    p = w.all()
    equal("no historical left: not asked " + p.stderr,
          (p.returncode, p.stdout.splitlines()[-1:], w.builds_made()),
          (0, [all_built(5)], 5))


def test_preconditions(tmp):
    """A bad item of the end of the list costs nothing."""
    w = Noise(tmp, count=6)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    repo = w.repo.resolve()
    w.freeze_items(IT_6={"base_commit": "f" * 40})
    nothing(w, "bad base_commit of the last item", w.all,
            f"bad base_commit '{'f' * 40}' in {w.repo}")
    w.freeze_items(IT_6={"repo": str(w.root / "nowhere")})
    nothing(w, "no repo", w.all, f"not a git repository: {w.root / 'nowhere'}")
    w.freeze_items(IT_6={"first_pass_commit": "e" * 40})
    nothing(w, "bad first_pass_commit of the last item", w.all,
            f"bad first_pass_commit '{'e' * 40}' in {w.repo}")
    w.freeze_items(IT_6={"id": "IT-5"})
    nothing(w, "an item twice in the list", w.all,
            f"the item 'IT-5' is in the list of run 'r1' more than once: {w.repo}, "
            f"{w.repo}")
    w.freeze_items()
    good = (w.configs / "no-cepa.yaml").read_text()
    (w.configs / "no-cepa.yaml").write_text("- a list\n")
    nothing(w, "a configuration that cannot be used", w.all,
            f"the configuration {w.configs.resolve() / 'no-cepa.yaml'} is not a "
            "mapping")
    (w.configs / "no-cepa.yaml").write_text(
        good.replace(sys.executable, "no-such-program"))
    nothing(w, "a program that is not there", w.all,
            "'no-such-program' is not on the PATH")
    (w.configs / "no-cepa.yaml").write_text(good)

    # Only what is to be built is asked about.
    for item in w.items:
        for arm in ARMS:
            if arm != SOLO or item == "IT-6":
                w.record_hand(item, None, config=arm)
    (w.configs / "no-cepa.yaml").unlink()
    w.freeze_items(IT_6={"first_pass_commit": "e" * 40})
    said("everything built: nothing is asked about", w.all(), 0, all_built(6))


def test_skips_what_is_built(tmp):
    """A valid build is never paid again, judged or not; an invalid one waiting
    for its redo is redone."""
    w = Noise(tmp, count=6)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    w.record_hand("IT-1", None, config="historical")
    w.record_hand("IT-2", None, config="no-cepa")
    w.next_builds({"rc": 3})
    p = w.rebuild("--no-redo", item="IT-3", config="no-cepa")
    assert p.returncode == 1, p.stdout + p.stderr
    pending = w.ids()[-1]
    start = len(w.ids())
    p = w.all()
    equal("what is left, in order " + p.stderr, (p.returncode, w.made_by_all(start)),
          (0, [("IT-1", "no-cepa"), ("IT-2", "historical"),
               ("IT-3", "historical"), ("IT-3", "no-cepa"),
               ("IT-4", "historical"), ("IT-4", "no-cepa"),
               ("IT-5", "historical"), ("IT-5", "no-cepa"),
               ("IT-6", "historical"), ("IT-6", SOLO), ("IT-6", "no-cepa")]))
    equal("the pending redo is taken",
          w.record_of(w.ids()[start + 3])["redo_of"], pending)


def test_usage_limit_stops(tmp):
    w = Noise(tmp, count=6)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    start = len(w.ids())
    w.next_builds(limit(w, "event"))
    p = w.all()
    old, cut = w.ids()[start:]
    reasons = ["the session exited with code 1", "the result event says `is_error`",
               "no token usage in the result event", LIMIT]
    said("usage limit: the batch stops", p, 1,
         w.report(old), w.report(cut, "INVALID"), *(f"  - {r}" for r in reasons),
         "not redone now (usage limit): the next `bench rebuild` of item IT-1 "
         "with this configuration is the redo, and the last try",
         stopped("IT-1"))
    equal("usage limit: one session, nothing discarded", w.builds_made(), 1)
    w.next_builds()
    p = w.all()
    equal("usage limit: the next call goes on from there " + p.stderr,
          (p.returncode, w.made_by_all(start + 2)[:2],
           w.record_of(w.ids()[start + 2])["redo_of"],
           p.stdout.split("\n")[-2]),
          (0, [("IT-1", "no-cepa"), ("IT-2", "historical")], cut, all_built(6)))


def test_invalid_twice_stops(tmp):
    w = Noise(tmp, count=6)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    start = len(w.ids())
    w.next_builds({"rc": 3}, {"rc": 3})
    p = w.all()
    old, one, two = w.ids()[start:]
    said("invalid twice: discarded, and the batch stops", p, 1,
         w.report(old), w.report(one, "INVALID"), f"  - {EXIT}",
         w.report(two, "INVALID"), f"  - {EXIT}",
         "item IT-1 is discarded: a construction of it was invalid twice, it "
         "leaves every arm",
         stopped("IT-1"))
    equal("invalid twice: two sessions", w.builds_made(), 2)
    w.next_builds()
    p = w.all()
    equal("invalid twice: the next call goes on " + p.stderr,
          (p.returncode, w.made_by_all(start + 3)[0], p.stdout.split("\n")[-2]),
          (0, ("IT-2", "historical"), all_built(6, 1)))


def test_historical_invalid_goes_on(tmp):
    """It launches no session: its discard says nothing of the environment."""
    w = Noise(tmp, count=7)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    w.transcript("IT-6").unlink()
    p = w.all()
    equal("historical invalid: the batch goes on " + p.stderr,
          (p.returncode, p.stdout.split("\n")[-2],
           [arm for item, arm in w.made_by_all(10) if item == "IT-6"],
           [arm for item, arm in w.made_by_all(10) if item == "IT-7"]),
          (0, all_built(7, 1), ["historical", "historical"], list(ARMS)))


def test_interrupted(tmp):
    """The signals are armed again for each build of the batch."""
    interrupted = f"bench: interrupted by signal {int(signal.SIGTERM)}\n"

    w = Noise(tmp)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    mark = Path(f"{w.capture}.1.child")
    w.next_builds({}, {"sleep": 10})
    proc, out, err = terminate_when(mark, w.all_argv(), w.env())
    equal("SIGTERM in the second session", (proc.returncode, err),
          (128 + signal.SIGTERM, interrupted))
    check("SIGTERM in the second session: it is dead",
          mark.is_file() and dies(int(mark.read_text())))

    # A historical build after a session, whose cleanup ignored the signals.
    w = Noise(tmp)
    w.pairs(AGREE, AGREE, AGREE, AGREE, AGREE)
    armed, mark = w.root / "armed", w.root / "mark"
    git_of_the_test = w.bin / "git"
    git_of_the_test.write_text(
        f'#!/bin/sh\ncase "$*" in *"--verify {w.first}^"*)\n'
        f'if [ -f "{armed}" ]; then echo $$ > "{mark}"; exec sleep 10; fi ;;\n'
        f'esac\nexec "{REAL_GIT}" "$@"\n')
    git_of_the_test.chmod(0o755)
    w.next_builds({"shell": [*w.scenario["shell"], f"touch '{armed}'"]})
    proc, out, err = terminate_when(mark, w.all_argv(), w.env())
    equal("SIGTERM in a historical build after a session", (proc.returncode, err),
          (128 + signal.SIGTERM, interrupted))
    armed.unlink()
    git_of_the_test.unlink()
    p = w.all()
    equal("SIGTERM in a historical build: the next call goes on " + p.stderr,
          (p.returncode, p.stdout.split("\n")[-2]), (0, all_built(5)))


def main():
    tests = [v for k, v in globals().items() if k.startswith("test_")]
    if sys.argv[1:]:
        tests = [t for t in tests if t.__name__ in sys.argv[1:]]
    tmp = tempfile.mkdtemp(prefix="bench-noise-")
    try:
        with ThreadPoolExecutor(6) as pool:
            for test, done in [(t, pool.submit(t, tmp)) for t in tests]:
                try:
                    done.result()
                except Exception as e:
                    check(f"{test.__name__} ran", False, f"{type(e).__name__}: {e}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall passed")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
