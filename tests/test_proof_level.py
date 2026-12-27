#!/usr/bin/env python3
"""`cepa queue proof-level <item>`: does the item have anything to prove?
(docs/spec/proof-proportional-to-risk.md, CS-1 onwards).

`none` waives the proof, so every doubtful case must print `full`: only a diff
made entirely of plain markdown (under `docs/`, at the root, or `README.md`,
and not a prompt), seen from the tree that holds the item, with nothing
uncommitted and no submodule in the index, is `none`.

The level goes alone to stdout. Every `full` also says why in one `reason:` line
on stderr: `not-plain-markdown: <path>` (CS-2); without a diff to judge,
`no-base-commit`, `unknown-commit: <base>`, `unreadable-diff` or `empty-diff`,
even with uncommitted work (CS-4); and `another-tree`, `uncommitted-work`,
`unreadable-status` or `may-hold-submodule` (CS-5). `--json` puts level, reason
(`markdown-only` for `none`) and the files of the diff in one object on stdout,
with an empty stderr (CS-5).

Against the real CLI in a throwaway git repo, with the queue file written by hand:

  - `docs/x.md` + `README.md`                    -> none
  - a non-`.md` file, a prompt, `.claude/`       -> full
  - markdown outside the allowlist               -> full
  - uncommitted work, or `git status` failing    -> full
  - any submodule, or `git ls-files` failing     -> full
  - no tree on the item, or another tree         -> full
  - a rename from .py to .md, an odd file name   -> judged by every real path
  - no base commit, unknown commit, unreadable
    or empty diff                                -> full, exit 0, reason
  - same id in several queues                    -> the reservation of this tree,
                                                    else exit 2
  - `full` because of a file of the diff         -> stderr cites it (not the plain
                                                    markdown), `(and N more)`
  - `none`                                       -> empty stderr
  - `--json`                                     -> one object, exact stdout;
                                                    exit 2 leaves stdout empty
  - `--write` on `none` (CS-6)                   -> `docs/proof/<item>.yaml` in the
                                                    tree of the item, accepted by
                                                    the guard and by `landed`
  - `--write` on `full`                          -> exit 3, nothing written
  - `--write`, id or symlink leaving docs/proof/ -> exit 2, nothing written
  - `--write` that cannot write, even halfway    -> exit 4, nothing left behind,
                                                    the old file intact
"""
import contextlib
import io
import json
import os
import resource
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

from _isolated_telemetry import isolate

isolate()

CEPA_QUEUE = Path(__file__).resolve().parent.parent / "common" / "bin" / "cepa-queue"
sys.path.insert(0, str(CEPA_QUEUE.parent.parent / "_vendor"))
import yaml  # noqa: E402  (the copy the CLI uses)
FAILURES = []


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.email=t@t", "-c",
                           "user.name=t", *args], capture_output=True, text=True,
                          check=True).stdout.strip()


def put(root, path, text="x\n"):
    p = root / path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)


def commit(root, *paths):
    """Writes each path and commits only those (the queue files stay out)."""
    for path in paths:
        put(root, path, f"{path}\n{len(path)}\n")
    git(root, "add", "-f", "--", *paths)
    git(root, "commit", "-qm", "change")


def new_repo(tmp):
    root = Path(tmp) / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    commit(root, "seed.txt")
    return root, git(root, "rev-parse", "HEAD")


def queue(root, name, base=None, ident="CS-1", status="in_progress", cwd=None,
          mode="single-track"):
    item = {"id": ident, "title": "t", "why": "w", "status": status}
    if base is not None:
        item["claimed_by"] = {"base_commit": base, "cwd": str(cwd or root)}
    write_items(root, name, [item], mode)


def write_items(root, name, items, mode="single-track"):
    # JSON is YAML.
    put(root, f".claude/queues/{name}/queue.yaml",
        json.dumps({"schema_version": 2, "mode": mode, "queue": name,
                    "items": items}))


def run(root, *args, ident="CS-1", env=None):
    return subprocess.run([sys.executable, str(CEPA_QUEUE), "proof-level", ident,
                           "--repo", str(root), *args],
                          capture_output=True, text=True, env=env)


