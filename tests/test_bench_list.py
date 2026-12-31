#!/usr/bin/env python3
"""`tests/eval/bench list` and the frozen list (CS-2 of
docs/spec/bancada-de-medicao.md), offline, over toy repos with fake records of
`cepa run`.

    python3 tests/test_bench_list.py
"""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BENCH = REPO / "tests" / "eval" / "bench"
sys.path.insert(0, str(REPO / "common" / "_vendor"))
import yaml  # noqa: E402

# No directory with a `claude` in it: a broken `bench` must not reach a real one.
SAFE_PATH = os.pathsep.join(d for d in os.environ["PATH"].split(os.pathsep)
                            if not os.path.exists(os.path.join(d, "claude")))
START = datetime(2026, 12, 1, 8, 0, 0)
FAILURES = []


def check(name, ok, detail=""):
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


class World:
    """A toy repo with one queue, a bench home and a Claude Code config dir.
    The clock moves one hour at each step, so every order is known."""

    def __init__(self, tmp, name, repo="shop", home=None):
        self.root = Path(tmp) / name
        self.repo = self.root / repo
        self.home = home or self.root / "home"
        self.config = Path(tmp) / "config"  # one for every repo, as in real life
        self.queue = self.repo / ".claude" / "queues" / "q"
        self.records = self.queue / "until"
        self.items, self.source, self.hours = [], "typed by hand", 0
        self.records.mkdir(parents=True)
        (self.config / "projects" / "p").mkdir(parents=True, exist_ok=True)
        self.git("init", "-q", "-b", "main")
        (self.repo / ".gitignore").write_text(".claude/\n")
        self.commit("base")

    def now(self):
        self.hours += 1
        return (START + timedelta(hours=self.hours)).isoformat()

    def git(self, *args, at=None, committed=None):
        # The commits are in the timezone of `env`, as the records are.
        env = {**os.environ, "TZ": "America/Sao_Paulo"}
        if at:
            env.update(GIT_AUTHOR_DATE=at, GIT_COMMITTER_DATE=committed or at)
        return subprocess.run(
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", *args],
            cwd=self.repo, env=env, capture_output=True, text=True,
            check=True).stdout.strip()

    def commit(self, message, files=None):
        for path, text in (files or {}).items():
            (self.repo / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / path).write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", message, at=self.now())
        return self.git("rev-parse", "HEAD")

    def event(self, record="2026-12-01-0800", **fields):
        with open(self.records / f"{record}.jsonl", "a") as f:
            f.write(json.dumps({**fields, "quando": self.now()}) + "\n")

    def start(self, ident, session="auto", **fields):
        if session == "auto":
            session = f"sess-{self.root.name}-{ident}"
        if session:
            (self.config / "projects" / "p" / f"{session}.jsonl").touch()
            fields["session_id"] = session
        self.event(evento="item_start", id=ident, head=self.git("rev-parse", "HEAD"),
                   **fields)
        return session

    def end(self, ident, commits=1, **fields):
        self.event(evento="item_end", id=ident, commits=commits, **fields)

    def work(self, ident, text="1"):
        return self.commit(f"work on {ident}", {f"src/{ident}.txt": text})

    def proof(self, ident, head, verdict="unproven"):
        return self.commit(f"proof of {ident}", {
            f"docs/proof/{ident}.yaml": f"verdict: {verdict}\nhead_commit: {head}\n"})

    def queued(self, ident, title="A title", why="because", status="done"):
        self.items.append({"id": ident, "title": title, "why": why,
                           "status": status})

    def accept(self, ident, *criteria):
        path = self.repo / ".claude" / "acceptance" / f"{ident}.yaml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(yaml.safe_dump({"criteria": list(criteria)}))

    def deliver(self, ident, session="auto", criteria=None, **queued):
        """An eligible item, unless the arguments spoil it. Returns
        (base, first pass)."""
        self.queued(ident, **queued)
        self.accept(ident, *([{"text": f"{ident} works", "altitude": "cli"}]
                             if criteria is None else criteria))
        base = self.git("rev-parse", "HEAD")
        self.start(ident, session)
        head = self.work(ident)
        self.proof(ident, head[:9])
        self.end(ident)
        return base, head

    def save(self):
        (self.queue / "queue.yaml").write_text(yaml.safe_dump(
            {"source": self.source, "items": self.items}, allow_unicode=True))

    def bench(self, *args, **env):
        self.save()
        env = {**os.environ, "PATH": SAFE_PATH, "TZ": "America/Sao_Paulo",
               "CEPA_BENCH_HOME": str(self.home),
               "CLAUDE_CONFIG_DIR": str(self.config), **env}
        return subprocess.run([sys.executable, str(BENCH), *args], env=env,
                              capture_output=True, text=True, timeout=60)

    def list(self, *args, run="r1", repos=None, **env):
        return self.bench("list", "--run", run, "--repo",
                          *map(str, repos or [self.repo]), *args, **env)

    @property
    def path(self):
        return self.home / "r1" / "list.json"

    def written(self):
        return json.loads(self.path.read_text()) if self.path.is_file() else {
            "items": [], "refused": []}

    def ids(self):
        return [i["id"] for i in self.written()["items"]]

    def item(self, ident):
        return next((i for i in self.written()["items"] if i["id"] == ident), {})

    def reason(self, ident):
        return next((r["reason"] for r in self.written()["refused"]
                     if r["id"] == ident), None)


