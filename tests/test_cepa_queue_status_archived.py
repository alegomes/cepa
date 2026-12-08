#!/usr/bin/env python3
"""CS-5 of docs/spec/filas-fechadas-saem-da-vista.md: naming an archived queue
in a read command shows it.

Red test declared in the spec: with queue `velha` in
`.claude/queues/_archive/velha/`, `cepa-queue status velha` exits 0, lists its
items and contains "arquivada em" followed by the date of the commit that moved
it. Also covered: `--json`, the active queue winning, a move with no commit yet,
a name found nowhere, `show <fila> <id>`, and a write (`add`) restoring the
queue (CS-6).

Run: python3 tests/test_cepa_queue_status_archived.py
"""
import json
import re
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
CEPA_PLAN = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", NO_COLOR="1")


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def git(root, *args, when=None):
    env = dict(ENV)
    if when:
        env["GIT_AUTHOR_DATE"] = env["GIT_COMMITTER_DATE"] = when
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True,
                          text=True, env=env, check=True).stdout


def cli(root, *args):
    return subprocess.run([sys.executable, str(CEPA_PLAN), *args, "--repo", str(root)],
                          capture_output=True, text=True, cwd=root, env=ENV,
                          timeout=60)


def days_ago(n):
    """Noon, local time, n days before today (the date the command compares)."""
    d = datetime.combine(date.today() - timedelta(days=n), datetime.min.time())
    return d.replace(hour=12).strftime("%Y-%m-%dT%H:%M:%S")


def item(ident, status):
    return {"id": ident, "title": f"item {ident}", "why": "porque",
            "status": status, "blocked_by": [], "human_pending": None,
            "evidence": None}


def write_queue(root, name, statuses, with_until=False, mode="single-track",
                legacy=False):
    base = ".claude/programs" if legacy else ".claude/queues"
    d = Path(root) / base / name
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": mode,
            ("program" if legacy else "queue"): name, "source": "teste",
            "items": [item(f"{name}-{i}", s) for i, s in enumerate(statuses)]}
    (d / ("plan.yaml" if legacy else "queue.yaml")).write_text(
        yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
    if with_until:
        (d / "until").mkdir()
        (d / "until" / "r1.jsonl").write_text('{"ev": "start"}\n', encoding="utf-8")
    return d


def commit(root, msg, when, *paths):
    git(root, "add", "-A", "--", *(paths or ["."]))
    git(root, "commit", "-qm", msg, when=when)


def new_repo(tmp):
    root = Path(tmp) / "repo"
    root.mkdir()
    git(root, "init", "-q", ".")
    (root / "README").write_text("x\n")
    commit(root, "base", days_ago(30))
    return root


def archived(root, name):
    return Path(root) / ".claude" / "queues" / "_archive" / name


def queue_dir(root, name):
    return Path(root) / ".claude" / "queues" / name


def archived_repo(tmp, commit_move=True):
    """`velha` closed 8 days ago, moved to _archive by `cepa-queue archive`."""
    root = new_repo(tmp)
    write_queue(root, "velha", ["done", "done"])
    commit(root, "velha", days_ago(8), ".claude/queues/velha")
    args = ["archive"] + ([] if commit_move else ["--no-commit"])
    p = cli(root, *args)
    check("fixture: archive exits 0", p.returncode == 0, p.stdout + p.stderr)
    return root


def test_status_shows_archived():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        day = git(root, "log", "-1", "--format=%cs").strip()
        p = cli(root, "status", "velha")
        check("status exits 0", p.returncode == 0, p.stdout + p.stderr)
        check("lists item ids", "velha-0" in p.stdout and "velha-1" in p.stdout,
              p.stdout)
        check("says arquivada em <date>: só leitura",
              f"arquivada em {day}: só leitura" in p.stdout, p.stdout)
        check("does not promise a restore", "traz a fila de volta" not in p.stdout)
        check("shows the archive path", "_archive/velha/queue.yaml" in p.stdout,
              p.stdout)
        p = cli(root, "status", "velha", "--json")
        check("json exits 0", p.returncode == 0, p.stderr)
        d = json.loads(p.stdout)
        check("json arquivada true + date",
              d["arquivada"] is True and d["arquivada_em"] == day, p.stdout)
        p = cli(root, "show", "velha")
        check("show <fila> exits 0 with the notice",
              p.returncode == 0 and f"arquivada em {day}" in p.stdout,
              p.stdout + p.stderr)
        d = json.loads(cli(root, "show", "velha", "--json").stdout)
        check("show --json arquivada true + date",
              d["arquivada"] is True and d["arquivada_em"] == day)
        p = cli(root, "show", "velha", "velha-0")
        check("show <fila> <id> exits 0", p.returncode == 0, p.stderr)
        check("show <fila> <id> has the notice and the item",
              f"arquivada em {day}" in p.stdout and "velha-0" in p.stdout,
              p.stdout)
        p = cli(root, "show", "velha", "velha-0", "--json")
        check("show <fila> <id> --json exits 0", p.returncode == 0, p.stderr)
        d = json.loads(p.stdout)
        check("show <fila> <id> --json arquivada true + date",
              d.get("arquivada") is True and d.get("arquivada_em") == day,
              p.stdout)
        # CS-6 changed this: a write on the archived name no longer refuses, it
        # restores the queue (details in test_cepa_queue_restore_archived.py)
        p = cli(root, "add", "velha", "x", "--title", "t", "--why", "w")
        check("add on the archived name restores the queue (CS-6)",
              p.returncode == 0 and "restaurada do arquivo" in p.stdout
              and (queue_dir(root, "velha") / "queue.yaml").is_file()
              and not archived(root, "velha").exists(),
              p.stdout + p.stderr)


def test_active_has_no_notice_and_wins():
    with tempfile.TemporaryDirectory() as tmp:
        root = new_repo(tmp)
        write_queue(root, "viva", ["pending"])
        commit(root, "viva", days_ago(1), ".claude/queues/viva")
        p = cli(root, "status", "viva")
        check("active: exits 0, no notice",
              p.returncode == 0 and "arquivada" not in p.stdout, p.stdout)
        d = json.loads(cli(root, "status", "viva", "--json").stdout)
        check("active json: arquivada false/null",
              d["arquivada"] is False and d["arquivada_em"] is None)
        # both exist: the active one wins
        arch = archived(root, "viva")
        arch.mkdir(parents=True)
        plan = yaml.safe_load((queue_dir(root, "viva") / "queue.yaml").read_text())
        plan["items"] = [item("so-no-arquivo", "done")]
        (arch / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True))
        p = cli(root, "status", "viva")
        check("both exist: active wins",
              p.returncode == 0 and "viva-0" in p.stdout
              and "so-no-arquivo" not in p.stdout and "arquivada" not in p.stdout,
              p.stdout)


