#!/usr/bin/env python3
"""`tests/eval/bench table --blind-read` writes 12 anonymous first-pass diffs and
a form, and `--blind-answers` adds the answers up per arm, outside the decision
(CS-10 of docs/spec/bancada-de-medicao.md), offline, over records written by
hand and a toy client repo.

    python3 tests/test_bench_blind_read.py
"""

import hashlib
import json
import os
import random
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from test_bench_rebuild import BENCH, FAILURES, REPO, check, equal, git
from test_bench_table import A, B, C, N, Y, Run, discard

ARMS = (A, B, C)
MARKS = {A: "x", B: "y", C: "z"}
NAMED = "a name of an arm or configuration is in its item text or in one of its diffs"


def commit(repo, files):
    for name, text in files.items():
        path = repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "c", "--allow-empty")
    return git(repo, "rev-parse", "HEAD")


class Client(Run):
    """A run over a toy repo: each item of each arm has its own commit on the
    base, which `heads` replaces with files of the caller's."""

    def __init__(self, tmp, items=4, heads=None, texts=None, skip=()):
        repo = Path(tempfile.mkdtemp(dir=tmp))
        git(repo, "init", "-q", "-b", "main")
        # A user's autocrlf would change what is committed.
        git(repo, "config", "core.autocrlf", "false")
        super().__init__(tmp, items, repo=repo)
        self.base = commit(repo, {"code.py": "a\n\nb\n"})
        self.texts = {i: f"Do {i}" for i in self.items}
        self.texts.update(texts or {})
        self.relist()
        self.ids = {}
        for item in self.items:
            for arm in ARMS:
                if (item, arm) in skip:
                    continue
                files = (heads or {}).get(
                    (item, arm), {"code.py": f"a\n\n{item} {MARKS[arm]}\n"})
                self.add(item, arm, files)

    def add(self, item, arm, files, **record):
        git(self.repo, "checkout", "-q", "--detach", self.base)
        head = commit(self.repo, files)
        told = {"repo": str(self.repo), "base_commit": self.base,
                "head_commit": head, **record}
        self.ids[item, arm] = self.build(item, arm, **told)

    def relist(self):
        data = json.dumps({"run": "r1", "items": [
            {"id": i, "repo": str(self.repo), "item_text": self.texts[i]}
            for i in self.items]}).encode()
        (self.dir / "list.json").write_bytes(data)
        (self.dir / "list.sha256").write_text(hashlib.sha256(data).hexdigest())

    def bench(self, *args, env=None):
        return subprocess.run(
            [sys.executable, str(BENCH), "table", "--run", "r1", *map(str, args)],
            env={**os.environ, "CEPA_BENCH_HOME": str(self.root),
                 "CEPA_TELEMETRY_DIR": str(self.root / "telemetry"), **(env or {})},
            capture_output=True, text=True, timeout=90)

    def draw(self, *args, folder=None, env=None):
        """(the folder, the key, the process) of a draw that must work."""
        folder = folder or Path(tempfile.mkdtemp(dir=self.root)) / "out"
        p = self.bench("--blind-read", folder, *args, env=env)
        assert p.returncode == 0 and not p.stderr, p.stdout + p.stderr
        return folder, json.loads(self.key.read_text()), p

    @property
    def key(self):
        return self.dir / "blind-read.json"


def expected_order(eligible, seed):
    rng = random.Random(seed)
    slots = [(item, arm) for item in rng.sample(eligible, 4) for arm in ARMS]
    rng.shuffle(slots)
    return slots


def order(key):
    return [(key["diffs"][str(n)]["item"], key["diffs"][str(n)]["arm"])
            for n in range(1, 13)]


def names_of(folder):
    return sorted(p.name for p in folder.iterdir())


TWELVE = sorted(["form.md", *(f"{n}.diff" for n in range(1, 13))])