def test_declared_red_test(tmp):
    """The red test CS-2 declares: four items, one of them eligible."""
    w = World(tmp, "declared")
    base, head = w.deliver("GOOD", title="Sell by the dozen", why="asked twice")
    w.deliver("NOCRIT", criteria=[])
    w.deliver("NOSESS", session=None)
    w.deliver("UIONLY", criteria=[{"text": "a button", "altitude": "ui"},
                                  {"text": "a label", "altitude": " UI "}])
    before = w.git("status", "--porcelain"), w.git("for-each-ref")
    p = w.list()
    check("list: exit 0", p.returncode == 0, p.stdout + p.stderr)
    data = w.written()
    check("list: the eligible item, whole", data["items"] == [{
        "id": "GOOD", "repo": str(w.repo.resolve()), "queue": "q",
        "base_commit": base, "first_pass_commit": head,
        "session_id": "sess-declared-GOOD",
        "item_text": "Sell by the dozen\n\nasked twice\n\n"
                     "Acceptance criteria:\n- GOOD works",
        "spec": "", "red_test": "", "from_spec_with_red_test": False}],
        str(data["items"]))
    repo = str(w.repo.resolve())
    check("list: three refusals, newest first, each with its reason",
          data["refused"] == [
              {"id": "UIONLY", "repo": repo, "reason": "UI only"},
              {"id": "NOSESS", "repo": repo,
               "reason": "no session in the run record"},
              {"id": "NOCRIT", "repo": repo, "reason": "no acceptance criteria"}],
          str(data["refused"]))
    check("list: the run and the size asked are in the file",
          (data["run"], data["asked"]) == ("r1", 30))
    check("list: what it prints", p.stdout == (
        "refused UIONLY (shop): UI only\n"
        "refused NOSESS (shop): no session in the run record\n"
        "refused NOCRIT (shop): no acceptance criteria\n"
        f"item GOOD (shop) {base[:12]}..{head[:12]}\n"
        f"1 item(s) of 30 asked, 3 refused, list={w.path.resolve()}\n"), p.stdout)
    check("list: says the list came out short",
          p.stderr == "warning: only 1 of 30: the sign test loses strength\n",
          p.stderr)
    check("list: the repo is only read",
          (w.git("status", "--porcelain"), w.git("for-each-ref")) == before)
    check("list: leaves two files in the run", sorted(
        f.name for f in w.path.parent.iterdir()) == ["list.json", "list.sha256"])

    # A configuration that does not exist: nothing can be launched, and the
    # refusal is the one that comes after the list was accepted.
    rebuild = ("rebuild", "GOOD", "--run", "r1", "--config", "none-such")
    p = w.bench(*rebuild)
    check("rebuild with the list intact: the list is accepted",
          p.returncode == 2
          and p.stderr.startswith("bench: refused: there is no configuration "),
          p.stderr)
    whole = w.path.read_text()
    w.path.write_text(whole.replace("asked twice", "asked once"))
    changed = f"the item list {w.path.resolve()} changed after it was frozen"
    for args in (rebuild, ("judge", "b1", "--run", "r1")):
        p = w.bench(*args)
        check(f"{args[0]} with one line edited: refused, names the list",
              p.returncode == 2 and p.stderr == f"bench: refused: {changed}\n",
              p.stderr)
    w.path.write_text(whole)
    (w.path.parent / "list.sha256").write_bytes(b"\xff\n")
    p = w.bench(*rebuild)
    check("rebuild with a damaged seal: refused as a changed list",
          p.stderr == f"bench: refused: {changed}\n", p.stderr)
    p = w.list()
    check("list again: refused, the frozen one stays",
          p.returncode == 2 and "already exists and is frozen" in p.stderr
          and w.path.read_text() == whole, p.stderr)


def test_no_list(tmp):
    w = World(tmp, "nolist")
    w.deliver("A")
    path = w.path.resolve()
    calls = (("rebuild", "A", "--run", "r1", "--config", "c"),
             ("judge", "b1", "--run", "r1"))
    for args in calls:
        p = w.bench(*args)
        check(f"{args[0]} with no list: refused",
              p.returncode == 2 and f"there is no item list {path}" in p.stderr,
              p.stderr)
        check(f"{args[0]} with a bad run name: refused before any path",
              "invalid run name '../r1'" in w.bench(
                  *["../r1" if a == "r1" else a for a in args]).stderr)
    p = w.list(run="../r1")
    check("list with a bad run name: refused, nothing written",
          p.returncode == 2 and "invalid run name '../r1'" in p.stderr
          and not w.home.exists() and not (w.root / "r1").exists(), p.stderr)
    w.list()
    (path.parent / "list.sha256").unlink()
    for args in calls:
        p = w.bench(*args)
        check(f"{args[0]} with a list never frozen: refused",
              p.returncode == 2 and "was never frozen" in p.stderr, p.stderr)


