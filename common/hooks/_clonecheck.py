"""Integrity of a clone: missing objects, `.git` in a synced folder, unpushed main.

Single source for `cepa-doctor` and the launch of `cepa run` (fb-20261205-5). On
2026-12-05 the main clone had 4 objects missing from `.git/objects/c3` since a copy
out of Insync on 09/26; the error showed in a 09/29 log and nobody saw it for two
months. A commit that is not pushed has nowhere to be restored from, so that is
checked here too.

Stdlib only; every function takes the repo path and never raises.
"""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

MISSING_RE = re.compile(r"^missing (\w+) ([0-9a-f]{40,64})\b", re.M)
SYNC_DIRS = ("Insync", "Library/CloudStorage", "Dropbox", "Library/Mobile Documents")


def _git(args, cwd, timeout=120, input_bytes=None):
    try:
        return subprocess.run(["git"] + args, cwd=str(cwd), capture_output=True,
                              timeout=timeout, input=input_bytes)
    except Exception as e:  # noqa: BLE001  (timeout, git missing, bad cwd)
        p = subprocess.CompletedProcess(args, 1, b"", str(e).encode())
        p.failed = True        # git itself did not run: not a verdict about the repo
        return p


def _text(b):
    return (b or b"").decode("utf-8", "replace")


def missing_objects(repo):
    """Shas of objects git says are missing, decided by the `missing` lines and not
    by the exit code (a stray `.DS_Store` in `.git/refs` fails fsck with none missing).
    Returns (list of shas, None) or (None, why fsck could not run)."""
    p = _git(["fsck", "--connectivity-only", "--no-dangling"], repo, timeout=300)
    out = _text(p.stdout) + "\n" + _text(p.stderr)
    found = []
    for _t, sha in MISSING_RE.findall(out):
        if sha not in found:
            found.append(sha)
    if found:
        return found, None
    # fsck did not run (timeout, no git) or died (usage 129, fatal 128): no verdict.
    # rc 1 without `missing` lines (a stray `.DS_Store` in refs) did run: intact.
    if getattr(p, "failed", False) or p.returncode >= 128:
        lines = out.strip().splitlines()
        return None, (lines[-1] if lines else f"git fsck saiu {p.returncode}")[:200]
    return [], None


def origin_url(repo):
    p = _git(["remote", "get-url", "origin"], repo, timeout=15)
    return _text(p.stdout).strip() if p.returncode == 0 else ""


def repair_from_origin(repo, shas):
    """Copies each object from a temporary bare clone of origin into the repo.
    Returns (still_missing_shas, note). Adding objects loses nothing: reversible."""
    url = origin_url(repo)
    if not url:
        return list(shas), "sem origin configurado: nada de onde copiar"
    tmp = tempfile.mkdtemp(prefix="cepa-bare-")
    try:
        bare = os.path.join(tmp, "bare.git")
        p = _git(["clone", "--bare", "-q", url, bare], repo, timeout=600)
        if p.returncode != 0:
            return list(shas), f"não consegui clonar o origin: {_text(p.stderr).strip()[:160]}"
        for sha in shas:
            t = _git(["cat-file", "-t", sha], bare, timeout=30)
            kind = _text(t.stdout).strip()
            if t.returncode != 0 or kind not in ("blob", "tree", "commit", "tag"):
                continue
            c = _git(["cat-file", kind, sha], bare, timeout=60)
            if c.returncode != 0:
                continue
            _git(["hash-object", "-w", "-t", kind, "--stdin"], repo, timeout=60,
                 input_bytes=c.stdout)
        left, _ = missing_objects(repo)
        return (left if left is not None else list(shas)), "origin consultado"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def check_objects(repo, repair=True):
    """(status, missing, note). status: ok | repaired | missing | error."""
    miss, err = missing_objects(repo)
    if miss is None:
        return "error", [], err
    if not miss:
        return "ok", [], ""
    if not repair:
        return "missing", miss, ""
    left, note = repair_from_origin(repo, miss)
    if not left:
        return "repaired", miss, ""
    return "missing", left, note


def git_dir_real(repo):
    p = _git(["rev-parse", "--path-format=absolute", "--git-common-dir"], repo, timeout=15)
    if p.returncode != 0:
        return None
    try:
        return Path(_text(p.stdout).strip()).resolve()
    except OSError:
        return None


def synced_folder(repo):
    """The sync root (e.g. ~/Insync) that holds this repo's `.git`, or None.
    HOME can be overridden through the environment (tests)."""
    gd = git_dir_real(repo)
    if gd is None:
        return None
    home = Path(os.environ.get("HOME") or os.path.expanduser("~"))
    try:
        home = home.resolve()
    except OSError:
        pass
    for d in SYNC_DIRS:
        base = home / d
        try:
            base = base.resolve()      # ~/Insync may itself be a symlink
        except OSError:
            pass
        try:
            gd.relative_to(base)
            return base
        except ValueError:
            continue
    return None


def main_branch(repo):
    p = _git(["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], repo, timeout=15)
    if p.returncode == 0 and _text(p.stdout).strip():
        return _text(p.stdout).strip().replace("refs/remotes/origin/", "")
    for cand in ("main", "master"):
        if _git(["rev-parse", "--verify", "--quiet", cand], repo, timeout=15).returncode == 0:
            return cand
    return None


def unpushed_main(repo):
    """(branch, ahead_count) or (None, reason) when it cannot be told.
    Uses the local `origin/<branch>` ref: no network."""
    if not origin_url(repo):
        return None, "sem origin"
    br = main_branch(repo)
    if not br:
        return None, "sem branch principal"
    if _git(["rev-parse", "--verify", "--quiet", f"origin/{br}"], repo, timeout=15).returncode != 0:
        return None, f"origin/{br} desconhecido"
    p = _git(["rev-list", "--count", f"origin/{br}..{br}"], repo, timeout=30)
    try:
        return br, int(_text(p.stdout).strip())
    except ValueError:
        return None, "rev-list falhou"
