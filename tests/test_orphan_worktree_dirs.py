#!/usr/bin/env python3
"""Regression test: leftover folders of removed worktrees (queue item
`pasta-orfa-de-worktree-apagada`, feedback fb-20261124-8).

A prompt in a conversation whose worktree was removed makes session-log.py
recreate the directory holding nothing but `.claude/session-log.md`, and
nothing ever removed it. Contract: the next SessionStart of the same repo
saves the diary in `.claude/rescued/<name>/` and deletes the folder, ONLY when
the repo's home index says the folder was one of its worktrees, nothing but the
diary is in it and no live session can be using it.

Every keep case starts from a folder that WOULD be removed and breaks a single
condition, so it proves that guard.

HOME is a temp dir, in this process and in every subprocess: the index lives in
the home dir, and running this against the real one would delete real folders.

Run with `python3 tests/test_orphan_worktree_dirs.py`.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOKS = REPO / "common" / "hooks"
sys.path.insert(0, str(HOOKS))

from _isolated_telemetry import isolate

SANDBOX = Path(os.path.realpath(tempfile.mkdtemp(prefix="cepa-orphan-")))
FAKE_HOME = SANDBOX / "home"
FAKE_HOME.mkdir()
# Nothing of the real session (claim id, config dir, run marker) may leak in.
for _k in list(os.environ):
    if _k.startswith(("CEPA_", "CLAUDE", "GIT_")) and _k != "CEPA_TELEMETRY_DIR":
        del os.environ[_k]
os.environ["HOME"] = str(FAKE_HOME)
isolate()

import _telemetry as T  # noqa: E402
import _wtlib as L  # noqa: E402

if not str(L._index_dir()).startswith(str(SANDBOX)):
    sys.exit("refusing to run: the worktree index is not inside the sandbox HOME")

failures = []
DIARY = b"# Session log\n\n## 2026-12-01\n\n### 10:00:00 UTC\n\nhello \xc3\xa9\n\n"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"FAIL {name} {detail}")
        failures.append(name)


def git(*args, cwd):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   cwd=cwd, check=True, capture_output=True)


def make_repo(name: str) -> Path:
    repo = SANDBOX / name / "main"
    repo.mkdir(parents=True)
    git("init", "-q", "-b", "main", cwd=repo)
    git("commit", "-q", "--allow-empty", "-m", "init", cwd=repo)
    (repo / ".git" / "info" / "exclude").write_text(".claude/\n")
    return repo


def age(path: Path, hours=None):
    old = time.time() - ((L.STALE_HOURS + 1) if hours is None else hours) * 3600
    os.utime(path, (old, old), follow_symlinks=False)


def leftover(name: str, index_root=None, indexed=True):
    """A repo plus a leftover folder that satisfies every removal condition."""
    repo = make_repo(name)
    wt = repo.parent / f"wt-{name}"
    diary = wt / ".claude" / "session-log.md"
    diary.parent.mkdir(parents=True)
    diary.write_bytes(DIARY)
    age(diary)
    if indexed:
        L.index_register(str(wt), str(index_root or repo))
    return repo, wt


def saved(repo: Path, wt: Path, suffix="") -> Path:
    return repo / ".claude" / "rescued" / wt.name / f"session-log.md{suffix}"


def clean(repo: Path):
    fn = getattr(L, "clean_orphan_worktree_dirs", None)
    return fn(str(repo), by_session="newcomer") if fn else None


def rescued_listing(repo: Path):
    base = repo / ".claude" / "rescued"
    return sorted(str(p) for p in base.rglob("*"))


def expect_kept(label: str, repo: Path, wt: Path, copies=False):
    """The folder stays, its diary (if it has one) is untouched and, unless the
    case legitimately copies before giving up, nothing lands in rescued/."""
    diary = wt / ".claude" / "session-log.md"
    content = diary.read_bytes() if diary.is_file() else None
    before = rescued_listing(repo)
    got = clean(repo)
    check(f"{label}: folder kept and nothing reported",
          got == [] and os.path.lexists(wt), f"(removed={got})")
    if content is not None:
        check(f"{label}: the diary is intact",
              diary.is_file() and diary.read_bytes() == content)
    if not copies:
        check(f"{label}: nothing copied to rescued/", rescued_listing(repo) == before,
              str(rescued_listing(repo)))


def register(repo: Path, cwd: Path, **over):
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    e = {"session_id": "live-one", "pid": os.getpid(), "hostname": socket.gethostname(),
         "cwd": str(cwd), "started_at": now, "last_seen": now}
    e.update(over)
    L.write_entry(str(repo), "live-one", e)


def hook(script: str, payload: dict, cwd: Path):
    return subprocess.run([sys.executable, str(HOOKS / script)], input=json.dumps(payload),
                          cwd=str(cwd), capture_output=True, text=True, timeout=120,
                          env=dict(os.environ))


@contextmanager
def patched(obj, name, value):
    real = getattr(obj, name, None)
    setattr(obj, name, value)
    try:
        yield real
    finally:
        setattr(obj, name, real)


def end_to_end():
    print("end to end: session-log recreates the folder, SessionStart removes it")
    repo = make_repo("e2e")
    wt = repo.parent / "wt-e2e"
    git("worktree", "add", "-q", "-b", "session/e2e", str(wt), cwd=repo)
    L.index_register(str(wt), str(repo))
    git("worktree", "remove", "--force", str(wt), cwd=repo)
    git("branch", "-D", "session/e2e", cwd=repo)
    wt.mkdir()  # the hook subprocess needs a cwd; session-log runs inside it
    hook("session-log.py", {"prompt": "still here?", "cwd": str(wt), "session_id": "old"}, wt)
    diary = wt / ".claude" / "session-log.md"
    check("fixture: the leftover holds only the diary",
          diary.is_file() and os.listdir(wt) == [".claude"]
          and os.listdir(wt / ".claude") == ["session-log.md"])
    content = diary.read_bytes()
    age(diary)

    p = hook("session-registry.py", {"hook_event_name": "SessionStart",
                                     "session_id": "newcomer-e2e", "cwd": str(repo)}, repo)
    check("SessionStart exits 0 without a scan failure",
          p.returncode == 0 and "failed" not in p.stderr, p.stderr)
    ctx = (json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
           if p.stdout.strip() else "")
    check("the leftover folder is gone", not wt.exists())
    copy = saved(repo, wt)
    check("the diary was copied byte for byte into the main repo",
          copy.is_file() and copy.read_bytes() == content)
    check("the notice names the folder and where the diary went",
          "leftover worktree folder" in ctx and "wt-e2e" in ctx
          and ".claude/rescued/" in ctx, repr(ctx))
    check("a saved diary does not trigger the rescued-artifacts notice",
          "\U0001F6DF" not in ctx and L.rescued_dirs(str(repo)) == [], repr(ctx))


def rescued_counting():
    print("rescued_dirs ignores saved diaries, and only those")
    repo = make_repo("count")
    d = repo / ".claude" / "rescued" / "slug"
    (d / "plans").mkdir(parents=True)
    for n in ("session-log.md", "session-log.md.1", "session-log.md.12"):
        (d / n).write_text("x")
    check("only diaries: not listed", L.rescued_dirs(str(repo)) == [], str(L.rescued_dirs(str(repo))))
    (d / "plans" / "session-log.md").write_text("x")
    (d / "session-log.md.bak").write_text("x")
    check("other files (and a nested session-log.md) still count",
          L.rescued_dirs(str(repo)) == [("slug", 2)], str(L.rescued_dirs(str(repo))))


def slugs():
    print("rescue_slug never names the current or the parent directory")
    for name in ("-..-", "é..é", "..", ".", "-.-"):
        check(f"slug of {name!r} is 'unknown'", L.rescue_slug(name) == "unknown",
              repr(L.rescue_slug(name)))


def removal_and_copies():
    print("removal, second run, existing copies")
    repo, wt = leftover("base")
    got = clean(repo)
    check("control: an untouched leftover is removed", got == [str(wt)] and not wt.exists(), str(got))
    check("...with its diary saved", saved(repo, wt).is_file() and saved(repo, wt).read_bytes() == DIARY)
    check("second run is a no-op", clean(repo) == [])

    repo, wt = leftover("differs")
    saved(repo, wt).parent.mkdir(parents=True)
    saved(repo, wt).write_bytes(b"other")
    saved(repo, wt, ".1").write_bytes(b"other too")
    clean(repo)
    check("different copies are not overwritten; the new one gets the next number",
          not wt.exists() and saved(repo, wt).read_bytes() == b"other"
          and saved(repo, wt, ".1").read_bytes() == b"other too"
          and saved(repo, wt, ".2").is_file() and saved(repo, wt, ".2").read_bytes() == DIARY)

    for label, suffix in (("same", ""), ("same1", ".1")):
        repo, wt = leftover(label)
        saved(repo, wt).parent.mkdir(parents=True)
        if suffix:
            saved(repo, wt).write_bytes(b"other")
        saved(repo, wt, suffix).write_bytes(DIARY)
        before = sorted(os.listdir(saved(repo, wt).parent))
        clean(repo)
        check(f"identical copy 'session-log.md{suffix}' is reused",
              not wt.exists() and sorted(os.listdir(saved(repo, wt).parent)) == before,
              str(sorted(os.listdir(saved(repo, wt).parent))))

    repo, wt = leftover("destlink")
    saved(repo, wt).parent.mkdir(parents=True)
    saved(repo, wt).symlink_to(wt / ".claude" / "session-log.md")
    clean(repo)
    check("a symlink at the destination is not taken for a copy",
          saved(repo, wt, ".1").is_file() and saved(repo, wt, ".1").read_bytes() == DIARY)


def keep_shape():
    print("keep: the folder holds something else")
    repo, wt = leftover("top")
    (wt / ".DS_Store").write_bytes(b"")
    expect_kept("extra file at top level", repo, wt)

    repo, wt = leftover("inner")
    (wt / ".claude" / "claims").write_text("x")
    expect_kept("extra file in .claude", repo, wt)

    repo, wt = leftover("emptyc")
    (wt / ".claude" / "session-log.md").unlink()
    expect_kept("empty .claude", repo, wt)

    repo, wt = leftover("linkdiary")
    diary = wt / ".claude" / "session-log.md"
    target = repo.parent / "elsewhere.md"
    target.write_bytes(DIARY)
    age(target)
    diary.unlink()
    diary.symlink_to(target)
    age(diary)
    expect_kept("symlinked diary", repo, wt)

    repo, wt = leftover("linkclaude")
    shutil.move(str(wt / ".claude"), str(repo.parent / "realclaude"))
    (wt / ".claude").symlink_to(repo.parent / "realclaude")
    expect_kept("symlinked .claude", repo, wt)
    check("...and the diary behind it is intact",
          (repo.parent / "realclaude" / "session-log.md").is_file())

    repo, wt = leftover("linkdir")
    real = repo.parent / "realdir"
    wt.rename(real)
    wt.symlink_to(real)
    expect_kept("symlinked folder", repo, wt)
    check("...and the diary behind it is intact", (real / ".claude" / "session-log.md").is_file())


def keep_liveness():
    print("keep: a session may be using it")
    repo, wt = leftover("live")
    register(repo, wt)
    expect_kept("live registry entry in the folder", repo, wt)

    repo, wt = leftover("livesub")
    register(repo, wt / "src" / "deep")
    expect_kept("live registry entry in a subdirectory", repo, wt)

    repo, wt = leftover("livelink")
    alias = repo.parent / "alias"
    alias.symlink_to(wt)
    register(repo, alias)
    expect_kept("live registry entry through a symlink to the folder", repo, wt)

    repo, wt = leftover("livewt")
    register(repo, repo, worktree_path=str(wt))
    expect_kept("live registry entry with worktree_path on the folder", repo, wt)

    repo, wt = leftover("unread")
    sdir = L.sessions_dir(str(repo))
    sdir.mkdir(parents=True)
    (sdir / "broken.json").write_text("{ nope")
    expect_kept("unreadable recent registry file", repo, wt)

    repo, wt = leftover("recent")
    age(wt / ".claude" / "session-log.md", hours=L.STALE_HOURS - 1)
    expect_kept("recent diary", repo, wt)


def keep_ownership():
    print("keep: not proven to be a removed worktree of this repo")
    repo, wt = leftover("listed", indexed=False)
    shutil.rmtree(wt)
    git("worktree", "add", "-q", "-b", "session/listed", str(wt), cwd=repo)
    # A listed worktree whose directory was replaced by a bare leftover.
    shutil.rmtree(wt)
    (wt / ".claude").mkdir(parents=True)
    (wt / ".claude" / "session-log.md").write_bytes(DIARY)
    age(wt / ".claude" / "session-log.md")
    L.index_register(str(wt), str(repo))
    expect_kept("still listed by git worktree list", repo, wt)

    repo, wt = leftover("parent", indexed=False)
    git("worktree", "add", "-q", "-b", "session/inside", str(repo.parent / "tmpwt"), cwd=repo)
    shutil.rmtree(repo.parent / "tmpwt")
    L.index_register(str(wt), str(repo))
    listed = [{"path": str(repo)}, {"path": str(wt / "nested")}]
    with patched(L, "list_worktrees", lambda root: listed):
        expect_kept("folder containing a listed worktree", repo, wt)
    with patched(L, "list_worktrees", lambda root: [{"path": str(wt.parent / "wt-parent")}]):
        expect_kept("folder equal to a listed worktree", repo, wt)

    repo, wt = leftover("nested", indexed=False)
    outer = repo.parent / "outer"
    outer.mkdir()
    wt = wt.rename(outer / wt.name)
    L.index_register(str(wt), str(repo))
    with patched(L, "list_worktrees", lambda root: [{"path": str(repo)}, {"path": str(outer)}]):
        expect_kept("folder nested inside a listed worktree", repo, wt)

    repo, wt = leftover("ancestor", indexed=False)
    box = repo.parent / "box"
    box.mkdir()
    wt = wt.rename(box / wt.name)
    L.index_register(str(wt), str(repo))
    box.rename(repo.parent / "realbox")
    box.symlink_to(repo.parent / "realbox")
    expect_kept("an ancestor of the indexed path is now a symlink", repo, wt)

    repo, wt = leftover("noroot", indexed=False)
    L._index_dir().mkdir(parents=True, exist_ok=True)
    L._index_file(str(wt)).write_text(json.dumps({"worktree": str(wt), "root": ""}))
    cwd = os.getcwd()
    os.chdir(repo)  # an empty root resolves to the process cwd
    try:
        expect_kept("index entry with an empty root", repo, wt)
    finally:
        os.chdir(cwd)

    repo, wt = leftover("inroot", indexed=False)
    inside = repo / "sub"
    (inside / ".claude").mkdir(parents=True)
    (inside / ".claude" / "session-log.md").write_bytes(DIARY)
    age(inside / ".claude" / "session-log.md")
    L.index_register(str(inside), str(repo))
    expect_kept("folder inside the main repo", repo, inside)

    other = make_repo("otherroot")
    repo, wt = leftover("foreign", index_root=other)
    expect_kept("index points to another repo", repo, wt)

    repo, wt = leftover("unindexed", indexed=False)
    expect_kept("not in the index", repo, wt)

    repo, wt = leftover("gitfail")
    with patched(L, "git", lambda args, cwd=None, timeout=15: (1, "", "boom")):
        expect_kept("git failing", repo, wt)


def bad_index_file():
    print("a broken index file does not disable the cleanup")
    repo, wt = leftover("goodentry")
    broken = L._index_dir() / "0000-broken.json"
    broken.write_text("{ nope")
    try:
        got = clean(repo)
        check("the good leftover is still removed",
              got == [str(wt)] and not wt.exists(), str(got))
    finally:
        broken.unlink()


def keep_failures():
    print("keep: the copy or the delete cannot be trusted")
    repo, wt = leftover("unwritable")
    (repo / ".claude").mkdir(exist_ok=True)
    (repo / ".claude" / "rescued").write_text("a file where the directory should be")
    expect_kept("copy destination cannot be created", repo, wt)

    repo, wt = leftover("selfdest")
    saved(repo, wt).parent.parent.mkdir(parents=True)
    saved(repo, wt).parent.symlink_to(wt / ".claude")
    expect_kept("copy destination inside the folder itself", repo, wt)

    if os.geteuid() == 0:
        print("  skip unwritable folder cases: root ignores permissions")
    else:
        for label, pick in (("folder", lambda wt: wt),
                            (".claude", lambda wt: wt / ".claude"),
                            ("parent of the folder", lambda wt: wt.parent)):
            repo, wt = leftover(f"ro-{len(label)}", indexed=False)
            box = repo.parent / "box"
            box.mkdir()
            wt = wt.rename(box / wt.name)
            L.index_register(str(wt), str(repo))
            locked = pick(wt)
            locked.chmod(0o555)
            try:
                expect_kept(f"{label} not writable", repo, wt)
            finally:
                locked.chmod(0o755)

    repo, wt = leftover("badcopy")

    def wrong_copy(src, dest_dir):
        dest_dir.mkdir(parents=True, exist_ok=True)
        (dest_dir / "session-log.md").write_bytes(b"truncated")
        return dest_dir / "session-log.md"

    with patched(L, "_save_diary", wrong_copy):
        expect_kept("copy differs from the source", repo, wt, copies=True)

    repo, wt = leftover("during")
    real = getattr(L, "_save_diary", None)

    def copy_then_new_file(src, dest_dir):
        out = real(src, dest_dir)
        (wt / "new.txt").write_text("fresh")
        return out

    with patched(L, "_save_diary", copy_then_new_file):
        expect_kept("file appearing during the copy", repo, wt, copies=True)

    for label, where in (("late-top", "."), ("late-inner", ".claude")):
        repo, wt = leftover(label)
        real_unlink = os.unlink
        newfile = wt / where / "new.txt"

        def unlink_then_new_file(p, *a, **kw):
            real_unlink(p, *a, **kw)
            if str(p) == str(wt / ".claude" / "session-log.md"):
                newfile.write_text("fresh")

        with patched(os, "unlink", unlink_then_new_file):
            got = clean(repo)
        check(f"file appearing in '{where}' right before rmdir survives and nothing is reported",
              got == [] and newfile.is_file() and newfile.read_text() == "fresh", f"(removed={got})")
        check("...with the diary already saved",
              saved(repo, wt).is_file() and saved(repo, wt).read_bytes() == DIARY)


def case_insensitive_fs() -> bool:
    probe = SANDBOX / "case-probe"
    probe.touch()
    return (SANDBOX / "CASE-PROBE").exists()


def keep_case():
    print("keep: a live session registered under another letter case")
    if not case_insensitive_fs():
        print("  skip letter-case cases: the temp filesystem is case-sensitive")
        return
    for label, name, sub in (("casedir", "on the folder", ()),
                             ("casesub", "on a subdirectory", ("src", "deep"))):
        repo, wt = leftover(label)
        register(repo, wt.parent.joinpath(wt.name.swapcase(), *sub))
        expect_kept(f"live registry entry {name}, swapped case", repo, wt)


def keep_linked_root():
    print("keep: the repo root is passed through a symlink")
    repo, _ = leftover("linkroot", indexed=False)
    inside = repo / "sub"
    (inside / ".claude").mkdir(parents=True)
    (inside / ".claude" / "session-log.md").write_bytes(DIARY)
    age(inside / ".claude" / "session-log.md")
    L.index_register(str(inside), str(repo))
    alias = repo.parent / "rootalias"
    alias.symlink_to(repo)
    expect_kept("folder inside the main repo, root through a symlink", alias, inside)


def named_leftover(label: str, name: str):
    """Like leftover(), with the folder name chosen by the caller."""
    repo, wt = leftover(label, indexed=False)
    wt = wt.rename(repo.parent / name)
    L.index_register(str(wt), str(repo))
    return repo, wt


def remove_edges():
    print("removal: odd names, prefix sibling, dead session, occupied destination")
    for label, name in (("dashes", "---"), ("accent", "\u00e9")):
        repo, wt = named_leftover(label, name)
        clean(repo)
        base = repo / ".claude" / "rescued"
        check(f"folder {name!r}: the diary lands in rescued/unknown/",
              not wt.exists() and (base / "unknown" / "session-log.md").is_file()
              and os.listdir(base) == ["unknown"], str(rescued_listing(repo)))

    repo, wt = named_leftover("prefix", "main-wt")
    got = clean(repo)
    check("a sibling 'main-wt' next to 'main' is removed",
          got == [str(wt)] and not wt.exists(), str(got))

    repo, wt = leftover("dead")
    proc = subprocess.Popen([sys.executable, "-c", ""])
    proc.wait()
    register(repo, wt, pid=proc.pid)
    got = clean(repo)
    check("a dead session's registry entry does not keep the folder",
          got == [str(wt)] and not wt.exists(), str(got))

    repo, wt = leftover("destdir")
    saved(repo, wt).mkdir(parents=True)
    clean(repo)
    check("a directory at the destination: the copy takes the next number",
          not wt.exists() and saved(repo, wt, ".1").is_file()
          and saved(repo, wt, ".1").read_bytes() == DIARY, str(rescued_listing(repo)))


def telemetry():
    print("telemetry")
    repo, wt = leftover("event")
    clean(repo)
    events = [json.loads(line)
              for f in T.TELEMETRY_DIR.glob("events-*.jsonl")
              for line in f.read_text(encoding="utf-8").splitlines()]
    got = [(e.get("path"), e.get("by_session"), e.get("copy")) for e in events
           if e["event"] == "worktree_orphan_dir_removed" and e.get("path") == str(wt)]
    check("the removal is recorded with path, by_session and copy",
          got == [(str(wt), "newcomer", str(saved(repo, wt)))], str(got))


def dangling_destination():
    print("removal: a dangling symlink at the destination")
    repo, wt = leftover("dangling")
    target = repo.parent / "outside.md"  # its directory exists: a write would land
    saved(repo, wt).parent.mkdir(parents=True)
    saved(repo, wt).symlink_to(target)
    got = clean(repo)
    check("dangling symlink: the folder is removed",
          got == [str(wt)] and not wt.exists(), str(got))
    copy = saved(repo, wt, ".1")
    check("...the copy takes the next number, byte for byte",
          copy.is_file() and not copy.is_symlink() and copy.read_bytes() == DIARY,
          str(rescued_listing(repo)))
    check("...and nothing is written through the symlink", not os.path.lexists(target))


def late_destination():
    print("keep: the copy destination appears between the check and the write")
    repo, wt = leftover("latedest")
    dest = saved(repo, wt)
    dest.parent.mkdir(parents=True)
    dest.write_bytes(b"another diary")
    real = os.path.lexists
    asked = []

    def blind_to_dest(p):
        if str(p) == str(dest):
            asked.append(p)
            return False
        return real(p)

    with patched(os.path, "lexists", blind_to_dest):
        expect_kept("destination taken after the check", repo, wt)
    check("...the existence check of the destination was reached", len(asked) == 1, str(asked))
    check("...and the other copy is intact", dest.read_bytes() == b"another diary")


def never_raises():
    print("never raises: a step before the loop fails")
    repo, wt = leftover("prepfail")
    calls = []

    def boom(*a, **kw):
        calls.append(1)
        raise RuntimeError("boom")

    with patched(L, "read_entries", boom):
        try:
            got = clean(repo)
        except Exception as e:  # noqa: BLE001
            got = e
    check("preparation error: the failing step was reached", calls == [1], str(calls))
    check("preparation error: returns [] instead of raising", got == [], repr(got))
    check("...and keeps the folder and its diary",
          (wt / ".claude" / "session-log.md").is_file()
          and (wt / ".claude" / "session-log.md").read_bytes() == DIARY)


def hook_survives_cleanup_failure():
    print("hook process: a failing cleanup does not silence the rest of step 4")
    repo = make_repo("hookfail")
    artifact = repo / ".claude" / "rescued" / "slug" / "plan.md"
    artifact.parent.mkdir(parents=True)
    artifact.write_text("x")
    script = HOOKS / "session-registry.py"
    # The hook imports _wtlib from sys.modules, so it sees the replaced function.
    wrapper = f"""