def test_default_home(tmp):
    w = World(tmp, "defaults")
    w.deliver("A", session="sess-default-home")
    (w.root / ".claude" / "projects" / "p").mkdir(parents=True)
    (w.root / ".claude" / "projects" / "p" / "sess-default-home.jsonl").touch()
    p = w.list(HOME=str(w.root), CEPA_BENCH_HOME="", CLAUDE_CONFIG_DIR="")
    check("defaults: the list and the transcripts are under ~/.claude",
          p.returncode == 0
          and (w.root / ".claude" / "cepa-bench" / "r1" / "list.json").is_file(),
          p.stdout + p.stderr)


def test_order_and_size(tmp):
    """Newest first across repos, and it stops at N."""
    a = World(tmp, "order-a", repo="one")
    b = World(tmp, "order-b", repo="two", home=a.home)
    a.deliver("A1")
    b.hours = a.hours
    b.deliver("B1")
    b.deliver("BAD", criteria=[])
    a.hours = b.hours
    a.deliver("A2")
    b.save()
    # A worktree of the repo and the repo itself, given twice, are one repo.
    tree = a.root / "tree"
    a.git("worktree", "add", "-q", "--detach", str(tree))
    p = a.list("--n", "2", "--repo", str(a.repo), repos=[tree, b.repo])
    check("order: the newest of the two repos, up to N", a.ids() == ["A2", "B1"],
          p.stdout + p.stderr)
    check("order: only what was looked at is refused",
          [r["id"] for r in a.written()["refused"]] == ["BAD"])
    check("order: N found gives no warning", p.returncode == 0 and not p.stderr,
          p.stderr)
    check("order: the repo is the main clone, not the worktree",
          a.item("A2").get("repo") == str(a.repo.resolve()))
    a.list(run="r3", repos=[tree])
    alone = json.loads((a.home / "r3" / "list.json").read_text())
    check("order: given only a worktree, it reads the main clone",
          [i["id"] for i in alone["items"]] == ["A2", "A1"], str(alone))
    a.hours = b.hours + 9
    a.start("A1", "s-later")
    p = a.list("--n", "9", run="r2", repos=[a.repo, b.repo])
    every = json.loads((a.home / "r2" / "list.json").read_text())
    check("order: all of them, by their newest attempt", [i["id"] for i in every["items"]]
          == ["A1", "A2", "B1"] and "only 3 of 9" in p.stderr, p.stderr)


def test_refused_requests(tmp):
    w = World(tmp, "requests")
    p = w.list()
    check("no record at all: refused, no list",
          p.returncode == 2 and "no eligible item among the 0 recorded" in p.stderr
          and not w.path.exists(), p.stderr)
    w.deliver("A", criteria=[])
    p = w.list()
    check("nothing eligible: refused, no list, the reason is printed",
          p.returncode == 2 and "among the 1 recorded" in p.stderr
          and "refused A (shop): no acceptance criteria" in p.stdout
          and not w.path.parent.exists(), p.stdout + p.stderr)
    plain = w.root / "plain"
    plain.mkdir()
    p = w.list(repos=[w.repo, plain], GIT_CEILING_DIRECTORIES=str(w.root))
    check("not a repo: refused", p.returncode == 2 and p.stderr
          == f"bench: refused: not a git repository: {plain}\n", p.stderr)
    w.deliver("B")
    w.path.parent.mkdir(parents=True)
    w.path.symlink_to("nowhere")
    p = w.list()
    check("a list that is a dangling link: refused, not replaced",
          p.returncode == 2 and "already exists and is frozen" in p.stderr
          and w.path.is_symlink(), p.stderr)
    p = w.list(run="r2", repos=["~/shop"], HOME=str(w.root))
    check("a repo under ~, not expanded by the shell", p.returncode == 0, p.stderr)
    p = w.list("--n", "0")
    check("--n 0: usage error", p.returncode == 2 and "usage:" in p.stderr)


