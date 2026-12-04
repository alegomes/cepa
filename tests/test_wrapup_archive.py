#!/usr/bin/env python3
"""CS-8 of docs/spec/filas-fechadas-saem-da-vista.md: the wrap-up calls the
closed-queue sweep before the session commit.

Declared red test: `common/commands/wrap-up.md` has, BEFORE the step that commits
the session worktree (`### L2. Commit`), a step that runs the archive sweep,
orders that what it moved goes into a commit, and orders listing it in the final
report (`### L8. Report`).

Two parts:
  - text contracts over wrap-up.md (robust to rewording, red if an instruction
    is removed);
  - one real-behaviour check pinning the facts the md relies on: the sweep acts
    on the MAIN clone whatever worktree `--repo` names, so from a linked worktree
    the moves are staged in the main clone's index, and the commit the md orders
    (`git -C <root> commit -m ... -- <paths>`) leaves the main clone clean.

The spec calls the command `cepa-plan archive`; the command was renamed, the real
tool is `cepa-queue` and the wrap-up must not call the `cepa-plan` shim.

No third-party deps (the fixture writes the queue by hand) — run with
`python3 tests/test_wrapup_archive.py`.
"""

import os
import re
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
WRAPUP = REPO / "common" / "commands" / "wrap-up.md"
QUEUE = REPO / "common" / "bin" / "cepa-queue"

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", NO_COLOR="1")
failures = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok   {name}")
    else:
        print(f"  FAIL {name} {detail}")
        failures.append(name)


def section(text, start_pat, end_pat="\n### "):
    """Text from the heading matching start_pat up to the next heading."""
    m = re.search(start_pat, text, re.M)
    if not m:
        return ""
    rest = text[m.end():]
    e = re.search(end_pat, rest)
    return text[m.start():m.end() + (e.start() if e else len(rest))]


wu = WRAPUP.read_text(encoding="utf-8")

print("text: the sweep step sits between the plan and L2")
sweep_m = re.search(r"^### L1b?\.?[^\n]*(sweep|archive)[^\n]*$", wu, re.M | re.I)
l2_at = wu.find("### L2. Commit")
plan_at = wu.find("### 1. ")
check("a heading for the sweep step exists", sweep_m is not None)
check("it comes after step 1 and before `### L2. Commit`",
      bool(sweep_m) and 0 < plan_at < sweep_m.start() < l2_at,
      f"plan={plan_at} sweep={sweep_m and sweep_m.start()} l2={l2_at}")
step = section(wu, re.escape(sweep_m.group(0))) if sweep_m else ""
low = step.lower()

print("text: the step's invocation")
check("calls the real tool: bin/cepa-queue\" archive",
      'bin/cepa-queue" archive' in step)
check("with --no-commit", "--no-commit" in step)
check("the file never invokes the cepa-plan shim", "bin/cepa-plan" not in wu)

print("text: where the moved paths get committed")
check("worktree == root: the moves go into the L2 commit",
      "L2" in step and "staged" in low)
check("session worktree: a `git -C <root> commit` limited to the paths",
      "git -C <root> commit" in step and " -- " in step)
l2 = section(wu, r"^### L2\. Commit")
check("L2 itself says the paths L1b staged are part of its commit",
      "L1b" in l2 and "staged" in l2)
check("a failed sweep never stops the wrap-up",
      "fail" in low and ("never stop" in low or "never blocks" in low
                         or "does not stop" in low))
check("the step is not run on the discard path", "--discard" in step)
check("finding 1: orders the staged set of <root> before and after the sweep",
      "diff --cached" in step and "--no-renames" in step
      and "before" in low and "after" in low and "minus" in low)
check("finding 2: decides by <root> against `git rev-parse --show-toplevel`",
      "--show-toplevel" in step)

print("text: report, step 0 and the plan")
l8 = section(wu, r"^### L8\. Report", r"\n---\n|\n## ")
check("L8 orders listing the archived queues",
      "archived" in l8.lower() and "queue" in l8.lower())
check("finding 3: names the branch case (not <base>) in L1b and L8",
      "<base>" in step and "checked out" in low and "branch" in l8.lower()
      and "<base>" in l8 and "<branch>" in l8)
step0 = section(wu, r"^### 0\.")
check("step 0 reads the sweep with --dry-run",
      "cepa-queue" in step0 and "--dry-run" in step0)
plan = section(wu, r"^### 1\. ")
check("the plan shows the sweep line", "archive closed queues" in plan.lower())
check("step 0's degraded path conditions on <root>, not on the branch name alone",
      "(L1b)" in step0 and "otherwise" in step0.split("(L1b)")[1][:250])
check("step 0's degraded path says the sweep still runs",
      "sweep" in step0.lower() and "degrade" in step0.lower())

print("behaviour: the sweep from a linked worktree (facts the md relies on)")


def git(root, *args, when=None):
    env = dict(ENV)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, env=env, check=True).stdout


def sweep(wt, *args):
    return subprocess.run([sys.executable, str(QUEUE), "archive", *args, "--repo", str(wt)],
                          capture_output=True, text=True, cwd=wt, env=ENV, timeout=60)