def level(name, r, want):
    check(name, r.returncode == 0 and r.stdout == f"{want}\n",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def refused(name, r, *mentions):
    check(name, r.returncode == 2 and r.stdout == ""
          and all(m in r.stderr for m in mentions),
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def diff_level(name, want, *paths):
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, *paths)
        level(name, run(root), want)


def test_markdown_only_is_none():
    diff_level("CS-1: docs/x.md and README.md -> none", "none",
               "docs/x.md", "README.md")


def test_anything_that_is_not_plain_markdown_is_full():
    for label, path in (
            ("a .py file", "common/lib/x.py"),
            ("a test", "tests/test_x.py"),
            ("a non-.md file in docs/", "docs/ui-proof.yaml"),
            ("an agent prompt", "build-solo/agents/pair-dev.md"),
            ("a skill", "common/skills/x/SKILL.md"),
            ("a prompt directory in another case", "x/Agents/y.md"),
            ("a command", "common/commands/y.md"),
            ("a README.md under a prompt directory", "common/skills/x/README.md"),
            ("an agent prompt under docs/", "docs/agents/y.md"),
            ("a skill under docs/", "docs/skills/y.md"),
            ("a command under docs/", "docs/commands/y.md"),
            ("markdown under docs/.claude/", "docs/.claude/y.md"),
            ("CLAUDE.local.md", "CLAUDE.local.md"),
            ("AGENTS.md", "AGENTS.md"),
            ("GEMINI.md", "docs/GEMINI.md"),
            ("a CLAUDE.md under docs/", "docs/CLAUDE.md"),
            ("a topology file", "build-team/build-team-topology.md"),
            ("a topology file under docs/, other case", "docs/x-Topology.md"),
            ("an advisors prompt", "common/advisors/lenses.md"),
            ("a gauntlet prompt", "common/gauntlet/angulos.md"),
            ("the glossary", "common/glossario.md"),
            ("docs/ that is not top-level", "sub/docs/y.md"),
            ("a prompt directory under docs/, other case", "docs/Agents/y.md"),
            ("a top-level CLAUDE.md", "CLAUDE.md"),
            ("a nested CLAUDE.md", "sub/CLAUDE.md"),
            ("CLAUDE.md in another case", "sub/claude.md"),
            ("markdown under .claude/", ".claude/notes.md"),
            ("markdown under a nested .claude/", "sub/.claude/notes.md")):
        diff_level(f"{label} -> full", "full", "docs/x.md", path)


def test_each_place_of_plain_markdown_is_none():
    for label, path in (("under docs/, nested", "docs/a/b.md"),
                        ("at the root", "BACKLOG.md"),
                        ("a README.md anywhere", "common/lib/README.md")):
        diff_level(f"{label} -> none", "none", path)


def why(name, r, want):
    """`full`, exit 0, and exactly `reason: <want>` on stderr."""
    check(name, r.returncode == 0 and r.stdout == "full\n"
          and r.stderr == f"reason: {want}\n",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def reason(name, r, want):
    why(name, r, f"not-plain-markdown: {want}")


def git_failing_on(tmp, words):
    """An environment whose `git` fails when its arguments contain `words`."""
    shim = Path(tmp) / "bin" / "git"
    shim.parent.mkdir()
    shim.write_text(f'#!/bin/sh\ncase "$*" in *"{words}"*) exit 128;; esac\n'
                    f'exec "{shutil.which("git")}" "$@"\n')
    shim.chmod(0o755)
    return {**os.environ, "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"}


def claimed_item(root, claimed):
    write_items(root, "q", [{"id": "CS-1", "status": "in_progress",
                             "claimed_by": claimed}])


def one_line_diff(name, path, change, beside=(), existing=True):
    """`path` is in the base commit unless `existing` is false (then `change`
    creates it); the diff is `change` on it, plus one line more in each of
    `beside`."""
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        for other in beside:
            put(root, other, "a\n")
        if existing:
            put(root, path, "a\n")
        git(root, "add", "-f", "--", ".")
        git(root, "commit", "-qm", "base")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        for other in beside:
            put(root, other, "a\nb\n")
        change(root, path)
        git(root, "add", "-f", "-A", "--", *beside, path)
        git(root, "commit", "-qm", "one line")
        reason(name, run(root), path)


def test_one_line_outside_markdown_is_full_and_cited():
    def new(root, path):
        put(root, path)

    def gains(root, path):
        put(root, path, "a\nb\n")

    def loses(root, path):
        put(root, path, "")

    def deleted(root, path):
        (root / path).unlink()

    for path, change in (("common/lib/x.py", new), ("tests/test_x.py", gains),
                         (".claude/quick-check", loses),
                         ("docs/ui-proof.yaml", deleted)):
        one_line_diff(f"CS-2: one line in {path} ({change.__name__}) -> full, cited",
                      path, change, beside=("docs/x.md",),
                      existing=change is not new)


def test_one_line_in_a_prompt_alone_is_full_and_cited():
    def changed(root, path):
        put(root, path, "b\n")

    for path in ("build-solo/agents/pair-dev.md", "common/skills/x/SKILL.md",
                 "common/commands/y.md", "CLAUDE.md"):
        one_line_diff(f"CS-3: one line changed in {path} alone -> full, cited",
                      path, changed)


def test_reason_cites_the_first_file_and_counts_the_others():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "README.md", "docs/x.md", "tests/test_x.py", "common/lib/x.py",
               "src/y.py")
        reason("CS-2: three files outside markdown -> the first and `(and 2 more)`",
               run(root), "common/lib/x.py (and 2 more)")
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "common/lib/x.py", "src/y.py")
        reason("CS-2: two files outside markdown -> the first and `(and 1 more)`",
               run(root), "common/lib/x.py (and 1 more)")


def test_reason_stays_on_one_line():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md", "src/decisão a\nb\x1b\u2028.py")
        reason("CS-2: control characters in a name are escaped, accents kept",
               run(root), "src/decisão a\\nb\\x1b\\u2028.py")