def test_not_eligible(tmp):
    """One spoiled item per reason, beside one that is fine."""
    w = World(tmp, "spoiled")
    w.deliver("OK")
    w.deliver("OPEN", status="blocked")
    w.deliver("MIXED", criteria=[{"text": "a button", "altitude": "ui"},
                                 {"text": "a route", "altitude": "http"}])
    w.deliver("NOTEXT", criteria=["a string", {"text": " "}, {"altitude": "cli"}])
    w.deliver("BIG", why="x" * 100_000)
    w.deliver("EDGE", why="x" * (100_000 - len(
        "A title\n\n\n\nAcceptance criteria:\n- EDGE works")))
    w.deliver("BYTES", why="é" * 60_000)
    w.deliver("bad/id", session="s-bad")
    session = w.deliver("LOST") and "sess-spoiled-LOST"
    (w.config / "projects" / "p" / f"{session}.jsonl").unlink()
    w.deliver("GLOB", session="sess-*")
    (w.config / "projects" / "p" / "sess-*.jsonl").unlink()

    w.deliver("GONE")
    w.items.pop()

    w.queued("NOPROOF")
    w.accept("NOPROOF", {"text": "x"})
    w.start("NOPROOF")
    w.work("NOPROOF")
    w.end("NOPROOF")

    for ident, said in (("NOHEAD", ""), ("BADHEAD", "abcdef123"),
                        ("NOTHEX", "HEAD"), ("SHORT", "{:.6}"),
                        ("GLUED", "{:.10}z"), ("SECOND", "before {}"),
                        ("TREE", "{}^{{tree}}")):
        w.queued(ident)
        w.accept(ident, {"text": "x"})
        w.start(ident)
        said = said.format(w.work(ident))
        if ident == "TREE":
            said = w.git("rev-parse", said)
        w.proof(ident, said)
    w.queued("INLIST")
    w.accept("INLIST", {"text": "x"})
    w.start("INLIST")
    w.proof("INLIST", f"[{w.work('INLIST')}]")
    w.queued("ASLIST")
    w.accept("ASLIST", {"text": "x"})
    w.start("ASLIST")
    w.commit("proof", {"docs/proof/ASLIST.yaml":
                       f"- head_commit: {w.work('ASLIST')}\n"})
    # An old record did not say the commit the attempt started from.
    w.queued("NOSTART")
    w.accept("NOSTART", {"text": "x"})
    w.event(evento="item_start", id="NOSTART", session_id="s-bad")
    w.proof("NOSTART", w.work("NOSTART"))
    w.deliver("BROKEN")
    (w.repo / ".claude" / "acceptance" / "BROKEN.yaml").write_text("a: [")
    w.deliver("LOCKED")
    (w.repo / ".claude" / "acceptance" / "LOCKED.yaml").chmod(0)
    w.deliver("LATIN")
    (w.repo / ".claude" / "acceptance" / "LATIN.yaml").write_bytes(b"a: \xe9\n")
    w.deliver("NUMBER")
    (w.repo / ".claude" / "acceptance" / "NUMBER.yaml").write_text("criteria: 5")
    w.deliver("SCALAR")
    (w.repo / ".claude" / "acceptance" / "SCALAR.yaml").write_text("complete")

    # Proven before any recorded attempt, from another queue with the same id.
    w.queued("OLDPROOF")
    w.accept("OLDPROOF", {"text": "x"})
    w.proof("OLDPROOF", w.work("OLDPROOF"))
    w.start("OLDPROOF")
    # The commit judged is the one the attempt started from: nothing was built.
    w.queued("NOTHING")
    w.accept("NOTHING", {"text": "x"})
    w.start("NOTHING")
    w.proof("NOTHING", w.git("rev-parse", "HEAD"))

    p = w.list("--n", "50")
    check("spoiled: the good ones are listed", p.returncode == 0
          and sorted(w.ids()) == ["EDGE", "MIXED", "OK"],
          f"{w.ids()} {p.stderr}")
    no_head = ("the first version of docs/proof/{}.yaml (", "names no `head_commit`")
    for ident, pieces in {
        "OPEN": ("not delivered: blocked in the queue q",),
        "NOTEXT": ("no acceptance criteria",),
        "SCALAR": ("no acceptance criteria",),
        "BIG": ("the item text is over 100000 bytes",),
        "bad/id": ("the id cannot name a file",),
        "LOST": ("the transcript of session sess-spoiled-LOST is not on disk",),
        "GLOB": ("the transcript of session sess-* is not on disk",),
        "GONE": ("in no queue of the repo any more",),
        "NOPROOF": ("no version of docs/proof/NOPROOF.yaml in git",),
        "NOHEAD": no_head, "BADHEAD": no_head, "NOTHEX": no_head,
        "SHORT": no_head, "GLUED": no_head, "SECOND": no_head, "TREE": no_head,
        "ASLIST": no_head, "INLIST": no_head,
        "BYTES": ("the item text is over 100000 bytes",),
        "NOSTART": ("no recorded attempt led to the commit",),
        "BROKEN": ("unreadable file (ParserError:",),
        "LOCKED": ("unreadable file (PermissionError:",),
        "LATIN": ("unreadable file (UnicodeDecodeError:",),
        "NUMBER": ("unreadable file (TypeError:",),
        "OLDPROOF": ("no recorded attempt led to the commit",),
        "NOTHING": ("no recorded attempt led to the commit",),
    }.items():
        said = w.reason(ident) or ""
        check(f"spoiled {ident}: the reason",
              all(piece.format(ident) in said for piece in pieces)
              and "\n" not in said, said)