def test_draw(tmp):
    r = Client(tmp, 6)
    folder, key, p = r.draw("--seed", "7")
    equal("draw: the files", names_of(folder), TWELVE)
    equal("draw: the key is outside the folder, with the seed",
          (key["seed"], r.key.parent == folder), (7, False))
    equal("draw: the items and the order of the seed over the list",
          order(key), expected_order(r.items, 7))
    equal("draw: 4 per arm, the same items in every arm",
          [sorted(i for i, a in order(key) if a == arm) for arm in ARMS],
          [sorted({i for i, _ in order(key)})] * 3)
    for n, (item, arm) in enumerate(order(key), 1):
        equal(f"draw: build of {n}", key["diffs"][str(n)],
              {"arm": arm, "build": r.ids[item, arm], "item": item})
        check(f"draw: diff {n} is of {item} {arm}",
              f"+{item} {MARKS[arm]}\n" in (folder / f"{n}.diff").read_text(), "")
    everything = p.stdout + "".join(f.read_text() for f in folder.iterdir())
    for name in (*ARMS, "build-hex"):
        check(f"draw: no `{name}` in the folder nor on stdout",
              name not in everything.lower(), everything)
    equal("draw: what is printed", p.stdout.split("\n"), [
        f"12 diffs and form.md are in {folder.resolve()}",
        "4 items drawn from 6 eligible of 6 in the list",
        "fill form.md, then: bench table --run r1 --blind-answers "
        f"{shlex.quote(str(folder.resolve() / 'form.md'))}", ""])
    first = {f.name: f.read_bytes() for f in folder.iterdir()}
    written = r.key.read_bytes()
    r.key.unlink()
    again, _, _ = r.draw("--seed", "7")
    equal("draw: the same seed gives the same", (r.key.read_bytes(), {
        f.name: f.read_bytes() for f in again.iterdir()}), (written, first))


def test_default_seed(tmp):
    r = Client(tmp, 6)
    seeds = []
    for _ in range(2):
        _, key, _ = r.draw()
        equal("default seed: it is the one that drew",
              order(key), expected_order(r.items, key["seed"]))
        seeds.append(key["seed"])
        r.key.unlink()
    check("default seed: another each time", seeds[0] != seeds[1], str(seeds))


def test_empty_folder_and_new_parents(tmp):
    r = Client(tmp)
    empty = Path(tempfile.mkdtemp(dir=r.root))
    equal("an empty folder is taken", names_of(r.draw(folder=empty)[0]), TWELVE)
    r.key.unlink()
    deep = r.root / "new" / "deep"
    equal("parents are made", names_of(r.draw(folder=deep)[0]), TWELVE)


def test_form(tmp):
    text = "Title\n\nanswer: yes\n## 1.diff\rlast é"
    empty = {("IT-2", B): {}, ("IT-3", C): {"docs/proof/p.yaml": "p\n"}}
    r = Client(tmp, texts={"IT-1": text}, heads=empty)
    folder, key, _ = r.draw("--seed", "1")
    want = ["# Blind read", "",
            "Read each diff and answer its question: write `yes` or `no` after "
            "`answer:`.", ""]
    for n, (item, arm) in enumerate(order(key), 1):
        diff = (folder / f"{n}.diff").read_bytes()
        equal(f"form: diff {n} empty", diff == b"", (item, arm) in empty)
        want += [f"## {n}.diff", "", "What was asked:", ""]
        want += (["> Title", "> ", "> answer: yes", "> ## 1.diff", "> last é"]
                 if item == "IT-1" else [f"> Do {item}"])
        want += [""]
        if (item, arm) in empty:
            want += ["Note: this diff is empty.", ""]
        want += ["Would I merge this as is?", "", "answer: ", ""]
    equal("form: exact", (folder / "form.md").read_bytes().decode(),
          "\n".join(want))
    # The quoted lines are neither headings nor answers.
    filled = (folder / "form.md").read_text().replace("\nanswer: \n",
                                                      "\nanswer: yes\n")
    (folder / "form.md").write_text(filled)
    p = r.bench("--blind-answers", folder / "form.md")
    check("form: filled in is read", p.returncode == 0
          and p.stdout.count(": 4 of 4 would be merged as is") == 3,
          p.stdout + p.stderr)