import runpy, sys
sys.path.insert(0, {str(HOOKS)!r})
import _wtlib

def boom(*a, **kw):
    raise RuntimeError("cleanup-boom")

_wtlib.clean_orphan_worktree_dirs = boom
runpy.run_path({str(script)!r}, run_name="__main__")
"""
    payload = {"hook_event_name": "SessionStart", "session_id": "newcomer-hookfail",
               "cwd": str(repo)}
    p = subprocess.run([sys.executable, "-c", wrapper], input=json.dumps(payload),
                       cwd=str(repo), capture_output=True, text=True, timeout=120,
                       env=dict(os.environ))
    check("the replaced cleanup ran and raised", "cleanup-boom" in p.stderr, p.stderr)
    check("the hook still exits 0", p.returncode == 0, f"(rc={p.returncode}) {p.stderr}")
    ctx = (json.loads(p.stdout)["hookSpecificOutput"]["additionalContext"]
           if p.stdout.strip() else "")
    check("the later rescued-artifacts notice is still there",
          "\U0001F6DF" in ctx and "slug (1)" in ctx, repr(ctx))


def telemetry_failure():
    print("telemetry failure does not break the cleanup")
    repo, wt = leftover("emitfail")
    second = repo.parent / "wt-emitfail-2"
    (second / ".claude").mkdir(parents=True)
    (second / ".claude" / "session-log.md").write_bytes(DIARY)
    age(second / ".claude" / "session-log.md")
    L.index_register(str(second), str(repo))
    calls = []

    def boom(*a, **kw):
        calls.append(1)
        raise RuntimeError("boom")

    with patched(T, "emit", boom):
        try:
            got = clean(repo)
        except Exception as e:  # noqa: BLE001
            got = e
    check("emit failing: it was called once per removal", len(calls) == 2, str(calls))
    check("emit failing: both folders are reported as removed",
          isinstance(got, list) and sorted(got) == sorted([str(wt), str(second)]), repr(got))
    check("...and both are gone", not wt.exists() and not second.exists())


def main():
    try:
        for part in (end_to_end, rescued_counting, slugs, removal_and_copies, keep_shape,
                     keep_liveness, keep_ownership, keep_failures, bad_index_file,
                     keep_case, keep_linked_root, remove_edges, telemetry,
                     dangling_destination, late_destination, never_raises, hook_survives_cleanup_failure,
                     telemetry_failure):
            try:
                part()
            except Exception as e:  # noqa: BLE001
                check(f"{part.__name__} ran to the end", False, repr(e))
    finally:
        shutil.rmtree(SANDBOX, ignore_errors=True)
    if failures:
        print(f"\n{len(failures)} failure(s)")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
