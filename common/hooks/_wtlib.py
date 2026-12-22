#!/usr/bin/env python3
"""Shared library for the per-session worktree system.

One physical place for everything the launcher, the session hooks, and the
worktree commands need to agree on: the session registry format, PID-based
liveness, the git-worktree scan, classification (alive / dirty / unmerged /
mergeable), the safe auto-clean rule, and conflict prediction.

Registry: each session writes `.claude/sessions/<key>.json`. `<key>` is the
claude `session_id` once known; before that, the launcher writes a claim file
keyed by a generated `claim-id`, and the SessionStart hook renames it to the
session_id (handed over via the CEPA_WT_CLAIM env var, which survives the
launcher's `exec` and is inherited by the hook subprocess).

Entry schema (all optional except session_id/pid/cwd):
  {
    "session_id": "abc...",        # or the claim-id, pre-upgrade
    "pid": 12345,                  # the claude process (liveness probe)
    "hostname": "macbook",         # PID liveness only valid on the same host
    "cwd": "/abs/worktree",        # the working tree this session runs in
    "started_at": "2026-06-11T...",
    "last_seen": "2026-06-11T...", # bumped at SessionStart, on each edit
                                   # (session-activity) and on EVERY user prompt
                                   # (session-heartbeat); entry_is_live goes
                                   # stale STALE_HOURS after the last bump
    "branch": "session/0611-1430",
    "is_session_worktree": true,   # launcher created this as an isolated wt
    "worktree_path": "/abs/repo-session-0611-1430",
    "base_branch": "main",         # fork point — where merge lands
    "base_commit": "deadbeef",
    "touched_dirs": {"billing": 12, "api": 3},  # top-level dir -> edit count
    "subject": {                   # session-subject (Tier-2) state
       "centroid": {"cache": 3, ...}, "prompts": N, "last_flag": K
    }
  }
"""

import json
import os
import re
import shutil
import socket
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import _cepaenv as E

STALE_HOURS = 24

# How long a "worktree gone" tombstone (see write_tombstone) is kept. Long
# enough for a conversation parked over a holiday to be resumed and told what
# happened to its worktree; short enough that the sessions dir does not grow.
TOMBSTONE_DAYS = 45

# Gitignored files copied into a fresh worktree by default (override via
# $CEPA_SEED or a .claude/worktree-seed file). A fresh worktree starts without
# any gitignored files (checkout only carries tracked content), so essentials
# like .env would otherwise have to be recreated by hand and get lost on discard.
DEFAULT_SEED_GLOBS = [".env", ".env.local"]


# ── time / identity ──────────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def host() -> str:
    try:
        return socket.gethostname()
    except OSError:
        return "unknown"


def pid_alive(pid) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def entry_is_live(entry: dict) -> bool:
    """Live = same host with a living PID, and not past the staleness horizon.

    Cross-host entries can't be PID-probed, so they fall back to staleness only.
    """
    same_host = entry.get("hostname") in (None, host())
    if same_host and "pid" in entry and not pid_alive(entry.get("pid")):
        return False
    stamp = entry.get("last_seen") or entry.get("started_at")
    if stamp:
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(stamp)
            if age.total_seconds() > STALE_HOURS * 3600:
                return False
        except ValueError:
            pass
    return True


# ── git plumbing ─────────────────────────────────────────────────────────

def git(args, cwd=None, timeout=15):
    """Run git; return (returncode, stdout, stderr). Never raises."""
    try:
        p = subprocess.run(
            ["git", *args], cwd=cwd, capture_output=True, text=True, timeout=timeout
        )
        return p.returncode, p.stdout.strip(), p.stderr.strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, "", str(e)


def repo_root(cwd) -> str:
    rc, out, _ = git(["rev-parse", "--show-toplevel"], cwd=cwd)
    return out if rc == 0 else ""