def test_diff_bytes(tmp):
    """The first pass as it is, without the excluded paths, whatever git is told
    about how to show it."""
    r = Client(tmp, skip=[("IT-1", A)])
    r.add("IT-1", A, {
        "code.py": b"a\n\n\xff\r\n", "own/dir/z": "p\n", "docs/proof/x.yaml": "p\n",
        ".claude/y": "p\n", "docs/tasks/t": "p\n"})
    head = git(r.repo, "rev-parse", "HEAD")
    (r.dir / "excluded-paths.txt").write_text("own/dir\ndocs/tasks\n")

    def blob(commit_):
        return git(r.repo, "rev-parse", f"{commit_}:code.py")

    want = (b"diff --git a/code.py b/code.py\n"
            + f"index {blob(r.base)}..{blob(head)} 100644\n".encode()
            + b"--- a/code.py\n+++ b/code.py\n@@ -1,3 +1,3 @@\n a\n \n-b\n"
            + b"+\xff\r\n")

    evil = r.root / "evil"
    evil.mkdir()
    (evil / "ext.sh").write_text("#!/bin/sh\necho HIJACKED\n")
    (evil / "ext.sh").chmod(0o755)
    (evil / "attrs").write_text("*.py binary\n")
    settings = "".join(f"[{section}]\n\t{line}\n" for section, line in (
        ("diff", f"external = {evil / 'ext.sh'}"), ("diff", "noprefix = true"),
        ("diff", "mnemonicPrefix = true"), ("diff", "renames = copies"),
        ("diff", "suppressBlankEmpty = true"), ("diff", "context = 0"),
        ("color", "ui = always"), ("color", "diff = always"),
        ('diff "evil"', f"textconv = {evil / 'ext.sh'}")))
    (evil / "gitconfig").write_text(settings)
    with open(r.repo / ".git" / "config", "a") as config:
        config.write(settings + f"[core]\n\tattributesFile = {evil / 'attrs'}\n")
    (r.repo / ".git" / "info").mkdir(exist_ok=True)
    (r.repo / ".git" / "info" / "attributes").write_text("*.py diff=evil\n")
    (r.repo / ".gitattributes").write_text("*.py -diff\n")
    xdg = evil / "xdg" / "git"
    xdg.mkdir(parents=True)
    (xdg / "attributes").write_text("*.py binary\n")
    (xdg / "config").write_text(settings)
    home = evil / "home"
    home.mkdir()
    (home / ".gitconfig").write_text(settings)
    for name, env in (
            ("the repo, HOME and XDG", {"HOME": str(home),
                                        "XDG_CONFIG_HOME": str(evil / "xdg")}),
            ("the environment", {
                "GIT_CONFIG_GLOBAL": str(evil / "gitconfig"),
                "GIT_CONFIG_SYSTEM": str(evil / "gitconfig"),
                "GIT_CONFIG_PARAMETERS": "'diff.noprefix'='true'",
                "GIT_DIFF_OPTS": "--unified=0",
                "GIT_EXTERNAL_DIFF": str(evil / "ext.sh"),
                "GIT_ATTR_SOURCE": "HEAD", "GIT_DIR": str(evil)})):
        folder, key, _ = r.draw(env=env)
        n = order(key).index(("IT-1", A)) + 1
        equal(f"diff bytes, hostile {name}", (folder / f"{n}.diff").read_bytes(),
              want)
        r.key.unlink()


