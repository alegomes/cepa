#!/usr/bin/env python3
"""Later fixes of a run (CS-8 of docs/spec/tempos-do-run.md): the `hint` the
comparison of runs (`cepa run times`) shows next to the time.

A later fix of run R is a commit, outside R, whose subject starts with `fix`
(the word, any case: `fix:`, `fix!:`, `fix(x):`, `fix-up`, `Fix the ...`; not
`fixture`, `fixup!` or `fixes`), that changes or deletes a line whose last author, just before the
fix, is a commit of R. A fix that only adds lines does not count, nor a commit
without `fix`. It is a hint, not blame: git names the last one to touch the
line, so a run that only renamed code can take the count.

Which commits are R's: `git rev-list <base>..<tip>`, where `base` is the
`run_start.base` of its ledger and the tip is, in this order, the run branch
(`run_start.branch`) if it still exists, the landing tag `landed/<queue>/<run>`
(the second parent when it is the merge), or the merge commit on HEAD's history
whose subject is `Merge branch '<branch>'` (its second parent). With no base or
no tip the run cannot be linked and its count is None (shown as missing, never
as 0). Reads git only; writes nothing.
"""

import re
import subprocess

FIX = re.compile(r"fix(?!\w)", re.I)
SHA = re.compile(r"^([0-9a-f]{40}) \d+ \d+")
HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? ")


def is_fix(subject):
    return bool(FIX.match(subject or ""))


def _git(repo, *args):
    p = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args],
                       capture_output=True, text=True)
    return p.returncode, p.stdout


def _commit(repo, ref):
    code, out = _git(repo, "rev-parse", "-q", "--verify", f"{ref}^{{commit}}")
    return out.strip() if code == 0 and out.strip() else None


def _second_parent(repo, sha):
    code, out = _git(repo, "rev-list", "--parents", "-n", "1", sha)
    parts = out.split() if code == 0 else []
    return parts[2] if len(parts) >= 3 else None


def run_tip(repo, branch, tag):
    if branch:
        tip = _commit(repo, f"refs/heads/{branch}")
        if tip:
            return tip
    if tag:
        tip = _commit(repo, f"refs/tags/{tag}")
        if tip:
            return _second_parent(repo, tip) or tip
    if branch:
        code, out = _git(repo, "log", "--merges", "--format=%H%x1f%s", "HEAD")
        wanted = f"Merge branch '{branch}'"
        for line in out.splitlines() if code == 0 else []:
            sha, _, subject = line.partition("\x1f")
            if subject == wanted or subject.startswith(wanted + " into "):
                return _second_parent(repo, sha)
    return None


def run_commits(repo, base, tip):
    code, out = _git(repo, "rev-list", f"{base}..{tip}")
    return set(out.split()) if code == 0 else None


def _old_ranges(repo, sha):
    """{old path: [(start, count)]} of the lines the commit changed or deleted."""
    code, out = _git(repo, "diff", "-U0", "--no-color", "--no-ext-diff",
                     f"{sha}^", sha)
    ranges, path = {}, None
    for line in out.splitlines() if code == 0 else []:
        if line.startswith("--- "):
            path = line[6:] if line.startswith("--- a/") else None
        elif line.startswith("@@"):
            # a new file's hunk (`--- /dev/null`, no path) is `-0,0`: never kept
            m = HUNK.match(line)
            if m:
                start, count = int(m.group(1)), int(m.group(2) or 1)
                if count:
                    ranges.setdefault(path, []).append((start, count))
    return ranges


def blamed(repo, sha):
    """The commits that last wrote the lines `sha` changed or deleted."""
    found = set()
    for path, spans in _old_ranges(repo, sha).items():
        args = ["blame", "--porcelain"]
        for start, count in spans:
            args += ["-L", f"{start},+{count}"]
        code, out = _git(repo, *args, f"{sha}^", "--", path)
        if code == 0:
            found.update(m.group(1) for m in map(SHA.match, out.splitlines()) if m)
    return found


def later_fixes(repo, runs):
    """`runs`: [(target, events)]. Returns {target: count or None}."""
    result, cache = {}, {}
    for target, events in runs:
        start = next((e for e in events if e.get("evento") == "run_start"), {})
        base, branch = start.get("base"), start.get("branch")
        queue, _, run_id = target.partition("/")
        tip = run_tip(repo, branch, f"landed/{queue}/{run_id}") if base else None
        mine = run_commits(repo, base, tip) if tip else None
        if mine is None:
            result[target] = None
            continue
        code, out = _git(repo, "log", "--no-merges", "--format=%H%x1f%s",
                         f"{base}..HEAD")
        count = 0
        for line in out.splitlines() if code == 0 else []:
            sha, _, subject = line.partition("\x1f")
            if sha in mine or not is_fix(subject):
                continue
            if sha not in cache:
                cache[sha] = blamed(repo, sha)
            count += bool(cache[sha] & mine)
        result[target] = count
    return result