def main_root(cwd) -> str:
    """The MAIN worktree's root, reachable from any linked worktree.

    The session registry must be shared across every worktree of a repo, but
    each worktree has its own `.claude/`. The main worktree is the one stable
    home. `--git-common-dir` resolves to the main repo's `.git` from anywhere,
    so its parent is the main worktree root. Falls back to show-toplevel.
    """
    rc, out, _ = git(["rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd)
    if rc == 0 and out:
        common = os.path.abspath(out)
        if os.path.basename(common) == ".git":
            return os.path.dirname(common)
    return repo_root(cwd)


def session_root(cwd) -> str:
    """A raiz da worktree em que ESTA sessão roda — a âncora do estado por
    sessão gravado sob `.claude/`.

    Os hooks recebem `cwd` como o diretório CORRENTE do shell, e o diretório do
    Bash PERSISTE entre chamadas: um único `cd common/hooks` dentro de um
    comando desvia o resto da sessão inteira. Ancorar `.claude/<estado>` nesse
    valor cru grava o estado no subdiretório em que a sessão por acaso estava
    parada. Medido duas vezes neste repo (2026-08-04 e 2026-08-18): o
    `session-log.md` partiu em dois e os turnos do desvio SUMIRAM do log real —
    não era cópia, era perda, invisível ao git porque o `.gitignore` cobre
    `.claude/`. Só apareceu porque o diretório órfão saltou no `git status`.

    NÃO é o `main_root`: estado que pertence a ESTA worktree (o log da sessão,
    a baseline de build) tem de seguir a worktree, não o clone principal — ler
    o resultado de build de uma worktree como baseline de outra é a mesma
    mentira ao contrário. O `main_root` continua sendo a âncora do que é
    compartilhado entre worktrees (o registro de sessões, o plano de execução).

    Fora de um repo, devolve o próprio cwd: um hook nunca morre por isto.
    """
    root = repo_root(cwd)
    return root or os.path.abspath(str(cwd))


def is_linked_worktree(cwd) -> bool:
    """True in a worktree added with `git worktree add`, false in the main tree.

    A `session/*` branch name proves nothing: the main tree can sit on one.
    """
    rc, out, _ = git(["rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir"],
                     cwd=cwd)
    dirs = out.splitlines() if rc == 0 else []
    return len(dirs) == 2 and not same_path(dirs[0], dirs[1])


def current_branch(cwd) -> str:
    rc, out, _ = git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=cwd)
    return out if rc == 0 else ""


def current_commit(cwd) -> str:
    rc, out, _ = git(["rev-parse", "HEAD"], cwd=cwd)
    return out if rc == 0 else ""


def is_dirty(cwd) -> bool:
    rc, out, _ = git(["status", "--porcelain"], cwd=cwd)
    return rc == 0 and bool(out)


def commits_ahead(cwd, base: str, branch: str) -> int:
    """How many commits `branch` has that `base` doesn't (-1 if unknown)."""
    if not base:
        return -1
    rc, out, _ = git(["rev-list", "--count", f"{base}..{branch}"], cwd=cwd)
    try:
        return int(out) if rc == 0 else -1
    except ValueError:
        return -1


def branch_exists(cwd, branch: str) -> bool:
    if not branch:
        return False
    rc, _, _ = git(["rev-parse", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=cwd)
    return rc == 0


def is_merged(cwd, base: str, branch: str) -> bool:
    """True when branch has no commits base lacks (fully merged or empty)."""
    return commits_ahead(cwd, base, branch) == 0


def predict_conflict(root: str, base: str, branch: str):
    """Predict whether merging `branch` into `base` conflicts, WITHOUT touching
    the working tree. Uses `git merge-tree --write-tree` (git >= 2.38).

    Returns True (conflicts), False (clean), or None (couldn't tell)."""
    if not base:
        return None
    rc, _, err = git(["merge-tree", "--write-tree", base, branch], cwd=root)
    if rc == 0:
        return False
    if rc == 1:
        return True
    return None  # old git / unknown ref / error


# ── worktree label (free-text purpose) ─────────────────────────────────────
#
# A session worktree's purpose is stored as the branch's git *description*
# (`branch.<name>.description`), NOT in the per-session registry entry. The
# entry is deleted at SessionEnd, but a worktree outlives its session — so a
# label kept in the entry would vanish exactly when the next session needs it.
# The branch description is durable, branch-keyed, never touches the ref name,
# and git drops it automatically when the branch is deleted (merge/discard).

def branch_description(root: str, branch: str) -> str:
    """The free-text label attached to a session branch, or '' if none."""
    if not branch:
        return ""
    rc, out, _ = git(["config", f"branch.{branch}.description"], cwd=root)
    return out if rc == 0 else ""


def set_branch_description(root: str, branch: str, text: str) -> bool:
    """Set (or, with empty text, clear) a branch's label. Idempotent clear."""
    if not branch:
        return False
    if text:
        rc, _, _ = git(["config", f"branch.{branch}.description", text], cwd=root)
        return rc == 0
    rc, _, _ = git(["config", "--unset", f"branch.{branch}.description"], cwd=root)
    return rc in (0, 5)  # 5 = key absent → already clear


def subject_hint(entry: dict, n: int = 3) -> str:
    """Top-n subject terms from a live session's running vocabulary — a weak,
    auto-derived stand-in shown only while no human label exists. Empty once the
    session (and its centroid) is gone, which is fine: by then a label was due.
    """
    cent = (entry.get("subject") or {}).get("centroid") or {}
    if not cent:
        return ""
    return ", ".join(sorted(cent, key=lambda k: -cent[k])[:n])


def caption(label: str, hint: str) -> str:
    """Display suffix for a worktree's purpose: the human label if set (quoted),
    else a clearly-marked auto-guess from the subject vocabulary, else nothing.
    """
    if label:
        return f"“{label}”"
    if hint:
        return f"(assunto≈ {hint})"
    return ""


# ── registry ─────────────────────────────────────────────────────────────

def sessions_dir(root: str) -> Path:
    return Path(root) / ".claude" / "sessions"


def read_entries(root: str):
    """Return list of (path, entry-dict) for every registry json (claims too)."""
    out = []
    d = sessions_dir(root)
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.json")):
        if f.name.endswith(".next.json"):  # próximo passo do encadeamento, não sessão
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # ValueError: bad JSON and bad UTF-8
            continue
        if isinstance(data, dict):  # a registry entry is an object
            out.append((f, data))
    return out


def write_entry(root: str, key: str, entry: dict) -> None:
    """Atomically write `<key>.json`: temp file in the same directory (unique
    per writer, `.<key>.XXXX.tmp`, which no registry glob matches), flush +
    fsync, then os.replace. Two hooks rewriting the same entry in parallel can
    no longer leave truncated/garbled JSON; on failure the temp is removed and
    the previous file stays intact (the error propagates, as before)."""
    d = sessions_dir(root)
    d.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(d), prefix=f".{key}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps(entry, indent=2))
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, d / f"{key}.json")
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def unreadable_recent(root: str):
    """Registry files (`*.json`, not `*.next.json`) that exist but do not parse
    and whose mtime is within STALE_HOURS (the same horizon entry_is_live uses).
    Such a file is a session whose owner we cannot read: it counts as live, so
    nothing may be concluded from its absence. Older than the horizon it no
    longer protects anything. Separate from read_entries on purpose (callers do
    `e.get(...)` on every entry)."""
    out = []
    d = sessions_dir(root)
    if not d.is_dir():
        return out
    cutoff = datetime.now(timezone.utc).timestamp() - STALE_HOURS * 3600
    for f in sorted(d.glob("*.json")):
        if f.name.endswith(".next.json"):
            continue
        try:
            if isinstance(json.loads(f.read_text(encoding="utf-8")), dict):
                continue
        except (OSError, ValueError):
            pass
        try:
            if f.stat().st_mtime >= cutoff:
                out.append(f)
        except OSError:
            continue
    return out


def find_entry(root: str, key: str):
    f = sessions_dir(root) / f"{key}.json"
    if f.exists():
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return data if isinstance(data, dict) else None
    return None


def prune_dead(root: str, keep_key: str = "") -> None:
    for f, entry in read_entries(root):
        if f.stem == keep_key:
            continue
        if not entry_is_live(entry):
            # The entry is the only record of which conversation owned a
            # session worktree. Leave a tombstone first: a conversation parked
            # for days and resumed must still be able to be told that its
            # worktree went away (session-heartbeat reads it).
            write_tombstone(root, entry, reason="registry entry pruned (session looked dead)")
            try:
                f.unlink()
            except OSError:
                pass
    reap_tombstones(root)


# ── tombstones: what a removed session worktree used to be ─────────────────
#
# `.claude/sessions/<session_id>.gone` (NOT .json, so read_entries never
# mistakes it for a live session). Written when a dead entry is pruned and
# completed by auto_clean when it actually removes the worktree. Read by
# session-heartbeat on the first prompt of a resumed conversation.

def tombstone_path(root: str, key: str) -> Path:
    return sessions_dir(root) / f"{key}.gone"


def read_tombstone(root: str, key: str):
    try:
        data = json.loads(tombstone_path(root, key).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def write_tombstone(root: str, entry: dict, reason: str = "", **extra) -> None:
    """Record cwd/branch of a session worktree that may be removed. Only for
    isolated session worktrees (the only thing auto_clean removes); merges into
    an existing tombstone so the later auto_clean data adds to the earlier one.
    Never raises."""
    try:
        sid = entry.get("session_id") or ""
        wt = entry.get("worktree_path") or entry.get("cwd") or ""
        if not sid or "/" in sid or not wt or not entry.get("is_session_worktree"):
            return
        data = read_tombstone(root, sid) or {}
        data.update({
            "session_id": sid,
            "cwd": entry.get("cwd") or wt,
            "worktree_path": wt,
            "branch": entry.get("branch") or data.get("branch", ""),
            "recorded_at": data.get("recorded_at") or now_iso(),
        })
        if reason and not data.get("reason"):
            data["reason"] = reason
        data.update(extra)
        sessions_dir(root).mkdir(parents=True, exist_ok=True)
        tombstone_path(root, sid).write_text(json.dumps(data, indent=2), encoding="utf-8")
        index_register(wt, root)
    except Exception:  # noqa: BLE001 — bookkeeping never breaks the caller
        pass


def tombstone_for_path(root: str, path: str):
    """(session_id, data) of a tombstone whose worktree is `path`, else None."""
    try:
        files = sorted(sessions_dir(root).glob("*.gone"))
    except OSError:
        return None
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and same_path(data.get("worktree_path", ""), path):
            return f.stem, data
    return None


def reap_tombstones(root: str) -> None:
    cutoff = datetime.now(timezone.utc).timestamp() - TOMBSTONE_DAYS * 86400
    try:
        for f in _index_dir().glob("*.json"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
    except OSError:
        pass
    try:
        for f in sessions_dir(root).glob("*.gone"):
            try:
                if f.stat().st_mtime < cutoff:
                    f.unlink()
            except OSError:
                pass
    except OSError:
        pass


# ── worktree -> main root index ───────────────────────────────────────────
#
# The registry lives under the MAIN root, but a resumed conversation whose
# worktree was deleted has nothing but the deleted path: cwd and
# $CLAUDE_PROJECT_DIR both point at it. In the `~/cepa-worktrees/<repo>-<slug>`
# layout the worktree is a SIBLING of the main clone, so walking up from it
# never reaches the clone. A tiny index in the home dir, keyed by the worktree
# path, is what still answers "which repo was this worktree of?". Written at
# SessionStart and when a tombstone is written; looked up by session-heartbeat.

def _index_dir() -> Path:
    return Path.home() / ".claude" / "cepa-wt-index"


def _index_file(path: str) -> Path:
    import hashlib
    return _index_dir() / (hashlib.sha1(os.path.realpath(path).encode()).hexdigest() + ".json")


def index_register(wt_path: str, root: str) -> None:
    """Remember that worktree `wt_path` belongs to the repo whose main root is
    `root`. Never raises."""
    try:
        if not wt_path or not root or same_path(wt_path, root):
            return
        _index_dir().mkdir(parents=True, exist_ok=True)
        _index_file(wt_path).write_text(
            json.dumps({"worktree": os.path.realpath(wt_path), "root": root}),
            encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass


def index_lookup(path: str) -> str:
    """Main root registered for `path` or the nearest ancestor of it (cwd may
    be a subdirectory of the worktree); "" when unknown or the root is gone."""
    try:
        cur = os.path.realpath(path)
        while True:
            f = _index_file(cur)
            if f.is_file():
                root = json.loads(f.read_text(encoding="utf-8")).get("root", "")
                return root if root and os.path.isdir(root) else ""
            parent = os.path.dirname(cur)
            if parent == cur:
                return ""
            cur = parent
    except Exception:  # noqa: BLE001
        return ""


def rescue_slug(branch: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", branch or "unknown").strip("-")
    # "." and ".." would put the rescued files outside rescued/<slug>/.
    return "unknown" if slug in ("", ".", "..") else slug


def same_path(a: str, b: str) -> bool:
    try:
        return Path(a).resolve() == Path(b).resolve()
    except OSError:
        return a == b


def live_sessions_in(root: str, tree_cwd: str, exclude_key: str = ""):
    """Live entries whose cwd is `tree_cwd` (after symlink resolution)."""
    return [
        e for f, e in read_entries(root)
        if f.stem != exclude_key
        and same_path(e.get("cwd", ""), tree_cwd)
        and entry_is_live(e)
    ]


def branch_owners(root: str, branch: str, exclude_cwd: str = ""):
    """Live registry entries currently sitting on `branch`.

    A branch with a live owner is being actively worked (and possibly rewritten):
    merging it, or merging *into* it, from another session is how parallel
    sessions clobber each other. `exclude_cwd` drops the caller's own entry so a
    session never reports itself as a competing owner.
    """
    out = []
    for _, e in read_entries(root):
        if exclude_cwd and same_path(e.get("cwd", ""), exclude_cwd):
            continue
        if e.get("branch") == branch and entry_is_live(e):
            out.append(e)
    return out


# ── worktree scan / classify ─────────────────────────────────────────────

def list_worktrees(root: str):
    """Parse `git worktree list --porcelain` → [{path, branch, head}]."""
    rc, out, _ = git(["worktree", "list", "--porcelain"], cwd=root)
    if rc != 0:
        return []
    trees, cur = [], {}
    for line in out.splitlines():
        if line.startswith("worktree "):
            if cur:
                trees.append(cur)
            cur = {"path": line[len("worktree "):]}
        elif line.startswith("branch "):
            ref = line[len("branch "):]
            cur["branch"] = ref.replace("refs/heads/", "")
        elif line.startswith("HEAD "):
            cur["head"] = line[len("HEAD "):]
    if cur:
        trees.append(cur)
    return trees


def session_worktrees(root: str):
    """Worktrees on a `session/*` branch."""
    return [w for w in list_worktrees(root) if w.get("branch", "").startswith("session/")]


def age_str(stamp: str) -> str:
    if not stamp:
        return "?"
    try:
        secs = (datetime.now(timezone.utc) - datetime.fromisoformat(stamp)).total_seconds()
    except ValueError:
        return "?"
    if secs < 3600:
        return f"{int(secs // 60)}m"
    if secs < 86400:
        return f"{int(secs // 3600)}h"
    return f"{int(secs // 86400)}d"


def classify(root: str, predict=False):
    """Classify every session worktree. predict=True adds conflict prediction
    (slower — runs merge-tree per worktree).

    `alive`: a matching readable entry that entry_is_live, OR a worktree with
    no matching entry while some registry file is unreadable-but-recent (its
    owner can't be told, so it counts as live). A worktree with no entry at all
    is alive=False as before, but `dead_evidence` is False for it:
    `dead_evidence` is True only for a readable entry that is not live, or a
    tombstone (`.gone`) left by prune_dead for that worktree path. auto_clean
    removes only when not alive AND dead_evidence. `alive_reason` says why:
    entry-live | entry-dead | unreadable-registry | no-entry."""
    entries = read_entries(root)
    unreadable = unreadable_recent(root)

    def entry_for(wt):
        for _, e in entries:
            if same_path(e.get("worktree_path", "") or e.get("cwd", ""), wt["path"]):
                return e
        return {}

    result = []
    for wt in session_worktrees(root):
        e = entry_for(wt)
        branch = wt.get("branch", "")
        base = e.get("base_branch") or default_base(root)
        ahead = commits_ahead(root, base, branch)
        dirty = is_dirty(wt["path"])
        touched = e.get("touched_dirs") or {}
        if e:
            alive = entry_is_live(e)
            reason = "entry-live" if alive else "entry-dead"
            dead_evidence = not alive
        elif unreadable:
            alive, reason, dead_evidence = True, "unreadable-registry", False
        else:
            alive, reason = False, "no-entry"
            dead_evidence = tombstone_for_path(root, wt["path"]) is not None
        info = {
            "path": wt["path"],
            "branch": branch,
            "session_id": e.get("session_id", ""),
            # `git worktree list` keeps naming a branch whose ref was deleted
            # (update-ref -d, a tool that bypassed `git branch -D`). Then ahead
            # comes back -1 and, when the directory survives, `git status`
            # reports every file as staged — a branch `git branch -a` doesn't
            # know shows up as "unmerged, uncommitted changes".
            "branch_gone": not branch_exists(root, branch),
            "base": base,
            "alive": alive,
            "alive_reason": reason,
            "dead_evidence": dead_evidence,
            "dirty": dirty,
            "ahead": ahead,
            "merged": ahead == 0,
            "age": age_str(e.get("started_at", "")),
            "areas": sorted(touched, key=lambda k: -touched[k]),
            "multi_area": len(touched) > 1,
            "label": branch_description(root, branch),
            "hint": subject_hint(e),
        }
        if predict and ahead > 0:
            info["conflict"] = predict_conflict(root, base, branch)
        result.append(info)
    return result


def default_base(root: str) -> str:
    """Best guess at the integration branch when an entry didn't record one."""
    rc, out, _ = git(["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], cwd=root)
    if rc == 0 and out:
        return out.replace("refs/remotes/origin/", "")
    for cand in ("main", "master"):
        rc, _, _ = git(["rev-parse", "--verify", "--quiet", cand], cwd=root)
        if rc == 0:
            return cand
    return "main"


# ── rescuing harness artifacts before a worktree is destroyed ─────────────

# Under .claude/, what is machine state that regenerates, or that has its own
# lifecycle, and is therefore NOT worth carrying out of a dying worktree. A
# trailing slash means "this directory and everything under it". Everything
# else under .claude/ is rescued — the point of the net is the artifact we
# haven't thought of yet, so this is a denylist, never an allowlist.
RESCUE_SKIP = (
    "sessions/",          # registry, keyed by a session that is ending anyway
    "handoffs/",          # deliberately reaped when the branch lands
    "plugins/",           # installed copies of the plugins themselves
    "cepa-telemetry/",    # append-only ledger, canonical copy lives in $HOME
    "ui-proof/runs/",     # scripts fixados do gate de UI, na LOCALIZAÇÃO ANTIGA.
                          # Desde 22/08/2026 eles nascem em docs/ui-proof/runs/,
                          # versionado, e nem chegam aqui. O que sobra sob
                          # .claude/ é de árvore anterior à mudança: regenerável
                          # a partir do manifesto, e o hash fixado de lá não
                          # corresponde mais ao caminho que o agente cita no
                          # veredito. Carregar isso para outra árvore só
                          # ressuscitaria script órfão.
    "expertise",          # symlink to the canonical clone
    "last-build.json",
    "loop-state.json",    # contador do loop-budget: vale para a sessão que o
                          # produziu; carregado para outra árvore, bloquearia
                          # uma delegação por um vermelho de outro contexto
    "doctor-last-run",
    "session-log.md",
    "worktree-seed",
    "session-mode",       # modo da sessão que está acabando; resgatado, só
                          # disparava o aviso de "plans, proof and acceptance"
                          # no SessionStart seguinte (alarme falso, 26/09/2026)
    "session-intent",     # intenção da sessão que está acabando (propósito,
                          # plano, passo); vale para quem a gravou. Resgatada,
                          # a árvore nova leria um passo que não é dela.
    "settings.local.json",
    "__pycache__/",
)

# Diretórios que nunca são artefato do harness, em QUALQUER profundidade sob
# .claude/. RESCUE_SKIP é ancorada no início do caminho, então não alcança
# `.claude/ui-proof/node_modules/`: em 22/08/2026 o resgate de três worktrees
# carregou 187 arquivos de node_modules do runner do Playwright junto com 8
# artefatos de verdade, e o aviso de "204 arquivos" fez a limpeza parecer uma
# triagem quando era uma conferência de cinco minutos. Dependência se
# reinstala com um comando; nunca é o artefato em que não pensamos.
RESCUE_SKIP_ANYWHERE = (
    "node_modules",
)


def doomed_artifacts(wt_path: str):
    """Files under .claude/ that removing this worktree would destroy.

    Why this has to exist: an IGNORED file is invisible to every guard on the
    removal path. `git status --porcelain` doesn't list it, so is_dirty() reads
    clean and the WIP-autosave never fires; and `git worktree remove` deletes
    it and returns 0 even WITHOUT --force — git only refuses for content that
    is untracked *and not ignored*. So a repo whose .gitignore covers `.claude`
    (common, since it is usually someone else's repo) loses every plan, proof
    and acceptance artifact the harness wrote there, with no error anywhere.
    Verified 2026-08-10, after a WEGO execution plan evaporated exactly so.

    Walks the disk instead of parsing `git status`: when the ignore pattern is
    the directory itself, git collapses the whole tree to one `!! .claude/`
    line and never names the files. Tracked files are skipped — those live in
    a commit and survive the worktree. Returns worktree-relative paths.
    """
    base = Path(wt_path) / ".claude"
    if not base.is_dir():
        return []
    rc, out, _ = git(["ls-files", "--", ".claude"], cwd=wt_path)
    tracked = set(out.splitlines()) if rc == 0 else set()

    def skipped(tail: str) -> bool:
        return any(tail == s or tail.startswith(s if s.endswith("/") else s + "/")
                   for s in RESCUE_SKIP)

    found = []
    for dirpath, dirnames, filenames in os.walk(base):
        rel_dir = os.path.relpath(dirpath, base)
        rel_dir = "" if rel_dir == "." else rel_dir + "/"
        # Prune skipped subtrees so we never descend into e.g. plugins/.
        dirnames[:] = [d for d in dirnames
                       if d not in RESCUE_SKIP_ANYWHERE
                       and not skipped(rel_dir + d + "/")]
        for name in filenames:
            tail = rel_dir + name
            if skipped(tail):
                continue
            rel = ".claude/" + tail
            if rel not in tracked:
                found.append(rel)
    return sorted(found)


def rescue_artifacts(wt_path: str, base_root: str, branch: str):
    """Copy a dying worktree's .claude/ artifacts into the main worktree.

    Lands in .claude/rescued/<branch>/<same relative path> and never on top of
    the live file: the main worktree normally has its OWN .claude/programs/...,
    and overwriting that would trade one silent loss for another. Returns the
    worktree-relative paths actually saved.
    """
    doomed = doomed_artifacts(wt_path)
    if not doomed:
        return []
    slug = rescue_slug(branch)
    dest_root = Path(base_root) / ".claude" / "rescued" / slug
    saved = []
    for rel in doomed:
        dest = dest_root / rel[len(".claude/"):]
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            n = 1
            while dest.exists():
                dest = dest.with_name(f"{dest.name}.{n}")
                n += 1
            shutil.copy2(Path(wt_path) / rel, dest)
            saved.append(rel)
        except OSError:
            continue    # one unreadable file must not abort the whole rescue
    restore_acceptance(wt_path, base_root, doomed)
    return saved


def restore_acceptance(wt_path: str, base_root: str, doomed):
    """Put a dying worktree's `.claude/acceptance/<KEY>.yaml` back where the
    acceptance-gate looks: the MAIN clone's `.claude/acceptance/`.

    rescued/ keeps its copy too, but the gate never reads rescued/. On
    2026-09-28, closing WEGO-2283, the Done transition of four cards with a
    COMPLETE audit would have been blocked as "no audit" because their files
    sat in `.claude/rescued/until-2026-09-28-1137/acceptance/`. The audit
    describes a CARD, not a tree (see acceptance-gate.find_artifact), so it
    belongs to the clone. Main clone, not `base_root`: session-registry passes
    the tree the session came from, which may itself be a linked worktree the
    gate stops seeing once it is removed. Never overwrites: a file already in
    the clone came from another tree and may be the newer audit. Returns the
    worktree-relative paths restored.
    """
    target = Path(main_root(wt_path) or base_root) / ".claude" / "acceptance"
    restored = []
    for rel in doomed:
        parts = Path(rel).parts
        if len(parts) != 3 or parts[1] != "acceptance" or not rel.endswith(".yaml"):
            continue
        dest = target / parts[2]
        if dest.exists():
            continue
        try:
            target.mkdir(parents=True, exist_ok=True)
            shutil.copy2(Path(wt_path) / rel, dest)
            restored.append(rel)
        except OSError:
            continue
    return restored


def rescued_dirs(root: str):
    """What rescue_artifacts saved and nobody has claimed yet.

    Surfaced at SessionStart rather than reported when it happens: the two
    automatic removal paths run at SessionEnd or before the first prompt, where
    stderr goes nowhere anyone reads. Returns [(slug, file_count), ...].

    A `session-log.md` (or `.N`) directly under a slug is not counted: it is the
    diary clean_orphan_worktree_dirs saved, announced once when saved. Counting
    it would repeat a notice about plans and proof on every session.
    """
    base = Path(root) / ".claude" / "rescued"
    if not base.is_dir():
        return []
    out = []
    for d in sorted(base.iterdir()):
        if d.is_dir():
            n = sum(1 for p in d.rglob("*") if p.is_file()
                    and not (p.parent == d and _SAVED_DIARY.fullmatch(p.name)))
            if n:
                out.append((d.name, n))
    return out


def auto_clean(root: str, by_session: str = ""):
    """Remove session worktrees that are provably safe to drop:
    not alive AND clean AND (fully merged or zero commits) AND positive
    evidence the session is dead (classify's `dead_evidence`: a readable dead
    entry, or the tombstone prune_dead left for that worktree). A worktree with
    no readable registry and no tombstone is kept, as is any worktree while an
    unreadable-but-recent registry file exists. Returns names removed.

    `by_session` is the session_id that is doing the removal (the one whose
    SessionStart triggered this). Each removal emits a `worktree_auto_clean`
    telemetry event with branch, path and by_session, and completes the
    tombstone of the conversation that owned the worktree, so a resume can be
    told what happened (see write_tombstone).
    """
    removed = []
    for info in classify(root):
        if info["alive"] or info["dirty"] or not info["dead_evidence"]:
            continue
        if info["ahead"] != 0:   # has unmerged commits (or unknown) → keep
            continue
        saved = rescue_artifacts(info["path"], root, info["branch"])
        # Owner of the worktree: the live-looking registry entry if there still
        # is one, otherwise the tombstone prune_dead left behind.
        owner = info.get("session_id") or ""
        tomb = tombstone_for_path(root, info["path"])
        if not owner and tomb:
            owner = tomb[0]
        rc, _, _ = git(["worktree", "remove", info["path"]], cwd=root)
        if rc != 0:
            git(["worktree", "remove", "--force", info["path"]], cwd=root)
        git(["branch", "-D", info["branch"]], cwd=root)
        removed.append(info["branch"])
        if owner:
            write_tombstone(
                root,
                {"session_id": owner, "cwd": info["path"], "worktree_path": info["path"],
                 "branch": info["branch"], "is_session_worktree": True},
                reason="auto_clean removed the worktree",
                removed_at=now_iso(), removed_by_session=by_session,
                rescued=len(saved), rescued_dir=f".claude/rescued/{rescue_slug(info['branch'])}",
            )
        try:
            import _telemetry as T
            T.emit("worktree_auto_clean", cwd=root, branch=info["branch"],
                   path=info["path"], by_session=by_session,
                   owner_session=owner, rescued=len(saved))
        except Exception:  # noqa: BLE001 — telemetry never breaks the cleanup
            pass
    return removed


def clean_orphan_prune_markers(root: str):
    """Delete `.claude/sessions/*.prune-on-exit` markers whose target is gone.

    The marker is consumed only at SessionEnd of the SAME session_id, so a
    session that died before SessionEnd (or a worktree removed from outside)
    leaves it on disk forever. A marker is an orphan when its `session_worktree`
    directory no longer exists or its `branch` ref no longer exists. Unreadable
    markers are left alone (no guessing); live ones are kept for SessionEnd.
    Returns one short description per removed marker. Never raises.
    """
    removed = []
    try:
        markers = sorted(sessions_dir(root).glob("*.prune-on-exit"))
    except OSError:
        return removed
    for path in markers:
        try:
            data = json.loads(path.read_text())
            wt = data.get("session_worktree") if isinstance(data, dict) else None
            branch = data.get("branch") if isinstance(data, dict) else None
        except (OSError, ValueError):
            continue
        # A relative path would resolve against the hook's cwd and could
        # misjudge a live marker; wrap-up always records an absolute one.
        if not wt or not branch or not os.path.isabs(wt):
            continue
        if not os.path.isdir(wt):
            why = "worktree gone"
        elif not branch_exists(root, branch):
            why = "branch gone"
        else:
            continue
        try:
            path.unlink()
        except OSError:
            continue
        removed.append(f"{path.name[:8]} → {branch} ({why})")
    return removed


# ── leftover folders of removed worktrees ────────────────────────────────
#
# A prompt in a conversation whose worktree was removed makes session-log.py
# recreate the directory, holding only `.claude/session-log.md`.

_SAVED_DIARY = re.compile(r"session-log\.md(\.\d+)?")


def _indexed_worktrees(root: str):
    """Worktree paths the home index attributes to the repo at `root`."""
    found = set()
    for f in _index_dir().glob("*.json"):
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
            wt, owner = data["worktree"], data["root"]
            if os.path.isabs(wt) and owner and same_path(owner, root):
                found.add(wt)
        except Exception:  # noqa: BLE001 — a bad index file proves nothing
            continue
    return sorted(found)


def _within(path: str, parent: str) -> bool:
    """`path` is `parent` or inside it, after symlink resolution. Compared by
    identity on disk, not only by text: on a case-insensitive filesystem two
    spellings name the same directory. `path` itself need not exist."""
    cur, parent = os.path.realpath(path), os.path.realpath(parent)
    while True:
        if cur == parent:
            return True
        try:
            if os.path.samefile(cur, parent):
                return True
        except OSError:  # missing: an ancestor may still be `parent`
            pass
        up = os.path.dirname(cur)
        if up == cur:
            return False
        cur = up


def _only_old_diary(wt: str) -> bool:
    """The tree under `wt` is exactly `.claude/session-log.md`, no symlinks,
    and the diary was not written within STALE_HOURS. The age is the liveness
    test for a resumed conversation whose registry entry was already pruned:
    each of its prompts writes this file."""
    dot = os.path.join(wt, ".claude")
    diary = os.path.join(dot, "session-log.md")
    # realpath differs when `wt` or one of its ancestors is now a symlink.
    if os.path.islink(wt) or os.path.realpath(wt) != wt:
        return False
    if os.listdir(wt) != [".claude"] or os.path.islink(dot):
        return False
    if os.listdir(dot) != ["session-log.md"]:
        return False
    st = os.lstat(diary)
    age = datetime.now(timezone.utc).timestamp() - st.st_mtime
    return stat.S_ISREG(st.st_mode) and age > STALE_HOURS * 3600


def _save_diary(src: Path, dest_dir: Path) -> Path:
    """Copy `src` into `dest_dir` without overwriting anything: reuse a regular
    file with identical bytes, else take the first free `session-log.md[.N]`."""
    data = src.read_bytes()
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest, n = dest_dir / src.name, 0
    while os.path.lexists(dest):
        if not dest.is_symlink() and dest.is_file() and dest.read_bytes() == data:
            return dest
        n += 1
        dest = dest_dir / f"{src.name}.{n}"
    with open(dest, "xb") as f:
        f.write(data)
    return dest


def clean_orphan_worktree_dirs(root: str, by_session: str = ""):
    """Remove leftover directories of this repo's removed worktrees that hold
    nothing but the session diary, saving the diary in
    `.claude/rescued/<dir name>/` first. Candidates come only from the home
    index (positive evidence of ownership), never from a directory name. Any
    doubt keeps the folder. Returns the removed paths. Never raises.
    """
    removed = []
    try:
        trees = [w["path"] for w in list_worktrees(root)]
        # No worktree list means git failed: nothing can be ruled out.
        if not trees or unreadable_recent(root):
            return removed
        candidates = _indexed_worktrees(root)
        live = [p for _, e in read_entries(root) if entry_is_live(e)
                for p in (e.get("cwd"), e.get("worktree_path")) if p]
    except Exception:  # noqa: BLE001
        return removed
    for wt in candidates:
        try:
            if not os.path.isdir(wt) or _within(wt, root) or _within(root, wt):
                continue
            if any(_within(wt, t) or _within(t, wt)
                   for t in trees if not same_path(t, root)):
                continue
            if any(_within(p, wt) for p in live) or not _only_old_diary(wt):
                continue
            diary = Path(wt) / ".claude" / "session-log.md"
            # Without write access somewhere the delete would stop halfway.
            if not all(os.access(d, os.W_OK | os.X_OK)
                       for d in (diary.parent, wt, os.path.dirname(wt))):
                continue
            dest_dir = Path(root) / ".claude" / "rescued" / rescue_slug(os.path.basename(wt))
            if _within(str(dest_dir), wt):
                continue
            copy = _save_diary(diary, dest_dir)
            # Look again right before deleting: the copy took time.
            if copy.read_bytes() != diary.read_bytes() or not _only_old_diary(wt):
                continue
            # One entry at a time, never rmtree: rmdir refuses a directory
            # where something appeared in the meantime.
            os.unlink(diary)
            os.rmdir(diary.parent)
            os.rmdir(wt)
        except Exception:  # noqa: BLE001 — keep the folder
            continue
        removed.append(wt)
        try:
            import _telemetry as T
            T.emit("worktree_orphan_dir_removed", cwd=root, path=wt,
                   by_session=by_session, copy=str(copy))
        except Exception:  # noqa: BLE001 — telemetry never breaks the cleanup
            pass
    return removed


# ── worktree seeding ──────────────────────────────────────────────────────

# Onde o manifesto de ambiente pode estar, na ordem em que ganha. Desde
# 22/08/2026 o lugar é `docs/env.yaml`: nos projetos que usam o harness
# `.claude/` é gitignored, então um manifesto ali é invisível para o git e some
# junto com a worktree descartável da sessão — levando junto as portas, o
# comando de subida e a lista `seed:` que só quem escreveu conhecia.
# `.claude/env.yaml` segue sendo LIDO, e essa é a única mecânica que existe
# aqui: ninguém ESCREVE este arquivo, ele é declarado à mão pelo dono do
# projeto. Não há hook que possa travar um destino que nenhum agente produz —
# o que move a convenção é este leitor preferir o caminho novo, mais a
# documentação em docs/env-manifest.md.
ENV_MANIFEST_PATHS = (("docs", "env.yaml"), (".claude", "env.yaml"))


def env_manifest_path(main_root: str):
    """O manifesto de ambiente em uso, ou None. `docs/env.yaml` ganha."""
    for parts in ENV_MANIFEST_PATHS:
        p = Path(main_root).joinpath(*parts)
        if p.is_file():
            return p
    return None


def env_manifest_list(main_root: str, key: str):
    """Read a top-level list key from the project's env manifest.

    The environment manifest (see docs/env-manifest.md) is deliberately
    shallow, so this is a tolerant line parser — no pyyaml dependency.
    Supports block lists ('- item') and inline flow lists ('key: [a, b]').
    Returns [] on any problem (missing file, unreadable, malformed):
    fail-silent by design, like everything else in the seeding path.
    """
    path = env_manifest_path(main_root)
    if path is None:
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    items = []
    in_key = False
    for raw in lines:
        if raw.lstrip().startswith("#"):
            continue
        line = re.sub(r"\s#.*$", "", raw.rstrip())
        if not line.strip():
            continue
        top = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if top:
            in_key = top.group(1) == key
            val = top.group(2).strip()
            if in_key and val:
                if val.startswith("[") and val.endswith("]"):
                    items.extend(x.strip().strip("'\"")
                                 for x in val[1:-1].split(",") if x.strip())
                else:
                    items.append(val.strip("'\""))
                in_key = False
            continue
        if in_key:
            item = re.match(r"^\s+-\s*(.+)$", line)
            if item:
                items.append(item.group(1).strip().strip("'\""))
    return [i for i in items if i]


def seed_globs(main_root: str):
    """Globs of gitignored files to copy into a fresh worktree.

    Precedence: $CEPA_SEED (the old $CCW_SEED is still read;
    space/colon-separated) > .claude/worktree-seed
    (one glob per line, '#' comments) > DEFAULT_SEED_GLOBS.
    A `seed:` list in the env manifest (docs/env.yaml, or the legacy
    .claude/env.yaml — see docs/env-manifest.md) is ADDITIVE: its globs are
    appended to whichever source won, deduped.
    """
    env = E.get("CEPA_SEED", "").strip()
    if env:
        base = [g for g in re.split(r"[:\s]+", env) if g]
    else:
        base = []
        cfg = Path(main_root) / ".claude" / "worktree-seed"
        if cfg.is_file():
            try:
                lines = cfg.read_text(encoding="utf-8").splitlines()
            except OSError:
                lines = []
            base = [ln.strip() for ln in lines
                    if ln.strip() and not ln.strip().startswith("#")]
        if not base:
            base = list(DEFAULT_SEED_GLOBS)
    for g in env_manifest_list(main_root, "seed"):
        if g not in base:
            base.append(g)
    return base


def seed_worktree(main_root: str, wt_path: str):
    """Copy gitignored seed files from the main tree into a fresh worktree so it
    is usable immediately (e.g. .env).

    Copies (never symlinks) — a symlink would re-couple the worktree to the
    synced main tree, which is the very thing the relocated worktree home avoids.
    Only fills files ABSENT in the worktree, so it never clobbers tracked content
    the checkout already placed. Returns the list of copied relative paths.
    """
    copied = []
    main = Path(main_root)
    dest = Path(wt_path)
    for pattern in seed_globs(main_root):
        if pattern.startswith("/") or ".." in pattern.split("/"):
            continue  # refuse absolute or traversal patterns
        try:
            matches = sorted(main.glob(pattern))
        except (ValueError, OSError):
            continue
        for src in matches:
            if not src.is_file():
                continue
            try:
                rel = src.relative_to(main)
            except ValueError:
                continue
            tgt = dest / rel
            if tgt.exists():
                continue  # checkout already placed it — don't clobber
            try:
                tgt.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, tgt)
                copied.append(str(rel))
            except OSError:
                pass
    return copied


# ── CLI ────────────────────────────────────────────────────────────────────
# The COMMAND removal paths (worktree-merge step 7, worktree-discard step 4)
# run a raw `git worktree remove`, which skips the rescue the automatic paths
# get inside session-registry — that gap ate a 47-item triage plan on
# 2026-08-16, the first day the net was live. This entry point lets the
# command prose run the same net first:
#
#   python3 _wtlib.py rescue <worktree-path> [<branch>]
#
if __name__ == "__main__":
    import sys
    if len(sys.argv) >= 3 and sys.argv[1] == "rescue":
        wt = sys.argv[2]
        branch = (sys.argv[3] if len(sys.argv) > 3 else current_branch(wt))
        base = main_root(wt)
        if not base or os.path.realpath(base) == os.path.realpath(wt):
            print(f"rescue: refusing — {wt} resolves as the main worktree",
                  file=sys.stderr)
            sys.exit(2)
        saved = rescue_artifacts(wt, base, branch)
        if saved:
            print(f"rescued {len(saved)} artifact(s) into "
                  f"{os.path.join(base, '.claude', 'rescued')}:")
            for rel in saved:
                print(f"  {rel}")
        else:
            print("rescue: nothing under .claude/ to save")
        sys.exit(0)
    print("usage: _wtlib.py rescue <worktree-path> [<branch>]", file=sys.stderr)
    sys.exit(2)