def test_git_told_around_the_command(tmp):
    """What the command sets aside on its own, told by a `git` first in PATH:
    a system config, and a template for the repo it makes."""
    r = Client(tmp)
    folder, _, _ = r.draw("--seed", "2")
    plain = {f.name: f.read_bytes() for f in folder.glob("*.diff")}
    r.key.unlink()
    told = r.root / "told"
    (told / "bin").mkdir(parents=True)
    (told / "template" / "info").mkdir(parents=True)
    (told / "template" / "info" / "attributes").write_text("*.py binary\n")
    (told / "gitconfig").write_text("[diff]\n\tsuppressBlankEmpty = true\n")
    log = told / "attr-nosystem"
    shim = told / "bin" / "git"
    shim.write_text(f"""#!/bin/sh
export GIT_CONFIG_SYSTEM={shlex.quote(str(told / 'gitconfig'))}
[ -n "$GIT_TEMPLATE_DIR" ] || export GIT_TEMPLATE_DIR={shlex.quote(str(told / 'template'))}
for a in "$@"; do
    [ "$a" = diff-tree ] && echo "${{GIT_ATTR_NOSYSTEM-unset}}" >> {shlex.quote(str(log))}
done
exec {shlex.quote(shutil.which('git'))} "$@"
""")
    shim.chmod(0o755)
    path = f"{shim.parent}{os.pathsep}{os.environ['PATH']}"
    folder, _, _ = r.draw("--seed", "2", env={"PATH": path})
    got = {f.name: f.read_bytes() for f in folder.glob("*.diff")}
    equal("git told: the same diffs", got, plain)
    check("git told: the blank context line keeps its space",
          len(got) == 12 and all(b"\n \n" in d for d in got.values()), str(got))
    equal("git told: no system attributes in any diff-tree",
          log.read_text().split(), ["1"] * 12)


def test_excluded_path_is_a_name(tmp):
    """An excluded path is not a pattern."""
    r = Client(tmp, skip=[("IT-1", A)])
    r.add("IT-1", A, {"own/x": "p\n"})
    (r.dir / "excluded-paths.txt").write_text("own*\n")
    folder, key, _ = r.draw()
    diff = (folder / f"{order(key).index(('IT-1', A)) + 1}.diff").read_bytes()
    check("excluded `own*`: own/x is in the diff", b"+++ b/own/x\n" in diff,
          str(diff))


def test_odd_records(tmp):
    r = Client(tmp, 6, texts={"IT-6": None}, skip=[("IT-5", A)])
    r.add("IT-5", A, {"k.py": "1\n"}, head_commit=f"--output={r.root / 'pwned'}")
    # A configuration that is no name, and an empty one.
    with open(r.dir / "key.jsonl", "a") as key:
        for config in (5, ""):
            key.write(json.dumps({"id": "odd", "config": config}) + "\n")
    _, key, p = r.draw("--seed", "3")
    equal("odd records: the others are drawn", order(key),
          expected_order(["IT-1", "IT-2", "IT-3", "IT-4"], 3))
    for said in ("item IT-5 left out: the diff of historical cannot be obtained",
                 "item IT-6 left out: no item text"):
        check(f"odd records: {said}", said in p.stdout.split("\n"), p.stdout)
    check("odd records: a head is not an option", not (r.root / "pwned").exists())


def test_folder_with_a_space(tmp):
    r = Client(tmp)
    folder, _, p = r.draw(folder=r.root / "my out")
    want = shlex.quote(str(folder.resolve() / "form.md"))
    check("a space: the printed command is quoted",
          p.stdout.endswith(f"--blind-answers {want}\n"), p.stdout)


def refused(name, r, folder, *said, args=("--seed", "1")):
    """Exit 2, what it says, and nothing written: not in the folder, not a key."""
    def state():
        key = r.key.read_bytes() if r.key.is_file() else None
        if folder.is_dir():
            return key, sorted((p.name, p.is_file() and p.read_bytes())
                               for p in folder.iterdir())
        return key, folder.read_bytes() if folder.is_file() else None

    before = state()
    p = r.bench("--blind-read", folder, *args)
    equal(f"{name}: exit 2, silent stdout", (p.returncode, p.stdout), (2, ""))
    for text in said:
        check(f"{name}: says {text}", p.stderr.startswith("bench: refused: ")
              and text in p.stderr, p.stderr)
    equal(f"{name}: nothing written", state(), before)


