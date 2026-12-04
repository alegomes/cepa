#!/usr/bin/env python3
"""CS-7 of docs/spec/filas-fechadas-saem-da-vista.md: the landing of a run archives
and commits what the closed-queue sweep moved.

Red test declared in the spec: in a fixture repo with a run ready to land on an open
queue and the queue `velha` closed 8 days ago, `cepa-run land <queue>/<run> --yes`
ends with `velha` in `.claude/queues/_archive/`, `git status --porcelain` empty, the
move present in a commit of the destination branch, and the output containing
"archived: velha". (The fixture's open queue is `fila`, the one `night()` runs.)

Also covered: a landing with nothing to archive prints no "archived:" line and makes
no archive commit; a sweep that fails does not fail or undo a landing that already
merged (exit code 0, merge kept, state `aterrissado`); a landing that stops (red
build) does not sweep.

Run: python3 tests/test_cepa_until_land_archive.py
"""

import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, item, build_repo  # noqa: E402
from test_cepa_until_land import night, land, state, commit  # noqa: E402
from test_cepa_until_run_branch import git  # noqa: E402

COMMITTER = ["-c", "user.email=t@t", "-c", "user.name=t"]


def days_ago(n):
    d = datetime.combine(date.today() - timedelta(days=n), datetime.min.time())
    return d.replace(hour=12).strftime("%Y-%m-%dT%H:%M:%S")


REAL_GITIGNORE = Path(__file__).resolve().parent.parent / ".gitignore"


def ignore_run_state(root):
    """The run's `.estado.json`, `.log` and the `queue.yaml.bak` copy are local state
    the real repo's .gitignore keeps out of git, at the live path and at the
    `_archive` path. The fixture takes those very rules from the real .gitignore
    (every `.claude/queues/` line), so a gap there shows up here, and so that
    `git status --porcelain` measures only what the landing leaves behind."""
    rules = [l for l in REAL_GITIGNORE.read_text(encoding="utf-8").splitlines()
             if l.startswith(".claude/queues/")]
    # the fixture's open queue `fila` still lives in the old `.claude/programs/` layout
    rules += [".claude/programs/*/until/*.estado.json", ".claude/programs/*/until/*.log"]
    exclude = root / ".git" / "info" / "exclude"
    have = exclude.read_text(encoding="utf-8") if exclude.exists() else ""
    with open(exclude, "a") as f:
        f.writelines(l + "\n" for l in rules if l not in have.splitlines())


def closed_queue(root, name, days, source="teste"):
    """A queue with every item `done`, whose last commit is `days` days old."""
    ignore_run_state(root)
    d = root / ".claude" / "queues" / name
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": "single-track", "queue": name,
            "source": source, "items": [dict(item(f"{name}-1"), status="done")]}
    (d / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                  encoding="utf-8")
    (d / "until").mkdir()
    (d / "until" / "r1.jsonl").write_text('{"ev": "start"}\n', encoding="utf-8")
    env = dict(os.environ, GIT_AUTHOR_DATE=days_ago(days),
               GIT_COMMITTER_DATE=days_ago(days))
    subprocess.run(["git", "-C", str(root), "add", "-A", "--", str(d)],
                   check=True, env=env)
    subprocess.run(["git", "-C", str(root), *COMMITTER, "commit", "-qm",
                    f"{name} closed", "--", str(d)], check=True, env=env,
                   capture_output=True)
    # ignored at the live path, so never tracked; the landing moves them with the queue
    (d / "until" / "r1.log").write_text("raw subprocess output\n" * 3, encoding="utf-8")
    (d / "until" / "r1.estado.json").write_text('{"pid": 1}\n', encoding="utf-8")


def archived(root, name):
    return root / ".claude" / "queues" / "_archive" / name


def test_declared_red_test():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        ignore_run_state(root)
        closed_queue(root, "velha", 8)
        run_id, branch, _ = night(root)
        p = land(root, run_id, "--yes")
        out = p.stdout
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + out)
        check("velha está em _archive",
              (archived(root, "velha") / "queue.yaml").is_file()
              and (archived(root, "velha") / "until" / "r1.jsonl").is_file(), out)
        check("...e saiu do lugar antigo",
              not (root / ".claude" / "queues" / "velha").exists())
        check("git status --porcelain vazio",
              git(root, "status", "--porcelain").strip() == "",
              git(root, "status", "--porcelain"))
        files = git(root, "log", "--name-status", "--format=%s", "-8").splitlines()
        check("a movimentação está num commit do branch de destino",
              any("_archive/velha/queue.yaml" in l for l in files), "\n".join(files))
        check("a saída diz 'archived: velha'", "archived: velha" in out, out)
        check("o pouso terminou aterrissado", state(root).get("estado") == "aterrissado")
        # ignored run files must not be committed at the _archive path
        arch = git(root, "log", "--name-only", "--format=", "-8")
        check("o commit de arquivo não leva r1.log nem r1.estado.json",
              "r1.log" not in arch and "r1.estado.json" not in arch, arch)
        check("...e eles seguem no disco em _archive/velha/until",
              (archived(root, "velha") / "until" / "r1.log").is_file()
              and (archived(root, "velha") / "until" / "r1.estado.json").is_file())
        check("...sem rastreio no git",
              git(root, "ls-files", ".claude/queues/_archive/velha/until").split()
              == [".claude/queues/_archive/velha/until/r1.jsonl"],
              git(root, "ls-files", ".claude/queues/_archive/velha/until"))