def test_first_proof(tmp):
    """The first pass is the first version of the proof, wherever it landed."""
    w = World(tmp, "proofs")
    base, first = w.deliver("BOUNCED")
    w.proof("BOUNCED", w.work("BOUNCED", "2"), "proven")

    # The proof landed on main as a later copy; the first commit is on a branch.
    w.queued("REBASED")
    w.accept("REBASED", {"text": "x"})
    rebased_base = w.git("rev-parse", "HEAD")
    w.start("REBASED")
    w.git("switch", "-qc", "side")
    rebased = w.work("REBASED")
    w.proof("REBASED", rebased)
    w.end("REBASED")
    w.git("switch", "-q", "main")
    w.proof("REBASED", w.work("REBASED", "landed"), "proven")

    # The first version is only in the history of a merge that kept the other
    # one, and was committed again (a rebase) after it.
    w.queued("MERGED")
    w.accept("MERGED", {"text": "x"})
    w.start("MERGED")
    w.git("switch", "-qc", "merged")
    merged = w.work("MERGED")
    at = w.now()
    w.git("switch", "-q", "main")
    w.proof("MERGED", w.work("MERGED", "other"), "proven")
    w.git("switch", "-q", "merged")
    proof = w.repo / "docs" / "proof" / "MERGED.yaml"
    proof.parent.mkdir(parents=True, exist_ok=True)
    proof.write_text(f"head_commit: {merged}\n")
    w.git("add", "-A")
    w.git("commit", "-qm", "proof, rebased", at=at, committed=w.now())
    w.git("switch", "-q", "main")
    w.git("merge", "-q", "-s", "ours", "-m", "merge", "merged", at=w.now())
    w.git("branch", "-qD", "merged")

    # A commit id made only of digits (octal, to YAML), and one followed by a comment.
    w.queued("DIGITS")
    w.accept("DIGITS", {"text": "x"})
    w.start("DIGITS")
    digits = w.work("DIGITS")
    w.git("update-ref", "refs/heads/0111111", digits)  # a ref git resolves
    w.commit("proof", {"docs/proof/DIGITS.yaml": "head_commit: 0111111\n"})
    w.queued("NOTED")
    w.accept("NOTED", {"text": "x"})
    w.start("NOTED")
    noted = w.work("NOTED")
    w.commit("proof", {"docs/proof/NOTED.yaml":
                       f"head_commit: \"{noted[:10]} (round 1)\"\n"})
    p = w.list()
    got = {i["id"]: (i["base_commit"], i["first_pass_commit"])
           for i in w.written()["items"]}
    check("first proof: not the one after the bounce",
          got.get("BOUNCED") == (base, first), p.stdout + p.stderr)
    check("first proof: the oldest copy, in any branch",
          got.get("REBASED") == (rebased_base, rebased), p.stdout)
    check("first proof: by the author date, also behind a merge",
          got.get("MERGED", ("", ""))[1] == merged, p.stdout)
    check("first proof: a commit id made of digits is read as text",
          got.get("DIGITS", ("", ""))[1] == digits, p.stdout)
    check("first proof: a note after the commit id",
          got.get("NOTED", ("", ""))[1] == noted, p.stdout)


