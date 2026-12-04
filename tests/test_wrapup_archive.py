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
# CEPA_WRAPUP_MD lets a proof run point the text checks at a mutated copy
WRAPUP = Path(os.environ.get("CEPA_WRAPUP_MD") or REPO / "common" / "commands" / "wrap-up.md")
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

def norm(t):
    """Collapse all whitespace so a rule is held as one sentence, wrapped or not."""
    return " ".join(t.split())


def rule(name, text, phrase):
    """One instruction = one check: the whole clause, verbatim (polarity included)."""
    check(name, phrase in text, f"missing: {phrase!r}")


print("text: the sweep step sits between the plan and L2")
sweep_m = re.search(r"^### L1b?\.?[^\n]*(sweep|archive)[^\n]*$", wu, re.M | re.I)
l2_at = wu.find("### L2. Commit")
plan_at = wu.find("### 1. ")
check("a heading for the sweep step exists", sweep_m is not None)
check("it comes after step 1 and before `### L2. Commit`",
      bool(sweep_m) and 0 < plan_at < sweep_m.start() < l2_at,
      f"plan={plan_at} sweep={sweep_m and sweep_m.start()} l2={l2_at}")
step = norm(section(wu, re.escape(sweep_m.group(0)))) if sweep_m else ""
l2 = norm(section(wu, r"^### L2\. Commit"))
l8 = norm(section(wu, r"^### L8\. Report", r"\n---\n|\n## "))
step0 = norm(section(wu, r"^### 0\."))
plan = norm(section(wu, r"^### 1\. "))
purpose = norm(section(wu, r"^## Purpose", r"\n## "))
# the step-0 sweep bullet alone (the intent bullet next to it repeats one sentence)
b0 = step0.find("- **Closed-queue sweep, read-only here (never blocks):**")
b0_end = step0.find("- **Decide the path.**", b0)
sweep0 = step0[b0:b0_end] if b0 >= 0 and b0_end > b0 else ""

print("text: the step's invocation")
rule("calls the real tool, with --no-commit on the invocation line itself", step,
     'Run `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" archive --no-commit --repo .`.')
rule("--no-commit leaves the commit to the wrap-up", step,
     "`--no-commit` leaves the commit to the wrap-up.")
rule("the sweep moves closed queues still for 7 days", step,
     "moves every closed queue that has been still for 7 days to `.claude/queues/_archive/`, with its spec;")
rule("`nada a arquivar` means nothing moved, nothing more to do", step,
     "`nada a arquivar` \u2192 nothing moved, nothing more to do.")
check("the file never invokes the cepa-plan shim", "bin/cepa-plan" not in wu)

print("text: which paths the sweep staged")
rule("the sweep acts on the main clone whatever --repo says", step,
     "The sweep always acts on the main clone (`<root>`), whatever `--repo` says,")
rule("it stages what it moves in <root>'s index", step,
     "and stages what it moves in `<root>`'s index.")
rule("do not list the paths by hand: take them from the index", step,
     "so do not list the paths by hand: take them from the index.")
rule("BEFORE the sweep: record the staged set, with --no-renames", step,
     "**Before** the sweep, record the staged set of `<root>`: "
     "`git -C <root> diff --cached --name-only --no-renames`.")
rule("AFTER it: take the same list again; <paths> = second minus first", step,
     "**After** it, take the same list again. `<paths>` is what the sweep added: "
     "the second list minus the first.")
rule("why --no-renames: both the old and the new path", step,
     "`--no-renames` matters: without it git shows a move as one rename and lists only "
     "the new path, and `git commit -- <paths>` needs both the old (deleted) and the new path.")
rule("what was already staged in <root> stays out of <paths>", step,
     "Anything already staged in `<root>` before the sweep is not the sweep's "
     "and stays out of `<paths>`.")

print("text: where the moved paths get committed")
rule("decided by <root> against --show-toplevel, not by the branch name", step,
     "`<root>` against `git rev-parse --show-toplevel` (this worktree).")
rule("the branch name does not decide it", step, "so the branch name does not decide it.")
rule("<root> == this worktree: the moves go into the L2 commit", step,
     "**`<root>` equals this worktree's top level:** the moves are staged here and go "
     "into the L2 commit.")