def test_uncommitted_move():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, commit_move=False)
        p = cli(root, "status", "velha")
        check("uncommitted: exits 0", p.returncode == 0, p.stderr)
        check("uncommitted: 'ainda sem commit'",
              "ainda sem commit" in p.stdout and "arquivada em" not in p.stdout,
              p.stdout)
        d = json.loads(cli(root, "status", "velha", "--json").stdout)
        check("uncommitted json: arquivada true, date null",
              d["arquivada"] is True and d["arquivada_em"] is None)


def test_unknown_name():
    with tempfile.TemporaryDirectory() as tmp:
        root = new_repo(tmp)
        p = cli(root, "status", "nada")
        check("unknown: exit 2 + 'não existe'",
              p.returncode == 2 and "não existe" in p.stderr, p.stderr)


def test_screen_mode_keeps_the_notice():
    """The styled screen (CEPA_COLOR=always forces it with no terminal) draws
    the status through its own renderer; the notice has to survive it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        day = git(root, "log", "-1", "--format=%cs").strip()
        env = {k: v for k, v in ENV.items() if k != "NO_COLOR"}
        env["CEPA_COLOR"] = "always"
        p = subprocess.run([sys.executable, str(CEPA_PLAN), "status", "velha",
                            "--repo", str(root)], capture_output=True,
                           text=True, cwd=root, env=env, timeout=60)
        check("screen mode: exits 0", p.returncode == 0, p.stderr)
        check("screen mode: really styled", "\033[" in p.stdout, p.stdout)
        check("screen mode: notice with the date",
              f"arquivada em {day}: só leitura"
              in re.sub(r"\033\[[0-9;]*m", "", p.stdout), p.stdout)


def main():
    for t in (test_status_shows_archived, test_active_has_no_notice_and_wins,
              test_uncommitted_move, test_unknown_name,
              test_screen_mode_keeps_the_notice):
        print(t.__name__)
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} failed: {FAILURES}")
        return 1
    print("\nall ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