def test_attempts(tmp):
    """Which attempt is the original session."""
    w = World(tmp, "attempts")
    for ident in ("RETRY", "SPLIT", "REWORK", "LATERUN", "OLD", "UNDONE",
                  "FILES1", "FILES2", "BYHAND", "KILLED", "CRASHED"):
        w.queued(ident)
        w.accept(ident, {"text": "x"})
    # The first attempt died with nothing committed: the second one built it.
    w.start("RETRY", "s-retry-1")
    w.end("RETRY", commits=0)
    w.work("OTHER")
    retry_base = w.git("rev-parse", "HEAD")
    w.start("RETRY", "s-retry-2")
    w.proof("RETRY", w.work("RETRY"))
    w.end("RETRY")
    # The first attempt left commits the second one continued.
    w.start("SPLIT", "s-split-1")
    w.work("SPLIT")
    w.end("SPLIT")
    w.start("SPLIT", "s-split-2")
    w.proof("SPLIT", w.work("SPLIT", "2"))
    w.end("SPLIT")
    # Reworked after the first proof, in another run whose record sorts first.
    rework_base = w.git("rev-parse", "HEAD")
    w.start("REWORK", "s-rework-1")
    w.proof("REWORK", w.work("REWORK"))
    w.end("REWORK")
    w.start("REWORK", "s-rework-2", record="2026-01-01-0000")
    w.work("REWORK", "2")
    w.end("REWORK", record="2026-01-01-0000")
    # Undone by the supervisor after the proof and started again from the same
    # commit: the later attempt did not build what the first proof judged.
    w.git("switch", "-qc", "lost")
    undone = w.git("rev-parse", "HEAD")
    w.start("LATERUN", "s-later-1")
    w.proof("LATERUN", w.work("LATERUN"))
    w.end("LATERUN")
    w.git("switch", "-q", "main")
    w.start("LATERUN", "s-later-2")
    w.work("LATERUN", "again")
    w.end("LATERUN")
    # Undone before any proof: the second attempt starts from the same commit.
    w.git("switch", "-qc", "lost2")
    w.start("UNDONE", "s-undone-1")
    w.work("UNDONE")
    w.end("UNDONE")
    w.git("switch", "-q", "main")
    w.start("UNDONE", "s-undone-2")
    w.proof("UNDONE", w.work("UNDONE", "again"))
    w.end("UNDONE")
    # Two records, whatever the order the disk lists them in.
    for ident, records in (("FILES1", ("2026-01-02-0000", "2026-12-02-0000")),
                           ("FILES2", ("2026-12-02-0000", "2026-01-02-0000"))):
        for n, record in enumerate(records, 1):
            w.start(ident, f"s-{ident}-{n}", record=record)
        w.proof(ident, w.work(ident))
    # The only session committed nothing; the item was then built by hand.
    w.start("BYHAND", "s-byhand")
    w.end("BYHAND", commits=0)
    w.work("OTHER", "2")
    w.proof("BYHAND", w.work("BYHAND"))
    # The first session committed and was killed before the record of its end.
    w.start("KILLED", "s-killed-1")
    w.work("KILLED")
    w.start("KILLED", "s-killed-2")
    w.proof("KILLED", w.work("KILLED", "2"))
    w.end("KILLED")
    # One session, with no record of its end.
    w.start("CRASHED", "s-crashed")
    w.proof("CRASHED", w.work("CRASHED"))
    # A record from before the sessions, retried with one after the proof.
    w.start("OLD", None)
    w.proof("OLD", w.work("OLD"))
    w.end("OLD")
    w.start("OLD", "s-old-2")
    # Lines nobody can read, and events with no item, are skipped.
    with open(w.records / "2026-12-01-0800.jsonl", "ab") as f:
        f.write(b'{"evento": "item_start", "id": "CUT"\n[]\n\xff\n'
                b'{"evento": "item_start", "id": "CUT", "quando": "never"}\n'
                b'{"evento": "run_start"}\n'
                b'{"evento": "item_end", "id": "CUT"}\n')
    p = w.list()
    got = {i["id"]: (i["session_id"], i["base_commit"])
           for i in w.written()["items"]}
    check("attempts: the one that built the first pass",
          got.get("RETRY") == ("s-retry-2", retry_base), p.stdout + p.stderr)
    check("attempts: not the rework",
          got.get("REWORK") == ("s-rework-1", rework_base), p.stdout)
    check("attempts: not a retry from the same commit",
          got.get("LATERUN") == ("s-later-1", undone), p.stdout)
    check("attempts: undone work does not count as a second session",
          got.get("UNDONE", ("",))[0] == "s-undone-2", p.stdout)
    check("attempts: by the time, not by the name of the record",
          (got.get("FILES1", ("",))[0], got.get("FILES2", ("",))[0])
          == ("s-FILES1-2", "s-FILES2-2"), p.stdout)
    for ident in ("SPLIT", "KILLED"):
        check(f"attempts {ident}: a first pass of two sessions is refused",
              w.reason(ident)
              == "the first pass was built by more than one session", p.stdout)
    check("attempts: a session that committed nothing built nothing",
          w.reason("BYHAND") == "no recorded attempt led to the commit the first "
          "proof judged", p.stdout)
    check("attempts: a session with no end in the record",
          got.get("CRASHED", ("",))[0] == "s-crashed", p.stdout)
    check("attempts: the building attempt has no session",
          w.reason("OLD") == "no session in the run record of the attempt that "
          "built the first pass", p.stdout)
    check("attempts: a damaged record costs only its lines",
          p.returncode == 0 and "CUT" not in p.stdout, p.stdout + p.stderr)


def test_queues(tmp):
    """A run over all the queues, and a queue somebody archived."""
    w = World(tmp, "queues")
    w.deliver("INQ")
    w.records = w.queue.parent / "_all" / "until"
    w.records.mkdir(parents=True)
    w.queued("ALL")
    w.accept("ALL", {"text": "x"})
    w.start("ALL", fila="q")
    w.proof("ALL", w.work("ALL"))
    other = w.queue.parent / "_archive" / "old"
    w.records = other / "until"
    w.records.mkdir(parents=True)
    (other / "queue.yaml").write_text(yaml.safe_dump({"items": [
        {"id": 7, "title": "Archived", "why": None, "status": "done"}]}))
    w.accept(7, {"text": "x"})
    w.start(7)
    w.proof(7, w.work(7))
    # Run by a run over all the queues; its queue was archived afterwards.
    w.records = w.queue.parent / "_all" / "until"
    w.accept("LATER", {"text": "x"})
    w.start("LATER", fila="gone")
    w.proof("LATER", w.work("LATER"))
    # An old record of such a run did not name the queue.
    w.queued("UNNAMED")
    w.accept("UNNAMED", {"text": "x"})
    w.start("UNNAMED")
    w.proof("UNNAMED", w.work("UNNAMED"))
    w.start("NOWHERE")
    gone = w.queue.parent / "_archive" / "gone"
    gone.mkdir()
    (gone / "queue.yaml").write_text(yaml.safe_dump({"items": [
        {"id": "LATER", "status": "done"}]}))
    (w.queue.parent / "empty").mkdir()
    (w.queue.parent / "empty" / "queue.yaml").write_text("items:\n")
    lost = w.queue.parent / "lost"
    w.records = lost / "until"
    w.records.mkdir(parents=True)
    w.start("NOQUEUE")
    p = w.list()
    check("queues: the run over all of them, an archived one, a numeric id",
          [(i["id"], i["queue"]) for i in w.written()["items"]]
          == [("UNNAMED", "q"), ("LATER", "_archive/gone"), ("7", "_archive/old"), ("ALL", "q"), ("INQ", "q")], p.stdout + p.stderr)
    check("queues: an item with no reason still has its criteria",
          w.item("7").get("item_text")
          == "Archived\n\n\n\nAcceptance criteria:\n- x")
    check("queues: in no queue, and the record names none",
          w.reason("NOWHERE") == "in no queue of the repo any more", p.stdout)
    broken = w.queue.parent / "empty" / "queue.yaml"
    broken.write_text("items: [")
    p = w.list(run="r2")
    check("queues: one that cannot be read refuses the list, by its name",
          p.returncode == 2 and f"cannot read the queue {broken.resolve()}: "
          "ParserError" in p.stderr and not (w.home / "r2").exists(), p.stderr)
    check("queues: an item with neither",
          w.item("LATER").get("item_text")
          == "\n\n\n\nAcceptance criteria:\n- x", str(w.item("LATER")))
    check("queues: a record whose queue is gone",
          w.reason("NOQUEUE") == "in no queue of the repo any more", p.stdout)