def test_none_has_an_empty_stderr():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        r = run(root)
        check("CS-2: a `none` -> empty stderr",
              r.returncode == 0 and r.stdout == "none\n" and r.stderr == "",
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def test_prompt_directory_names_only_count_as_directories():
    diff_level("files named after the prompt directories -> none", "none",
               "docs/skills.md", "docs/commands.md")


def test_odd_file_names_are_not_quoted():
    diff_level("accent, space and newline in .md names -> none", "none",
               "docs/decisão final.md", "docs/a\nb.md")


def test_rename_from_code_to_markdown_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        commit(root, "x.py")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        git(root, "mv", "x.py", "x.md")
        git(root, "commit", "-qm", "rename")
        level("rename x.py -> x.md -> full", run(root), "full")


def test_removed_submodule_hidden_by_config_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, head = new_repo(tmp)
        git(root, "update-index", "--add", "--cacheinfo", f"160000,{head},vendor/lib")
        git(root, "commit", "-qm", "gitlink")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        put(root, "docs/x.md")
        git(root, "add", "--", "docs/x.md")
        git(root, "update-index", "--force-remove", "vendor/lib")
        git(root, "commit", "-qm", "docs, submodule removed")
        git(root, "config", "diff.ignoreSubmodules", "all")
        level("a submodule removed in the range, hidden by config -> full",
              run(root), "full")


def add_submodule(root, source, path):
    git(root, "-c", "protocol.file.allow=always", "submodule", "add", "-q",
        str(source), path)
    git(root, "commit", "-qm", "submodule")


def library(tmp, name):
    source = Path(tmp) / name
    source.mkdir()
    git(source, "init", "-q", "-b", "main", ".")
    commit(source, "lib.py")
    return source


def docs_item(root):
    """An item whose own diff is one plain markdown file."""
    queue(root, "q", git(root, "rev-parse", "HEAD"))
    commit(root, "docs/x.md")


def test_any_submodule_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        add_submodule(root, library(tmp, "lib"), "vendor/lib")
        docs_item(root)
        level("a clean submodule and a docs-only commit -> full", run(root), "full")


def test_uncommitted_work_in_a_hidden_submodule_is_full():
    def edit(root):
        put(root, "vendor/lib/lib.py", "changed\n")

    def untracked(root):
        git(root / "vendor/lib", "config", "status.showUntrackedFiles", "no")
        put(root, "vendor/lib/new.py")

    for label, dirty in (("an edit", edit), ("an untracked file", untracked)):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            add_submodule(root, library(tmp, "lib"), "vendor/lib")
            docs_item(root)
            git(root, "config", "diff.ignoreSubmodules", "all")
            dirty(root)
            level(f"{label} in a submodule hidden by config -> full", run(root), "full")


def test_uncommitted_work_in_a_nested_submodule_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        outer = library(tmp, "outer")
        add_submodule(outer, library(tmp, "inner"), "inner")
        add_submodule(root, outer, "vendor/lib")
        git(root, "-c", "protocol.file.allow=always", "submodule", "update", "-q",
            "--init", "--recursive")
        docs_item(root)
        git(root / "vendor/lib", "config", "diff.ignoreSubmodules", "all")
        put(root, "vendor/lib/inner/lib.py", "changed\n")
        level("an edit in a nested submodule hidden by config -> full",
              run(root), "full")


def test_uncommitted_work_is_said_before_a_submodule():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        add_submodule(root, library(tmp, "lib"), "vendor/lib")
        docs_item(root)
        put(root, "common/dirty.py")
        why("CS-5: a submodule and uncommitted work -> uncommitted-work", run(root),
            "uncommitted-work")


def test_unreadable_status_is_said_before_a_submodule():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        add_submodule(root, library(tmp, "lib"), "vendor/lib")
        docs_item(root)
        # `ls-files` still answers: the submodule check alone would say its own.
        why("CS-5: a submodule and `git status` fails -> unreadable-status",
            run(root, env=git_failing_on(tmp, "status --porcelain")),
            "unreadable-status")


def test_160000_in_a_file_name_is_not_a_submodule():
    diff_level("a .md file named 160000 -> none", "none",
               "docs/160000 notes.md", "docs/mode\n160000 x.md")


def test_ls_files_that_fails_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        # A `git` that fails on `ls-files --stage` only: any real index problem
        # would make `git status` answer first.
        why("`git ls-files` fails -> may-hold-submodule",
            run(root, env=git_failing_on(tmp, "ls-files --stage")),
            "may-hold-submodule")


def test_every_commit_since_the_base_counts():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "x.py")
        commit(root, "docs/x.md")
        level("code in an earlier commit of the item -> full", run(root), "full")


def test_no_base_commit_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        queue(root, "q", None, status="pending")
        # A missing base must never reach git as the revision "None".
        git(root, "tag", "None")
        commit(root, "docs/x.md")
        why("CS-4: no claimed_by -> no-base-commit", run(root), "no-base-commit")


def test_reservation_without_base_commit_is_full():
    for label, extra in (("no base_commit", {}), ("an empty base", {"base_commit": ""}),
                         ("a null base", {"base_commit": None})):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            claimed_item(root, {"cwd": str(root), **extra})
            git(root, "tag", "None")
            commit(root, "docs/x.md")
            why(f"CS-4: claimed_by with a tree and {label} -> no-base-commit",
                run(root), "no-base-commit")


def test_no_base_commit_is_said_before_the_tree():
    for label, claimed in (("no tree", {}), ("another tree", {"cwd": "/elsewhere"})):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            claimed_item(root, claimed)
            why(f"CS-4: no base and {label} -> no-base-commit", run(root),
                "no-base-commit")


def test_bad_base_commit_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        commit(root, "docs/x.md")
        put(root, "common/dirty.py")
        for label, base, shown in (
                ("a commit git cannot find", "0" * 40, "0" * 40),
                ("a tree", git(root, "rev-parse", "HEAD^{tree}"), None),
                ("a blob", git(root, "rev-parse", "HEAD:seed.txt"), None),
                ("a number", 12345, "12345"),
                ("a list", ["x"], "['x']"),
                ("a range", "HEAD..HEAD", None),
                ("control characters", "a\nb\x1b", "a\\nb\\x1b"),
                ("a NUL byte", "a\0b", "a\\x00b")):
            queue(root, "q", base)
            why(f"CS-4: {label}, with uncommitted work -> unknown-commit", run(root),
                f"unknown-commit: {shown or base}")


def test_base_is_not_looked_up_from_another_tree():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        queue(root, "q", "0" * 40, cwd="/elsewhere")
        why("CS-4: an unknown base seen from another tree -> another-tree", run(root),
            "another-tree")


def test_base_that_looks_like_an_option_is_not_run_as_one():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        queue(root, "q", "--output=pwned")
        commit(root, "docs/x.md")
        why("a base that looks like an option -> unknown-commit", run(root),
            "unknown-commit: --output=pwned")
        check("and git wrote no file", not list(root.glob("pwned*")),
              list(root.glob("pwned*")))
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        # Only `update-ref` creates such a name; it is still a revision.
        git(root, "update-ref", "refs/heads/-x", "HEAD")
        queue(root, "q", "-x")
        why("CS-4: a ref that starts with a dash is read as a revision", run(root),
            "empty-diff")


def test_claimed_by_that_is_not_a_mapping_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        claimed_item(root, "someone")
        commit(root, "docs/x.md")
        why("hand-edited claimed_by -> no-base-commit", run(root), "no-base-commit")


def test_diff_that_fails_is_not_called_empty():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        put(root, "common/dirty.py")
        why("CS-4: `git diff` fails -> unreadable-diff",
            run(root, env=git_failing_on(tmp, "diff --name-only")), "unreadable-diff")