def test_refusals(tmp):
    r = Client(tmp)
    r.draw()
    refused("key there", r, r.root / "second",
            f"{r.key} already exists", "a second draw would orphan the first form",
            "remove it to draw again")
    r.key.unlink()
    r.key.symlink_to(r.root / "nowhere")
    refused("key a dangling link", r, r.root / "second", "already exists")
    r.key.unlink()
    full = r.root / "full"
    full.mkdir()
    (full / "mine").write_text("m")
    refused("folder not empty", r, full, f"{full} is not empty")
    refused("folder is a file", r, full / "mine", "is not a folder")
    # The write fails after every check: no key without its folder.
    p = r.bench("--blind-read", full / "mine" / "sub")
    equal("a folder that cannot be made: exit 2, no key",
          (p.returncode, p.stdout, r.key.exists()), (2, "", False))
    link = r.root / "dangling"
    link.symlink_to(r.root / "not-there")
    refused("folder a dangling link", r, link, "is not a folder")
    inside = "the key would be inside"
    refused("the run directory", r, r.dir, inside)
    refused("the bench home", r, r.root, inside)
    (r.root / "to-run").symlink_to(r.dir)
    refused("a link to the run directory", r, r.root / "to-run", inside)
    (r.root / "real").mkdir()
    r.dir.rename(r.root / "real" / "r1")
    r.dir.symlink_to(r.root / "real" / "r1")
    refused("the run directory behind a link", r, r.root / "real", inside)
    checkout = "inside this Cepa checkout"
    new = REPO / "tests" / f"blind-{r.root.name}"
    (r.root / "to-cepa").symlink_to(REPO / "tests")
    try:
        refused("in the checkout", r, new, checkout)
        refused("through a link", r, r.root / "to-cepa" / new.name, checkout)
        refused("the checkout itself", r, REPO, checkout)
        # Only a file system that ignores case has this other spelling.
        other = REPO.parent / REPO.name.swapcase() / "tests"
        if other.is_dir():
            refused("spelled in another case", r, other / new.name, checkout)
    finally:
        shutil.rmtree(new, ignore_errors=True)


def test_repo_wrong_versions(tmp):
    r = Client(tmp)
    r.write(f"judgments/{r.ids['IT-1', A]}/1/judgment.json", {
        "valid": True, "verdict": Y, "attempt": 1,
        "build_head_commit": "0" * 40,
        "plugins": [{"name": "common", "version": "8"}]})
    refused("mixed judge versions", r, r.root / "out",
            "different versions of the judge")
    p = r.bench("--blind-answers", r.root / "none")
    check("mixed judge versions: the answers too", p.returncode == 2
          and "different versions of the judge" in p.stderr, p.stderr)


def test_eligibility(tmp):
    items = 18
    heads = {("IT-7", B): {"n.txt": "see No-CEPA here\n"},
             ("IT-8", C): {"Historical.py": "1\n"},
             ("IT-9", A): {"n.txt": "BUILD-SOLO\n"},
             ("IT-10", A): {"n.txt": "Build-Hex\n"},
             ("IT-11", B): {"n.txt": "the toy one\n"},
             # Not in what the judge sees: the item stays.
             ("IT-4", A): {"docs/proof/x.yaml": "build-solo\n", "k.py": "1\n"}}
    r = Client(tmp, items, heads=heads, texts={"IT-12": "Beat the HISTORICAL one"},
               skip=[("IT-6", C), ("IT-14", A), ("IT-15", A), ("IT-16", A),
                     ("IT-17", A), ("IT-18", A)])
    # A configuration that is only in the key: no record of it at all.
    with open(r.dir / "key.jsonl", "a") as key:
        key.write(json.dumps({"id": "lost", "config": "Toy"}) + "\n")
    discard(r, "IT-5", C)
    r.add("IT-6", C, {"k.py": "1\n"}, verdict=None)
    r.add("IT-14", A, {"k.py": "1\n"}, repo=str(r.root / "gone"))
    r.add("IT-15", A, {"k.py": "1\n"}, head_commit="f" * 40)
    r.add("IT-16", A, {"k.py": "1\n"}, base_commit=f"--output={r.root / 'pwned'}")
    r.add("IT-17", A, {"k.py": "1\n"}, base_commit=None)
    r.texts["IT-13"] = " "
    r.relist()
    folder, key, p = r.draw("--seed", "3")
    good = ["IT-1", "IT-2", "IT-3", "IT-4"]
    equal("eligibility: only the good ones", order(key), expected_order(good, 3))
    gone = "the diff of historical cannot be obtained"
    equal("eligibility: each one left out, and why", p.stdout.split("\n")[:-4], [
        f"item {item} left out: {why}" for item, why in (
            ("IT-5", "discarded"), ("IT-6", "no-cepa lacks the judgment"),
            ("IT-7", NAMED), ("IT-8", NAMED), ("IT-9", NAMED), ("IT-10", NAMED),
            ("IT-11", NAMED), ("IT-12", NAMED), ("IT-13", "no item text"),
            ("IT-14", gone), ("IT-15", gone), ("IT-16", gone), ("IT-17", gone),
            ("IT-18", "historical lacks the build"))])
    check("eligibility: how many", "4 items drawn from 4 eligible of 18 in the list"
          in p.stdout, p.stdout)
    check("eligibility: a record is not an option", not (r.root / "pwned").exists())