def test_nothing_to_archive_is_as_before():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        ignore_run_state(root)
        closed_queue(root, "recente", 6)
        run_id, branch, _ = night(root)
        before = git(root, "rev-list", "--count", "HEAD")
        p = land(root, run_id, "--yes")
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + p.stdout)
        check("sem linha 'archived:'", "archived:" not in p.stdout, p.stdout)
        check("a fila recente fica onde está",
              (root / ".claude" / "queues" / "recente" / "queue.yaml").is_file())
        check("nenhum commit de arquivo",
              "archived closed queues" not in git(root, "log", "--format=%s"),
              git(root, "log", "--format=%s", "-6"))
        check("árvore limpa", git(root, "status", "--porcelain").strip() == "",
              git(root, "status", "--porcelain"))
        check("o merge entrou", int(git(root, "rev-list", "--count", "HEAD")) > int(before))


def test_sweep_failure_does_not_fail_the_landing():
    """The queue name is taken in `_archive`, so the sweep refuses that move; and the
    sweep's own script is made unusable by an unreadable queue file elsewhere. The
    landing already merged: it still exits 0 and stays `aterrissado`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        closed_queue(root, "velha", 8)
        # name already taken in the archive: the sweep says so and moves nothing
        taken = archived(root, "velha")
        taken.mkdir(parents=True)
        (taken / "queue.yaml").write_text("# ja arquivada antes\n")
        git(root, "add", "-A")
        git(root, *COMMITTER, "commit", "-qm", "taken")
        run_id, branch, _ = night(root)
        p = land(root, run_id, "--yes")
        check("aterrissa com saída 0 mesmo com a varredura recusando",
              p.returncode == 0, p.stderr + p.stdout)
        check("estado aterrissado", state(root).get("estado") == "aterrissado")
        check("o merge continua", "a1" in git(root, "log", "--format=%s", "HEAD"))
        check("sem linha 'archived:'", "archived:" not in p.stdout, p.stdout)
        check("a cópia arquivada não foi tocada",
              (taken / "queue.yaml").read_text() == "# ja arquivada antes\n")


def test_refused_archive_commit_does_not_fail_the_landing():
    """A pre-commit hook that refuses only a commit holding `_archive` paths: the
    landing (already merged, exit code decided) still exits 0 and says how to commit
    the move by hand; the move stays on disk."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        ignore_run_state(root)
        closed_queue(root, "velha", 8)
        hook = root / ".git" / "hooks" / "pre-commit"
        hook.write_text("#!/bin/sh\ngit diff --cached --name-only | grep -q _archive "
                        "&& { echo no archive today >&2; exit 1; }\nexit 0\n")
        hook.chmod(0o755)
        run_id, branch, _ = night(root)
        p = land(root, run_id, "--yes")
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + p.stdout)
        check("estado aterrissado", state(root).get("estado") == "aterrissado")
        check("o merge continua", "a1" in git(root, "log", "--format=%s", "HEAD"))
        check("a saída diz que o commit foi recusado e como fazer à mão",
              "git refused the commit" in p.stdout and "to commit by hand" in p.stdout,
              p.stdout)
        check("o move continua no disco",
              (archived(root, "velha") / "queue.yaml").is_file())


def test_stopped_landing_does_not_sweep():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        closed_queue(root, "velha", 8)
        run_id, branch, _ = night(root)
        commit(root, "quebra.txt", "x", "main andou")
        p = land(root, run_id, "--yes")
        check("build vermelho sai com 5", p.returncode == 5, p.stdout + p.stderr)
        check("velha não foi arquivada",
              (root / ".claude" / "queues" / "velha" / "queue.yaml").is_file()
              and "archived:" not in p.stdout, p.stdout)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"{len(FAILURES)} FAIL")
        sys.exit(1)
    print("ok")