def test_base_recorded_by_start_is_the_one_read():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        queue(root, "q", None, status="pending")
        subprocess.run([sys.executable, str(CEPA_QUEUE), "start", "q", "CS-1",
                        "--repo", str(root)], capture_output=True, check=True)
        commit(root, "docs/x.md")
        level("base recorded by `start` -> none", run(root), "none")


def test_file_name_that_is_not_utf8_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        blob = git(root, "rev-parse", "HEAD:seed.txt")
        # Through the index: macOS refuses such a name on disk.
        subprocess.run(["git", "-C", str(root), "update-index", "--index-info"],
                       input=b"100644 " + blob.encode() + b"\tdocs/\xff.md\n",
                       check=True, capture_output=True)
        git(root, "commit", "-qm", "latin-1 name")
        subprocess.run(["git", "-C", str(root), "update-index", "--skip-worktree",
                        "-z", "--stdin"], input=b"docs/\xff.md\0",
                       check=True, capture_output=True)
        why("a name git returns as invalid UTF-8 -> unreadable-diff", run(root),
            "unreadable-diff")


def test_index_name_that_is_not_utf8_outside_the_range_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        blob = git(root, "rev-parse", "HEAD:seed.txt")
        subprocess.run(["git", "-C", str(root), "update-index", "--index-info"],
                       input=b"100644 " + blob.encode() + b"\tdocs/\xff.md\n",
                       check=True, capture_output=True)
        git(root, "commit", "-qm", "latin-1 name")
        subprocess.run(["git", "-C", str(root), "update-index", "--skip-worktree",
                        "-z", "--stdin"], input=b"docs/\xff.md\0",
                       check=True, capture_output=True)
        docs_item(root)
        # The diff of the item is readable; the listing of the index is not.
        why("an index git returns as invalid UTF-8 -> may-hold-submodule", run(root),
            "may-hold-submodule")


def test_removed_file_name_that_is_not_utf8_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        blob = git(root, "rev-parse", "HEAD:seed.txt")
        subprocess.run(["git", "-C", str(root), "update-index", "--index-info"],
                       input=b"100644 " + blob.encode() + b"\tdocs/\xff.md\n",
                       check=True, capture_output=True)
        git(root, "commit", "-qm", "latin-1 name")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        # Gone from the index: only the diff of the range still names it.
        subprocess.run(["git", "-C", str(root), "update-index", "--force-remove",
                        "-z", "--stdin"], input=b"docs/\xff.md\0",
                       check=True, capture_output=True)
        git(root, "commit", "-qm", "remove it")
        why("a removed name git returns as invalid UTF-8 -> unreadable-diff",
            run(root), "unreadable-diff")


def test_empty_diff_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        why("CS-4: base == HEAD -> empty-diff", run(root), "empty-diff")
        put(root, "common/y.py")
        why("CS-4: nothing committed yet, uncommitted work -> empty-diff",
            run(root), "empty-diff")


def test_empty_diff_with_a_submodule_says_empty_diff():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        add_submodule(root, library(tmp, "lib"), "vendor/lib")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        why("CS-4: a submodule and nothing committed -> empty-diff", run(root),
            "empty-diff")


def test_another_tree_than_the_reservation_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        tree = Path(tmp) / "tree"
        git(root, "worktree", "add", "-q", "-b", "item", str(tree))
        queue(root, "q", base, cwd=tree)
        commit(tree, "docs/y.md")
        commit(root, "docs/x.md")
        level("from the reserving worktree: its docs -> none", run(tree), "none")
        level("from the main clone: not the item's work -> full", run(root), "full")


def test_reservation_without_a_tree_is_full():
    for label, extra in (("no cwd", {}), ("an empty cwd", {"cwd": ""})):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = new_repo(tmp)
            write_items(root, "q", [{"id": "CS-1", "status": "in_progress",
                                     "claimed_by": {"base_commit": base, **extra}}])
            commit(root, "docs/x.md")
            # From inside the tree: an empty path would resolve to it.
            r = subprocess.run([sys.executable, str(CEPA_QUEUE), "proof-level",
                                "CS-1"], cwd=root, capture_output=True, text=True)
            level(f"{label} -> full", r, "full")


def test_uncommitted_work_is_full():
    def untracked(root):
        put(root, "common/x.py")

    def modified(root):
        put(root, "seed.txt", "changed\n")

    def staged(root):
        put(root, "common/x.py")
        git(root, "add", "--", "common/x.py")

    def markdown(root):
        put(root, "docs/new.md")

    for label, dirty in (("an untracked .py", untracked),
                         ("a modified file", modified),
                         ("a staged file", staged),
                         ("an untracked .md", markdown)):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = new_repo(tmp)
            queue(root, "q", base)
            commit(root, "docs/x.md")
            dirty(root)
            level(f"docs committed plus {label} -> full", run(root), "full")


def test_git_status_that_fails_is_full():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        put(root, ".git/index", "not an index\n")
        level("`git status` fails (broken index) -> full", run(root), "full")
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        # Read by `git status` only: `ls-files` and `diff` still answer.
        git(root, "config", "status.relativePaths", "garbage")
        level("only `git status` fails -> full", run(root), "full")


def test_only_the_queue_of_the_item_is_not_dirt():
    with tempfile.TemporaryDirectory() as tmp:
        root = two_queues(tmp)
        # Overrides `two_queues`: queue `b` shows in `git status` again.
        exclude(root, ".claude/queues/a/")
        level("search, the reservation's queue untracked -> none", run(root), "none")
        level("--queue, same -> none", run(root, "--queue", "b"), "none")


def exclude(root, pattern):
    put(root, ".git/info/exclude", f"{pattern}\n")