def test_too_few(tmp):
    r = Client(tmp, 5, heads={("IT-2", B): {"n.txt": "no-cepa\n"}},
               skip=[("IT-4", A)])
    refused("too few", r, r.root / "out",
            "only 3 eligible item(s), a draw takes 4",
            f"item IT-2 left out: {NAMED}; item IT-4 left out: historical lacks "
            "the build")
    empty = Client(tmp, 1, skip=[("IT-1", arm) for arm in ARMS])
    refused("nothing built", empty, empty.root / "out", "only 0 eligible item(s)")


def answered(tmp):
    """A run with its key, and its answers: A 3, B 2, C 1 of 4 yes."""
    r = Client(tmp)
    _, key, _ = r.draw("--seed", "5")
    left = {A: 3, B: 2, C: 1}
    said = []
    for _, arm in order(key):
        said.append(left[arm] > 0)
        left[arm] -= 1
    return r, said


def form(said, words=("yes", "no")):
    return "".join(f"## {n}.diff\n\n> x\n\nanswer: {words[not yes]}\n\n"
                   for n, yes in enumerate(said, 1))


BLOCK = ("blind read, outside the decision rule:\n"
         "  historical: 3 of 4 would be merged as is\n"
         "  build-solo: 2 of 4 would be merged as is\n"
         "  no-cepa: 1 of 4 would be merged as is\n")


def test_answers(tmp):
    r, said = answered(tmp)
    plain = r.table()
    check("answers: a decision to keep", "decision (" in plain, plain)
    path = r.root / "filled.md"

    def read(name, data):
        path.write_bytes(data)
        p = r.bench("--blind-answers", path)
        equal(f"answers {name}: the table as it was, then the block",
              (p.returncode, p.stdout, p.stderr), (0, plain + BLOCK, ""))

    for words in (("yes", "no"), ("y", "n"), ("sim", "não"), ("SIM", "NAO"),
                  ("S", "N"), ("  Yes  ", "\tNÃO "), ("yes \t", "No")):
        read(f"{words!r}", form(said, words).encode())
    read("spaces around a heading",
         form(said).replace("## 1.diff\n", "  ## 1.diff  \n").encode())
    read("spaces around `answer` and the colon",
         form(said).replace("\nanswer: ", "\n  answer : ").encode())
    read("CRLF and BOM", form(said).replace("\n", "\r\n").encode("utf-8-sig"))
    read("in another order", "".join(reversed(
        ["## " + part for part in form(said).split("## ")[1:]])).encode())