def test_same_id_in_two_queues(tmp):
    """The proof and the acceptance files are named by the id alone."""
    w = World(tmp, "twin")
    top = w.queue.parent

    def other_queue(name, *idents):
        (top / name).mkdir(parents=True)
        (top / name / "queue.yaml").write_text(yaml.safe_dump({"items": [
            {"id": i, "title": "Another", "why": "", "status": "done"}
            for i in idents]}))

    for ident in ("ONE", "NORECORD", "MOVED", "RAN"):
        w.deliver(ident)
    w.records = top / "_all" / "until"  # here the event names the queue
    w.records.mkdir(parents=True)
    w.queued("MOVEDALL")
    w.accept("MOVEDALL", {"text": "x"})
    w.start("MOVEDALL", fila="q")
    w.proof("MOVEDALL", w.work("MOVEDALL"))
    w.items = [i for i in w.items if not i["id"].startswith("MOVED")]
    other_queue("q2", "NORECORD", "MOVED", "MOVEDALL")  # delivered with no run record
    other_queue("_archive/q", "RAN")  # archived, and a new queue took the name
    p = w.list()
    check("same id in two queues: only the other one is listed",
          w.ids() == ["ONE"] and p.returncode == 0, p.stdout + p.stderr)
    for ident, names in (("NORECORD", "q, q2"), ("MOVED", "q, q2"),
                         ("MOVEDALL", "q, q2"),
                         ("RAN", "_archive/q, q")):
        check(f"same id in two queues, {ident}: refused, naming both",
              w.reason(ident) == f"the id is in more than one queue ({names}) "
              "and its proof file does not say which", p.stdout)


def test_criteria_from_git(tmp):
    w = World(tmp, "accgit")
    for ident in ("COMMITTED", "DISK"):
        w.deliver(ident)
        for text in ("first", "second"):
            w.accept(ident, {"text": f"the {text} version"})
            w.git("add", "-f", ".claude/acceptance")
            w.git("commit", "-qm", text, at=w.now())
    w.deliver("BRANCH")
    w.git("switch", "-qc", "audits")
    w.git("add", "-f", ".claude/acceptance")
    w.git("commit", "-qm", "audit", at=w.now())
    w.git("switch", "-q", "main")  # takes the file away
    (w.repo / ".claude" / "acceptance" / "COMMITTED.yaml").unlink()
    w.git("add", "-A")
    w.git("commit", "-qm", "clean the audits", at=w.now())
    w.accept("DISK", {"text": "the one on disk"})
    p = w.list()
    check("criteria: the last version in git when the disk has none",
          w.item("COMMITTED").get("item_text", "").endswith(
              "criteria:\n- the second version"), p.stdout)
    check("criteria: committed only in another branch",
          "BRANCH works" in w.item("BRANCH").get("item_text", ""), p.stdout)
    check("criteria: the disk first",
          w.item("DISK").get("item_text", "").endswith("- the one on disk"))


SPEC = """# Spec
### CS-1: one
**Surface:** cli
**Red test:** the first
fails today.

A paragraph after it.
### CS-2: two
**Teste vermelho:** the second
**Surface:** cli
### CS-3: three
**Surface:** cli
### CS-9: nine
**Red test:** the ninth
### CS-10: ten
## Another section
**Red test:** of nobody
"""