def two_queues(tmp, **second):
    """CS-1 in queues `a` and `b`. The diff is markdown only since `good`, and
    holds code since `old`, so the answer tells which queue was read."""
    root, old = new_repo(tmp)
    commit(root, "x.py")
    good = git(root, "rev-parse", "HEAD")
    commit(root, "docs/x.md")
    queue(root, "a", old, status="pending")
    queue(root, "b", good, **second)
    # Both queue files are untracked, and only the one read is not dirt.
    exclude(root, ".claude/queues/")
    return root


def test_same_id_takes_the_reservation_of_this_tree():
    with tempfile.TemporaryDirectory() as tmp:
        root = two_queues(tmp)
        level("in_progress by this tree wins -> none", run(root), "none")
        level("--queue picks the other one -> full", run(root, "--queue", "a"), "full")


def test_same_id_without_a_single_reservation_is_refused():
    cases = (("reserved by another tree", {"cwd": "/elsewhere"}),
             ("reserved by nobody", {"status": "pending"}))
    for label, second in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = two_queues(tmp, **second)
            refused(f"same id, {label} -> exit 2", run(root), "a, b", "--queue")
    with tempfile.TemporaryDirectory() as tmp:
        root = two_queues(tmp)
        queue(root, "a", git(root, "rev-parse", "HEAD~1"))
        refused("same id, both reserved by this tree -> exit 2",
                run(root), "a, b", "--queue")


def test_closed_and_waves_queues_are_not_searched():
    with tempfile.TemporaryDirectory() as tmp:
        root = two_queues(tmp)
        for label, extra in (("a closed queue", {"status": "done"}),
                             ("a waves plan", {"mode": "parallel-waves"})):
            queue(root, "a", "0" * 40, **extra)
            level(f"{label} does not make the id ambiguous -> none",
                  run(root), "none")


def test_item_only_in_a_closed_queue_needs_the_flag():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base, status="done")
        commit(root, "docs/x.md")
        refused("id only in a closed queue -> exit 2", run(root), "CS-1", "--queue")
        level("--queue reads the closed queue -> none", run(root, "--queue", "q"),
              "none")


def test_numeric_id_and_non_mapping_entries():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        commit(root, "docs/x.md")
        claimed = {"base_commit": base, "cwd": str(root)}
        write_items(root, "q", ["junk", {"id": 7, "status": "in_progress",
                                         "claimed_by": claimed}])
        level("numeric id beside a non-mapping entry, searched -> none",
              run(root, ident="7"), "none")
        level("numeric id beside a non-mapping entry, --queue -> none",
              run(root, "--queue", "q", ident="7"), "none")


def test_reservation_that_names_no_tree_is_refused():
    for label, claimed in (("claimed_by a plain string", "someone"),
                           ("a reservation without cwd", {"base_commit": "x"})):
        with tempfile.TemporaryDirectory() as tmp:
            root = two_queues(tmp, cwd="/elsewhere")
            write_items(root, "a", [{"id": "CS-1", "status": "in_progress",
                                     "claimed_by": claimed}])
            refused(f"same id, {label} -> exit 2", run(root),
                    "is in several queues", "a, b", "--queue")


def test_repo_on_a_subdirectory_is_the_same_tree():
    with tempfile.TemporaryDirectory() as tmp:
        root = two_queues(tmp)
        level("--repo on a subdirectory of the reserving tree -> none",
              run(root / "docs"), "none")


def test_help_lists_it_among_the_commands_group():
    out = subprocess.run([sys.executable, str(CEPA_QUEUE), "--help"],
                         capture_output=True, text=True, check=True).stdout
    group = out.partition("used by the commands:\n")[2].partition("\noptions:")[0]
    check("help lists proof-level under `used by the commands`",
          "\n    proof-level " in f"\n{group}", out)