rule("... and are not unstaged", step,
     "Do not unstage them; they are not runtime noise.")
rule("anything else: the session commit cannot carry them", step,
     "**Anything else** (a session worktree, or any other linked worktree): the moves "
     "are staged in `<root>`, another worktree, so the session commit cannot carry them.")
rule("anything else: a commit of their own in <root>, limited to <paths>", step,
     "Commit them there right away, in one commit of their own limited to `<paths>`: "
     '`git -C <root> commit -m "wrap-up: archived closed queues: <a>, <b>" -- <paths>`')
rule("that leaves <root> clean for L4 and leaves what else was staged, staged", step,
     "That leaves `<root>` clean for the `safe-exit-gate.py --check` of L4, and "
     "leaves whatever else was staged there staged.")
rule("branch of <root> may not be <base>: commit there anyway", step,
     "which may not be `<base>`. Commit there anyway:")
rule("the wrap-up does not push that commit", step, "The wrap-up does not push it.")
rule("the branch is named in the L8 line when it is not <base>", step,
     "Name the branch in the L8 line when it is not `<base>`.")

print("text: failure, discard path")
rule("a failed sweep or refused commit is one L8 line and never stops the wrap-up", step,
     "A sweep that fails (non-zero exit, exception) or a commit git refuses is one line "
     "in the L8 report and never stops the wrap-up; the moves stay staged for the next "
     "`cepa queue archive`.")
check("L1b ends with: not run on the --discard path",
      step.endswith("- Not run on the `--discard` path."), step[-80:])

print("text: L2, L8, summary line")
rule("L2: the paths L1b staged here are part of its commit, only when <root> == toplevel", l2,
     "The paths L1b staged in this worktree (only when `<root>` equals "
     "`git rev-parse --show-toplevel`) are part of this commit; `git add -u` keeps them staged.")
rule("L8: when L1b moved something, `archived: <a>, <b>`", l8,
     "when L1b moved something, `archived: <a>, <b>` (plus the spec moved along")
rule("L8: branch form when the commit landed off <base>", l8,
     "when the commit in `<root>` landed on a branch other than `<base>`, name it: "
     "`archived: <a>, <b> (committed on <branch> in <root>, not pushed by this wrap-up)`")
rule("L8: or one line saying the sweep failed", l8, "or one line saying the sweep failed")
rule("L8: nothing when nothing was archived", l8, "nothing when nothing was archived.")
rule("L1b keeps the sweep's names (and spec/verdict lines) for the L8 report", step,
     "Keep the names from its `arquivada · <name>` lines (and any line about the "
     "spec moved or decisions without a verdict) for the L8 report.")
rule("L8 is information, not a question: the shape does not change", l8,
     "This is information, not a question: the shape below does not change.")
rule("the Land summary line starts with the sweep", purpose,
     "**Land** (default) \u2014 sweep closed queues \u2192 commit \u2192 handoff "
     "\u2192 merge into integration")

print("text: step 0 and the plan")
check("step 0 has its own sweep bullet", bool(sweep0))
rule("step 0 reads the sweep with --dry-run", sweep0,
     'run `python3 "${CLAUDE_PLUGIN_ROOT}/bin/cepa-queue" archive --dry-run --repo .`')
rule("step 0 keeps the `(dry-run) arquivaria` names for the plan", sweep0,
     "(its `(dry-run) arquivaria \u00b7 <name>` lines), shown in the plan of step 1.")
rule("step 0: nada a arquivar reads as nothing to archive", sweep0,
     '`nada a arquivar` \u2192 "nothing to archive".')
rule("step 0: nothing is moved here", sweep0, "Nothing is moved here; the move is L1b.")
rule("step 0: a failure is ignored", sweep0,
     'A failure is ignored (the plan says "sweep not available").')
rule("step 0: skipped on the --discard path", sweep0, "Skip it on the `--discard` path.")
rule("the plan shows the sweep line", plan,
     "0. archive closed queues <a>, <b> (or: nothing to archive | sweep not available)")
rule("step 0's degraded path: the sweep still runs, moves follow <root>", step0,
     "The closed-queue sweep (L1b) still runs there; its moves go into the commit when "
     "`<root>` is this worktree, otherwise into a commit in `<root>`.")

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