def test_spec_and_red_test(tmp):
    w = World(tmp, "specs")
    w.commit("specs", {"docs/spec/a.md": SPEC, "specs/b.md": "# no criteria\n",
                       "docs/specs/c.md": "### CS-1: x\n**Red test:** the last words",
                       "docs/epics/e.md": SPEC})
    declared = "teste vermelho declarado: "
    whys = {
        "INHERITS": f"herdado da ordem do texto da especificação · {declared}it "
                    "fails\ntoday · blocked by nobody",
        "BYHAND": f"found by hand · {declared}it fails",
        "NAMED": f"criterion of specs/b.md. {declared}it fails \n",
        "BYCS": "criteria of docs/spec/a.md: CS-1, CS-2, CS-3, CS-9 and CS-10",
        "ATEND": "CS-1 of docs/specs/c.md",
        "NOCS": "asked in docs/spec/a.md",
        "EPIC": f"da especificação docs/epics/e.md · {declared}it fails",
        "ABSENT": f"from docs/spec/late.md · {declared}it fails",
        "ELSEWHERE": f"da especificação /x/other/docs/epics/e.md · {declared}it fails",
    }
    for ident, why in whys.items():
        w.deliver(ident, why=why)
    w.source = "docs/spec/a.md, one item per criterion"
    p = w.list()
    got = {i["id"]: (i["spec"], i["red_test"], i["from_spec_with_red_test"])
           for i in w.written()["items"]}
    for ident, want in {
        "INHERITS": ("docs/spec/a.md", "it fails\ntoday", True),
        "BYHAND": ("docs/spec/a.md", "it fails", False),
        "NAMED": ("specs/b.md", "it fails", True),
        "BYCS": ("docs/spec/a.md",
                 "CS-1: the first fails today.\nCS-2: the second\n"
                 "CS-9: the ninth", True),
        "ATEND": ("docs/specs/c.md", "CS-1: the last words", True),
        "NOCS": ("docs/spec/a.md", "", False),
        "EPIC": ("docs/epics/e.md", "it fails", False),
        "ABSENT": ("", "it fails", True),
        "ELSEWHERE": ("docs/spec/a.md", "it fails", True),
    }.items():
        check(f"spec {ident}: path, red test and the column",
              got.get(ident) == want, f"{got.get(ident)} {p.stdout}")
    check("spec: one that is not in the base commit is warned",
          "warning: ABSENT: docs/spec/late.md is not in the base commit: the "
          "list leaves the spec empty\n" in p.stderr
          and p.stderr.count("base commit") == 1, p.stderr)

    w = World(tmp, "archived")
    w.commit("specs", {"docs/spec/a.md": SPEC, "docs/spec/_archive/b.md": SPEC})
    w.source = "docs/spec/_archive/a.md"
    w.deliver("MOVEDSPEC", why="da especificação, CS-2")
    w.git("mv", "docs/spec/a.md", "docs/spec/_archive/a.md")
    w.commit("archive the spec")
    w.deliver("WASTHERE", why="docs/spec/_archive/b.md, CS-2")
    w.deliver("NEVER", why="docs/spec/_archive/c.md")
    p = w.list()
    check("spec: archived after the item was built",
          [w.item("MOVEDSPEC").get(k) for k in
           ("spec", "red_test", "from_spec_with_red_test")]
          == ["docs/spec/a.md", "CS-2: the second", True], p.stdout + p.stderr)
    check("spec: already archived in the base commit",
          w.item("WASTHERE").get("spec") == "docs/spec/_archive/b.md")
    check("spec: archived and never in the base commit", w.item("NEVER").get("spec")
          == "" and "docs/spec/c.md is not in the base commit" in p.stderr, p.stderr)

    w = World(tmp, "edited")
    red = "### CS-1: x\n**Red test:** {}\n"
    w.commit("spec", {"docs/spec/a.md": red.format("as the item found it")})
    w.deliver("A", why="CS-1 of docs/spec/a.md")
    w.commit("spec", {"docs/spec/a.md": red.format("written after")})
    p = w.list()
    check("spec: read at the base commit, not as it is today",
          w.item("A").get("red_test") == "CS-1: as the item found it",
          p.stdout + p.stderr)

    w = World(tmp, "nospec")
    w.deliver("ALONE", why=f"da especificação · {declared}it fails")
    w.list()
    check("spec: no path anywhere, no column",
          (w.item("ALONE").get("spec"), w.item("ALONE").get("red_test"),
           w.item("ALONE").get("from_spec_with_red_test"))
          == ("", "it fails", False))


def test_text(tmp):
    """The text of the item is kept as written, whatever the locale."""
    w = World(tmp, "text")
    w.deliver("LINES", criteria=[{"text": "one\n"}, {"text": " two"}])
    w.deliver("ACCENT", title="Atenção {braces}", why="não · ok")
    p = w.list(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
    check("text: accents survive an ASCII locale", p.returncode == 0
          and w.item("ACCENT").get("item_text", "").startswith(
              "Atenção {braces}\n\nnão · ok\n") and "Atenção" in w.path.read_text(
                  encoding="utf-8"), p.stdout + p.stderr)
    check("text: one line per criterion", w.item("LINES").get("item_text", "")
          .endswith("Acceptance criteria:\n- one\n- two"), str(w.item("LINES")))
    seal = (w.path.parent / "list.sha256").read_text().strip()
    check("text: the seal is the SHA-256 of the file",
          seal == hashlib.sha256(w.path.read_bytes()).hexdigest())


def main():
    with tempfile.TemporaryDirectory() as tmp:
        def run(test):
            try:
                test(tmp)
            except Exception as e:  # one broken case must not hide the others
                check(f"{test.__name__} ran to the end", False, repr(e))

        with ThreadPoolExecutor(4) as pool:
            list(pool.map(run, (
                test_not_eligible, test_spec_and_red_test, test_attempts,
                test_declared_red_test, test_no_list, test_order_and_size,
                test_first_proof, test_queues,
                test_same_id_in_two_queues, test_criteria_from_git,
                test_refused_requests, test_default_home, test_text)))
    print(f"\n{len(FAILURES)} failure(s)" if FAILURES else "\nall green")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