def as_json(name, r, level_, reason_, files):
    """Exit 0, empty stderr and exactly this object on stdout."""
    want = json.dumps({"level": level_, "reason": reason_, "files": files},
                      ensure_ascii=False, indent=2) + "\n"
    check(name, r.returncode == 0 and r.stdout == want and r.stderr == "",
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def test_json_of_markdown_only():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md", "README.md")
        as_json("CS-5: --json on docs/x.md and README.md", run(root, "--json"),
                "none", "markdown-only", ["README.md", "docs/x.md"])


def test_json_of_a_file_that_asks_for_the_proof():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md", "common/x.py")
        as_json("CS-5: --json lists every file, the plain markdown too",
                run(root, "--json"), "full", "not-plain-markdown: common/x.py",
                ["common/x.py", "docs/x.md"])


def test_json_keeps_the_real_names():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        name = "src/decisão a\nb.py"
        commit(root, name)
        as_json("CS-5: an accent and a newline round-trip; only the reason escapes",
                run(root, "--json"), "full",
                "not-plain-markdown: src/decisão a\\nb.py", [name])


def test_json_without_a_diff_has_no_files():
    cases = (
        ("no base commit", lambda root, base: queue(root, "q"), "no-base-commit"),
        ("another tree",
         lambda root, base: queue(root, "q", base, cwd="/elsewhere"), "another-tree"),
        ("no tree recorded",
         lambda root, base: claimed_item(root, {"base_commit": base}),
         "another-tree"),
        ("unknown commit", lambda root, base: queue(root, "q", "0" * 40),
         f"unknown-commit: {'0' * 40}"),
    )
    for label, reserve, want in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root, base = new_repo(tmp)
            reserve(root, base)
            commit(root, "docs/x.md")
            as_json(f"CS-5: {label} -> {want}, no files", run(root, "--json"),
                    "full", want, [])
            why(f"CS-5: {label} -> reason on stderr", run(root), want)
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        as_json("CS-5: empty diff -> no files", run(root, "--json"),
                "full", "empty-diff", [])
        commit(root, "docs/x.md")
        as_json("CS-5: unreadable diff -> no files",
                run(root, "--json", env=git_failing_on(tmp, "diff --name-only")),
                "full", "unreadable-diff", [])


def test_full_beyond_the_files_says_why_and_lists_them():
    def dirty(root, tmp):
        put(root, "common/y.py")

    def broken_status(root, tmp):
        git(root, "config", "status.relativePaths", "garbage")

    def submodule(root, tmp):
        add_submodule(root, library(tmp, "lib"), "vendor/lib")

    for change, want in ((dirty, "uncommitted-work"),
                         (broken_status, "unreadable-status"),
                         (submodule, "may-hold-submodule")):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            # The submodule goes in before the base: it is not part of the diff.
            if change is submodule:
                change(root, tmp)
            docs_item(root)
            if change is not submodule:
                change(root, tmp)
            why(f"CS-5: {want} -> reason on stderr", run(root), want)
            as_json(f"CS-5: {want} -> the files of the diff", run(root, "--json"),
                    "full", want, ["docs/x.md"])


def test_refusal_with_json_leaves_stdout_empty():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        refused("CS-5: unknown item with --json -> exit 2",
                run(root, "--json", ident="NOPE"), "no open queue has item 'NOPE'")


def test_unknown_item_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        refused("unknown item -> exit 2", run(root, ident="NOPE"),
                "no open queue has item 'NOPE'")
        refused("unknown item in --queue -> exit 2",
                run(root, "--queue", "q", ident="NOPE"), "NOPE", "q")
        refused("unknown --queue -> exit 2", run(root, "--queue", "nada"),
                "no single-track queue 'nada'")
        queue(root, "w", base, mode="parallel-waves")
        refused("--queue naming a waves plan -> exit 2", run(root, "--queue", "w"),
                "no single-track queue 'w'")


# ── CS-6: --write ───────────────────────────────────────────────────────────

GUARD = CEPA_QUEUE.parents[2] / "build-hex" / "hooks" / "proof-verdict-guard.py"


def proof(root, ident="CS-1"):
    return root / "docs" / "proof" / f"{ident}.yaml"


def read_proof(root, ident="CS-1"):
    """The written artifact parsed with the PyYAML the CLI uses, or {}."""
    if not proof(root, ident).is_file():
        return {}
    return yaml.safe_load(proof(root, ident).read_text(encoding="utf-8")) or {}


def outcome(name, r, code, out, err):
    check(name, r.returncode == code and r.stdout == out and r.stderr == err,
          f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")


def test_write_creates_the_proof_file():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md", "README.md")
        head = git(root, "rev-parse", "HEAD")
        outcome("CS-6: --write on `none` -> prints none, exit 0, empty stderr",
                run(root, "--write"), 0, "none\n", "")
        data = read_proof(root)
        check("CS-6: the keys are written in this order",
              list(data) == ["schema_version", "card", "queue", "verdict",
                             "proof_level", "reviewed_at", "base_commit",
                             "head_commit", "files", "reason"], list(data))
        when = str(data.pop("reviewed_at", ""))
        check("CS-6: the written fields, exactly (no `levels:`)",
              data == {"schema_version": 2, "card": "CS-1", "queue": "q",
                       "verdict": "proven", "proof_level": "none",
                       "base_commit": base, "head_commit": head,
                       "files": ["README.md", "docs/x.md"],
                       "reason": "markdown-only"}, data)
        stamp = datetime.fromisoformat(when) if when else None
        check("CS-6: reviewed_at is now, with its offset",
              stamp is not None and stamp.tzinfo is not None
              and abs((datetime.now(timezone.utc) - stamp).total_seconds()) < 300,
              when)
        check("CS-6: nothing else is left in docs/proof/",
              [p.name for p in proof(root).parent.glob("*")] == ["CS-1.yaml"],
              list(proof(root).parent.glob("*")))

        payload = {"tool_name": "Write", "cwd": str(root), "tool_input": {
            "file_path": str(proof(root)),
            "content": proof(root).read_text(encoding="utf-8")}}
        g = subprocess.run([sys.executable, str(GUARD)], input=json.dumps(payload),
                           capture_output=True, text=True)
        outcome("CS-6: proof-verdict-guard accepts the file", g, 0, "", "")

        put(root, ".claude/acceptance/CS-1.yaml", "status: complete\n")
        cli = SourceFileLoader("cepa_queue_cli", str(CEPA_QUEUE)).load_module()
        ready, said = cli.landed_check(root, "CS-1", "main")
        check("CS-6: the `landed` reader reads it as proven",
              ready and said.startswith("proven,"), (ready, said))


def test_write_creates_the_docs_directory():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "README.md")
        check("CS-6: the repo has no docs/ directory", not (root / "docs").exists())
        outcome("CS-6: --write without docs/ -> none, exit 0", run(root, "--write"),
                0, "none\n", "")
        check("CS-6: docs/proof/CS-1.yaml is created", proof(root).is_file())


def test_write_records_full_commit_ids():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        git(root, "tag", "start")
        queue(root, "q", "start")
        commit(root, "docs/x.md")
        run(root, "--write")
        check("CS-6: a base recorded as a ref name is written as its commit id",
              read_proof(root).get("base_commit") == base, read_proof(root))


def test_head_commit_is_the_commit_whose_diff_was_judged():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        head = git(root, "rev-parse", "HEAD")
        real = shutil.which("git")
        shim = Path(tmp) / "bin" / "git"
        shim.parent.mkdir()
        # HEAD moves to a commit with code right before the diff is read.
        shim.write_text(
            f'#!/bin/sh\ncase "$*" in *"diff --name-only"*)\n'
            f'  : > "{root}/x.py"; "{real}" -C "{root}" add x.py\n'
            f'  "{real}" -C "{root}" -c user.email=t@t -c user.name=t commit -qm x;;\n'
            f'esac\nexec "{real}" "$@"\n')
        shim.chmod(0o755)
        env = {**os.environ,
               "PATH": f"{shim.parent}{os.pathsep}{os.environ['PATH']}"}
        r = run(root, "--write", env=env)
        check("CS-6: HEAD really moved", git(root, "rev-parse", "HEAD") != head)
        data = read_proof(root)
        check("CS-6: head_commit and files are those of the judged commit",
              r.returncode == 0 and data.get("head_commit") == head
              and data.get("files") == ["docs/x.md"], (r.returncode, r.stderr, data))


def test_unreadable_head_is_an_unreadable_diff():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        # A missing head must never reach git as the revision "None".
        git(root, "branch", "None")
        why("CS-6: HEAD that git cannot resolve -> unreadable-diff",
            run(root, env=git_failing_on(tmp, "--end-of-options HEAD^{commit}")),
            "unreadable-diff")


def test_write_with_json_keeps_stdout():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base)
        commit(root, "docs/x.md")
        before = run(root, "--json")
        check("CS-6: without --write nothing is written",
              before.returncode == 0 and not (root / "docs" / "proof").exists())
        r = run(root, "--json", "--write")
        outcome("CS-6: --write --json -> the same single object, exit 0", r, 0,
                before.stdout, "")
        check("CS-6: --write --json wrote the file",
              read_proof(root).get("proof_level") == "none")