with tempfile.TemporaryDirectory() as tmp:
    main = Path(tmp).resolve() / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main", ".")
    (main / "README").write_text("x\n")
    git(main, "add", "-A")
    git(main, "commit", "-qm", "base")
    q = main / ".claude" / "queues" / "velha"
    q.mkdir(parents=True)
    items = "".join(
        f"  - {{id: velha-{i}, title: item {i}, why: porque, status: done, "
        "blocked_by: [], human_pending: null, evidence: null}\n" for i in range(2))
    (q / "queue.yaml").write_text(
        "schema_version: 2\nmode: single-track\nqueue: velha\nsource: teste\n"
        f"items:\n{items}", encoding="utf-8")
    old = (datetime.combine(date.today() - timedelta(days=8), datetime.min.time())
           .replace(hour=12).strftime("%Y-%m-%dT%H:%M:%S"))
    git(main, "add", "-A")
    git(main, "commit", "-qm", "velha", when=old)
    wt = Path(tmp).resolve() / "session-wt"
    git(main, "worktree", "add", "-q", "-b", "session/x", str(wt))

    p = sweep(wt, "--dry-run")
    check("--dry-run prints `(dry-run) arquivaria · velha`",
          p.returncode == 0 and "(dry-run) arquivaria · velha" in p.stdout, p.stdout + p.stderr)
    check("--dry-run moves nothing", q.is_dir() and not git(main, "diff", "--cached", "--name-only").strip())

    p = sweep(wt, "--no-commit")
    check("--no-commit from the linked worktree prints `arquivada · velha`",
          p.returncode == 0 and "arquivada · velha" in p.stdout, p.stdout + p.stderr)
    check("the queue moved in the MAIN clone",
          (main / ".claude/queues/_archive/velha/queue.yaml").is_file() and not q.exists())
    staged = git(main, "diff", "--cached", "--name-only").split()
    check("the main clone's index holds the staged move", bool(staged), staged)
    check("the linked worktree is untouched (clean)", git(wt, "status", "--porcelain") == "")

    git(main, "commit", "-qm", "wrap-up: archived closed queues: velha", "--",
        ".claude/queues/velha", ".claude/queues/_archive/velha")
    check("the commit the md orders leaves the main clone clean",
          git(main, "status", "--porcelain") == "", git(main, "status", "--porcelain"))

    p = sweep(wt, "--no-commit")
    check("a second sweep says `nada a arquivar`", "nada a arquivar" in p.stdout, p.stdout)

print("behaviour: spec moves, earlier archived queue rewritten, something else staged")


def staged_set(root):
    # as the md orders: --no-renames lists both sides of a move
    return set(git(root, "diff", "--cached", "--name-only", "--no-renames").split())


def queue_yaml(name, source, status="done"):
    return ("schema_version: 2\nmode: single-track\n" f"queue: {name}\nsource: {source}\n"
            f"items:\n  - {{id: {name}-0, title: item, why: porque, status: {status}, "
            "blocked_by: [], human_pending: null, evidence: null}\n")


with tempfile.TemporaryDirectory() as tmp:
    main = Path(tmp).resolve() / "main"
    main.mkdir()
    git(main, "init", "-q", "-b", "main", ".")
    (main / "README").write_text("x\n")
    (main / "other.txt").write_text("o\n")
    git(main, "add", "-A")
    git(main, "commit", "-qm", "base", when=old)
    spec = main / "docs" / "spec" / "velha.md"
    spec.parent.mkdir(parents=True)
    spec.write_text("# Spec\n\n## Decided without asking\n- Sem veredito.\n", encoding="utf-8")
    ant = main / ".claude/queues/_archive/antiga"
    ant.mkdir(parents=True)
    (ant / "queue.yaml").write_text(queue_yaml("antiga", "docs/spec/velha.md"), encoding="utf-8")
    q = main / ".claude/queues/velha"
    q.mkdir(parents=True)
    (q / "queue.yaml").write_text(queue_yaml("velha", "docs/spec/velha.md"), encoding="utf-8")
    git(main, "add", "-A")
    git(main, "commit", "-qm", "velha", when=old)
    wt = Path(tmp).resolve() / "session-wt"
    git(main, "worktree", "add", "-q", "-b", "session/y", str(wt))

    # something unrelated already staged in <main> before the sweep
    (main / "other.txt").write_text("changed\n")
    git(main, "add", "other.txt")

    before = staged_set(main)
    p = sweep(wt, "--no-commit")
    check("the sweep moves the queue and the spec",
          "arquivada · velha" in p.stdout and "especificação movida" in p.stdout,
          p.stdout + p.stderr)
    check("it says it rewrote the source of the earlier archived queue",
          "source reescrito também em: antiga" in p.stdout, p.stdout)
    paths = sorted(staged_set(main) - before)
    check("<paths> (after minus before) includes the earlier queue's queue.yaml",
          ".claude/queues/_archive/antiga/queue.yaml" in paths, paths)
    check("<paths> lists both sides of the spec move (--no-renames)",
          "docs/spec/velha.md" in paths and "docs/spec/_archive/velha.md" in paths, paths)
    check("<paths> does not include the unrelated staged file", "other.txt" not in paths, paths)
    with_renames = set(git(main, "diff", "--cached", "--name-only", "-M").split())
    check("with rename detection the old spec path is missing: why the md says --no-renames",
          "docs/spec/velha.md" not in with_renames and "docs/spec/_archive/velha.md" in with_renames,
          with_renames)
    git(main, "commit", "-qm", "wrap-up: archived closed queues: velha", "--", *paths)
    st = git(main, "status", "--porcelain")
    check("the path-limited commit leaves nothing of the sweep dirty in the main clone",
          all(line[3:] == "other.txt" for line in st.splitlines()), st)
    check("the unrelated file is still staged, not committed",
          st.strip() == "M  other.txt"
          and "other.txt" not in git(main, "show", "--name-only", "--format=", "HEAD"), st)
    check("antiga's source now points at the archived spec",
          "docs/spec/_archive/velha.md" in (ant / "queue.yaml").read_text(encoding="utf-8"))

print()
if failures:
    print(f"{len(failures)} FAIL")
    sys.exit(1)
print("todos ok")