def test_bad_answers(tmp):
    r, said = answered(tmp)
    good = form(said)
    path = r.root / "filled.md"

    def bad(name, text, *problems):
        if text is not None:
            path.write_bytes(text if isinstance(text, bytes) else text.encode())
        p = r.bench("--blind-answers", path)
        equal(f"{name}: exit 2, no table", (p.returncode, p.stdout), (2, ""))
        want = f"bench: refused: in {path}: {'; '.join(problems)}\n"
        if problems:
            equal(f"{name}: says all of it", p.stderr, want)
        else:
            check(f"{name}: refused", p.stderr.startswith("bench: refused: "),
                  p.stderr)

    def section(n, body):
        parts = good.split("## ")
        parts[n] = f"{n}.diff\n\n{body}\n"
        return "## ".join(parts)

    bad("no file", None)
    bad("not text", b"\xff\xfe")
    bad("a section missing", good.split("## 12.diff")[0], "12 is missing")
    bad("a section twice", good + "## 3.diff\n\n", "3 is repeated")
    bad("two answers", section(4, "answer: yes\nanswer: no\n"), "4 is repeated")
    bad("unknown number", good + "## 13.diff\n\nanswer: yes\n", "13 is unknown")
    bad("a heading with more after it",
        good.replace("## 3.diff\n", "## 3.diff junk\n"), "2 is repeated",
        "3 is missing")
    bad("number zero", good + "## 0.diff\n\n", "0 is unknown")
    bad("empty answer", section(2, "answer:   \n"), "2 is unanswered")
    bad("no answer line", section(2, ""), "2 is unanswered")
    bad("unreadable", section(5, "answer: yes, but\n"), "5 is unreadable")
    bad("outside a section", "answer: yes\n" + good,
        "an `answer:` line is before the first section")
    text = (section(2, "answer:\n").replace("## 7.diff", "## 99.diff")
            + "## 6.diff\n")
    bad("all at once", text, "2 is unanswered", "6 is repeated", "7 is missing",
        "99 is unknown")


def test_bad_key(tmp):
    r, said = answered(tmp)
    path = r.root / "filled.md"
    path.write_text(form(said))
    good = json.loads(r.key.read_text())
    diffs = good["diffs"]

    def bad(name, data, word):
        if data is None:
            r.key.unlink()
        else:
            r.key.write_text(data if isinstance(data, str) else json.dumps(data))
        p = r.bench("--blind-answers", path)
        equal(f"key {name}: exit 2, no table", (p.returncode, p.stdout), (2, ""))
        check(f"key {name}: says {word}", p.stderr.startswith("bench: refused: ")
              and word in p.stderr, p.stderr)

    word = f"the key {r.key.resolve()} is malformed"
    for name, data in (
            ("not JSON", "{"), ("a list", []), ("no diffs", {"seed": 1}),
            ("diffs a list", {"diffs": list(diffs.values())}),
            ("one short", {"diffs": {k: v for k, v in diffs.items() if k != "12"}}),
            ("one over", {"diffs": {**diffs, "13": diffs["1"]}}),
            ("no arm", {"diffs": {**diffs, "1": {}}}),
            ("an entry not a mapping", {"diffs": {**diffs, "1": "x"}}),
            ("arms uneven", {"diffs": {**diffs, "1": {"arm": next(
                a for a in ARMS if a != diffs["1"]["arm"])}}})):
        bad(name, data, word)
    bad("absent", None, f"there is no key {r.key.resolve()}")


def test_options(tmp):
    r = Client(tmp)
    folder = r.root / "out"
    path = r.root / "f.md"
    for name, args in (
            ("noise and read", ("--noise", "--blind-read", folder)),
            ("noise and answers", ("--noise", "--blind-answers", path)),
            ("read and answers", ("--blind-read", folder, "--blind-answers", path))):
        p = r.bench(*args)
        check(f"{name}: refused", p.returncode == 2 and not p.stdout
              and "not allowed with argument" in p.stderr, p.stderr)
    for name, args in (("alone", ()), ("with noise", ("--noise",)),
                       ("with answers", ("--blind-answers", path))):
        p = r.bench("--seed", "0", *args)
        equal(f"--seed {name}", (p.returncode, p.stdout, p.stderr),
              (2, "", "bench: refused: --seed goes with --blind-read\n"))
    equal("nothing drawn", (folder.exists(), r.key.exists()), (False, False))
    p = subprocess.run([sys.executable, str(BENCH), "table", "--help"],
                       capture_output=True, text=True, timeout=90)
    said = " ".join(p.stdout.split())
    for text in ("write 12 anonymous first-pass diffs and a form in FOLDER",
                 "add the answers of the filled form to the table, outside the "
                 "decision", "seed of the draw of --blind-read"):
        check(f"help: {text}", text in said, said)
    _, key, _ = r.draw("--seed", "0")
    equal("seed 0 is a seed", key["seed"], 0)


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