def test_write_on_full_writes_nothing_and_exits_3():
    def code(root):
        commit(root, "common/lib/x.py")

    def dirty(root):
        put(root, "common/dirty.py")

    def one_line(path, after):
        """One line of `path` changes beside docs/x.md; `after` None deletes."""
        def change(root):
            if after is None:
                (root / path).unlink()
            else:
                put(root, path, after)
            git(root, "add", "-f", "-A", "--", path)
            git(root, "commit", "-qm", "one line")
        return path, change, f"not-plain-markdown: {path}"

    for label, change, said in (
            ("a .py file", code, "not-plain-markdown: common/lib/x.py"),
            ("uncommitted work", dirty, "uncommitted-work"),
            one_line("tests/test_x.py", "a\nb\n"),
            one_line(".claude/quick-check", ""),
            one_line("docs/ui-proof.yaml", None)):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = new_repo(tmp)
            # A one-line diff starts from a file the base commit already has.
            if said.endswith(label):
                put(root, label, "a\n")
                git(root, "add", "-f", "--", label)
                git(root, "commit", "-qm", "base")
                base = git(root, "rev-parse", "HEAD")
            queue(root, "q", base)
            commit(root, "docs/x.md")
            change(root)
            outcome(f"CS-6: --write on {label} -> full, reason, exit 3",
                    run(root, "--write"), 3, "full\n", f"reason: {said}\n")
            check(f"CS-6: {label}: no file and no directory created",
                  not (root / "docs" / "proof").exists())
            r = run(root, "--json", "--write")
            check(f"CS-6: {label}: --json prints the object and exits 3",
                  r.returncode == 3 and r.stderr == ""
                  and r.stdout == run(root, "--json").stdout
                  and json.loads(r.stdout)["level"] == "full",
                  f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        put(root, "docs/proof/CS-1.yaml", "card: old\n")
        queue(root, "q", None, status="pending")
        outcome("CS-6: --write with no base commit -> exit 3", run(root, "--write"),
                3, "full\n", "reason: no-base-commit\n")
        check("CS-6: an existing file stays byte for byte",
              proof(root).read_bytes() == b"card: old\n", proof(root).read_bytes())


def test_write_replaces_the_file_of_an_older_queue():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        commit(root, "docs/proof/CS-1.yaml")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        commit(root, "docs/x.md")
        r = run(root, "--write")
        check("CS-6: a committed file of an older queue is replaced",
              r.returncode == 0 and read_proof(root).get("queue") == "q"
              and read_proof(root).get("files") == ["docs/x.md"],
              (r.returncode, r.stderr, read_proof(root)))


def test_write_quotes_odd_ids_and_file_names():
    ident = "a: b #1 'é'"
    names = ["docs/a: b #c.md", "docs/decisão\nfinal.md", "docs/{x}.md"]
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        queue(root, "q", base, ident=ident)
        commit(root, *names)
        run(root, "--write", ident=ident)
        data = read_proof(root, ident)
        check("CS-6: odd id and file names survive the YAML",
              data.get("card") == ident and data.get("files") == sorted(names), data)
        check("CS-6: accents are written as they are",
              "decisão" in proof(root, ident).read_text(encoding="utf-8"))


def test_write_goes_to_the_tree_that_holds_the_item():
    with tempfile.TemporaryDirectory() as tmp:
        root, base = new_repo(tmp)
        tree = Path(tmp) / "tree"
        git(root, "worktree", "add", "-q", "-b", "item", str(tree))
        queue(root, "q", base, cwd=tree)
        commit(tree, "docs/x.md")
        r = run(tree / "docs", "--write")
        check("CS-6: written at the root of the worktree, not in the main clone",
              r.returncode == 0 and proof(tree).is_file()
              and not (root / "docs").exists() and not (tree / "docs/docs").exists(),
              f"rc={r.returncode} err={r.stderr[-400:]!r}")


def test_write_refuses_an_id_that_leaves_docs_proof():
    for ident in ("../evil", "a/b", "a\\b", ".."):
        with tempfile.TemporaryDirectory() as tmp:
            root, base = new_repo(tmp)
            queue(root, "q", base, ident=ident)
            commit(root, "docs/x.md")
            refused(f"CS-6: id {ident!r} -> exit 2", run(root, "--write", ident=ident),
                    "points outside docs/proof/")
            check(f"CS-6: id {ident!r}: nothing written",
                  git(root, "status", "--porcelain", "--", "docs") == ""
                  and not (root / "docs" / "proof").exists())


def test_write_refuses_a_symlink_that_leaves_docs_proof():
    for label, link, target in (("the file", "docs/proof/CS-1.yaml", "seed.txt"),
                                ("docs/proof itself", "docs/proof", "elsewhere")):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            outside = Path(tmp) / target
            if label == "the file":
                outside.write_text("keep\n")
            else:
                outside.mkdir()
            (root / link).parent.mkdir(parents=True, exist_ok=True)
            (root / link).symlink_to(outside)
            git(root, "add", "--", link)
            git(root, "commit", "-qm", "link")
            queue(root, "q", git(root, "rev-parse", "HEAD"))
            commit(root, "docs/x.md")
            refused(f"CS-6: a symlink at {label} -> exit 2", run(root, "--write"),
                    "points outside docs/proof/")
            check(f"CS-6: {label}: the link and its target are untouched",
                  (root / link).is_symlink()
                  and (outside.read_text() == "keep\n" if outside.is_file()
                       else not list(outside.iterdir())))


def test_write_that_fails_says_so_and_leaves_nothing():
    for label, blocker in (("docs/proof is a file", "docs/proof"),
                           ("the target is a directory",
                            "docs/proof/CS-1.yaml/keep.txt")):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            commit(root, blocker)
            queue(root, "q", git(root, "rev-parse", "HEAD"))
            commit(root, "docs/x.md")
            r = run(root, "--write")
            check(f"CS-6: {label} -> exit 4, one clear line, no `none` on stdout",
                  r.returncode == 4 and r.stdout == ""
                  and r.stderr.startswith("could not write ")
                  and "docs/proof/CS-1.yaml" in r.stderr
                  and len(r.stderr.splitlines()) == 1,
                  f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")
            check(f"CS-6: {label}: no temporary file left",
                  git(root, "status", "--porcelain", "--untracked-files=all",
                      "--", "docs") == "",
                  git(root, "status", "--porcelain", "--untracked-files=all"))


def test_write_that_stops_halfway_keeps_the_old_file():
    def tiny_files():
        resource.setrlimit(resource.RLIMIT_FSIZE, (64, 64))

    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        commit(root, "docs/proof/CS-1.yaml")
        old = proof(root).read_bytes()
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        commit(root, "docs/x.md")
        # git must not rewrite its index under the limit.
        r = subprocess.run(
            [sys.executable, str(CEPA_QUEUE), "proof-level", "CS-1", "--repo",
             str(root), "--write"], capture_output=True, text=True,
            preexec_fn=tiny_files,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0",
                 "PYTHONDONTWRITEBYTECODE": "1"})
        check("CS-6: the write stops halfway -> exit 4",
              r.returncode == 4 and r.stdout == ""
              and r.stderr.startswith("could not write "),
              f"rc={r.returncode} out={r.stdout!r} err={r.stderr[-400:]!r}")
        check("CS-6: the old file stays byte for byte, no half-written file",
              proof(root).is_file() and proof(root).read_bytes() == old
              and [p.name for p in proof(root).parent.iterdir()] == ["CS-1.yaml"],
              list(proof(root).parent.iterdir()))


def test_write_does_not_follow_a_link_at_the_temporary_name():
    with tempfile.TemporaryDirectory() as tmp:
        root, _ = new_repo(tmp)
        outside = Path(tmp) / "outside"
        outside.write_text("keep\n")
        (root / "docs" / "proof").mkdir(parents=True)
        (root / "docs/proof/.CS-1.yaml.tmp").symlink_to(outside)
        git(root, "add", "--", "docs")
        git(root, "commit", "-qm", "link")
        queue(root, "q", git(root, "rev-parse", "HEAD"))
        commit(root, "docs/x.md")
        r = run(root, "--write")
        check("CS-6: a link at the temporary name: the outside file is untouched",
              outside.read_text() == "keep\n", outside.read_text())
        check("CS-6: a link at the temporary name: the proof is a regular file",
              r.returncode == 0 and not proof(root).is_symlink()
              and read_proof(root).get("card") == "CS-1",
              f"rc={r.returncode} err={r.stderr[-400:]!r}")


def test_write_creates_the_temporary_file_exclusively():
    """A link that shows up after the old temporary file is removed."""
    cli = SourceFileLoader("cepa_queue_cli", str(CEPA_QUEUE)).load_module()
    with tempfile.TemporaryDirectory() as tmp:
        root, outside = Path(tmp) / "tree", Path(tmp) / "outside"
        outside.write_text("keep\n")
        (root / "docs" / "proof").mkdir(parents=True)
        (root / "docs/proof/.CS-1.yaml.tmp").symlink_to(outside)
        with mock.patch.object(Path, "unlink"), \
                contextlib.redirect_stderr(io.StringIO()):
            code = cli.write_proof(root, "CS-1", {"card": "CS-1"})
        check("CS-6: a temporary name that exists is never written through",
              code == 4 and outside.read_text() == "keep\n",
              (code, outside.read_text()))


def test_write_refuses_a_circular_link_and_a_linked_docs():
    def circular(root, tmp):
        (root / "docs" / "proof").mkdir(parents=True)
        (root / "docs/proof/CS-1.yaml").symlink_to("CS-1.yaml")
        return "docs/proof/CS-1.yaml"

    def docs(root, tmp):
        (Path(tmp) / "elsewhere").mkdir()
        (root / "docs").symlink_to(Path(tmp) / "elsewhere")
        return "docs"

    for label, plant in (("a circular link at the file", circular),
                         ("a link at docs itself", docs)):
        with tempfile.TemporaryDirectory() as tmp:
            root, _ = new_repo(tmp)
            link = plant(root, tmp)
            git(root, "add", "--", link)
            git(root, "commit", "-qm", "link")
            queue(root, "q", git(root, "rev-parse", "HEAD"))
            commit(root, "README.md")
            refused(f"CS-6: {label} -> exit 2", run(root, "--write"),
                    "points outside docs/proof/")
            check(f"CS-6: {label}: the link is untouched and nothing is written",
                  (root / link).is_symlink()
                  and git(root, "status", "--porcelain", "--untracked-files=all",
                          "--", link) == ""
                  and not list((Path(tmp) / "elsewhere").glob("**/*")))


if __name__ == "__main__":
    for fn in [v for k, v in sorted(globals().items()) if k.startswith("test_")]:
        fn()
    print(f"\n{len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)
