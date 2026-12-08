#!/usr/bin/env python3
"""CS-6 of docs/spec/filas-fechadas-saem-da-vista.md: a write command naming an
archived queue brings the folder and its spec back before writing.

Red test declared in the spec: with `velha` in `.claude/queues/_archive/velha/`
(with until/r1.jsonl) and its spec in `docs/spec/_archive/velha.md`,
`cepa-queue add velha N-1 --title "novo"` exits 0; afterwards
`.claude/queues/velha/queue.yaml` holds the old items plus N-1 and a `source:`
starting with docs/spec/velha.md, until/r1.jsonl and docs/spec/velha.md exist,
`_archive/velha/` does not, and the output says "restaurada do arquivo".

Also covered: refusals restore nothing, `write` merging with the archived items,
`write --dry-run`, `--from-spec` of the archived spec (either path typed), the
commit of `add` (whole move, clean tree, unrelated changes left alone, repo that
ignores `.claude/`), `write` leaving the move staged, other archived queues
citing the same spec, destination conflict, missing spec, Epic source, the
active queue winning and a failed spec move leaving the queue restored.

Run: python3 tests/test_cepa_queue_restore_archived.py
"""
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []
ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t", NO_COLOR="1")
RESTORED = "restaurada do arquivo"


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
    return subprocess.run([sys.executable, str(CEPA_QUEUE), *args, "--repo", str(root)],
                          capture_output=True, text=True, cwd=root, env=ENV,
                          timeout=60)


def days_ago(n):
    d = datetime.combine(date.today() - timedelta(days=n), datetime.min.time())
    return d.replace(hour=12).strftime("%Y-%m-%dT%H:%M:%S")


def item(ident, status, **extra):
    base = {"id": ident, "title": f"item {ident}", "why": "porque",
            "status": status, "blocked_by": [], "human_pending": None,
            "evidence": None}
    base.update(extra)
    return base


def write_queue(root, name, items, source="teste"):
    d = Path(root) / ".claude" / "queues" / name
    d.mkdir(parents=True)
    plan = {"schema_version": 2, "mode": "single-track", "queue": name,
            "source": source, "items": items}
    (d / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                  encoding="utf-8")
    (d / "until").mkdir()
    (d / "until" / "r1.jsonl").write_text('{"ev": "start"}\n', encoding="utf-8")


SPEC = """# Especificação: x

## Critérios de sucesso

### CS-1: primeiro
**Surface:** cli
**Red test:** falha hoje.

### CS-2: segundo
**Surface:** cli
**Red test:** falha hoje.
"""


def write_spec(root, slug, text=SPEC):
    p = Path(root) / "docs" / "spec" / f"{slug}.md"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")


def commit(root, msg, when, *paths):
    git(root, "add", "-A", "--", *(paths or ["."]))
    git(root, "commit", "-qm", msg, when=when)


LIVE_LOG_IGNORE = ".claude/queues/*/until/*.log\n"
ARCHIVE_LOG_IGNORE = ".claude/queues/_archive/*/until/*.log\n"


def new_repo(tmp, ignore_claude=False, gitignore=None):
    root = Path(tmp) / "repo"
    root.mkdir()
    git(root, "init", "-q", ".")
    (root / "README").write_text("x\n")
    if ignore_claude:
        (root / ".gitignore").write_text(".claude/\n")
    elif gitignore:
        (root / ".gitignore").write_text(gitignore)
    commit(root, "base", days_ago(30))
    return root


def qdir(root, name):
    return Path(root) / ".claude" / "queues" / name


def adir(root, name):
    return Path(root) / ".claude" / "queues" / "_archive" / name


def plan_of(root, name):
    return yaml.safe_load((qdir(root, name) / "queue.yaml").read_text())


def tracked_add(root, *paths):
    git(root, "add", "-f", "-A", "--", *paths)


def archived_repo(tmp, extra_queue=None, ignore_claude=False, source=None,
                  use_archive_cmd=True, spec=True, gitignore=None,
                  run_log=False, tracked_log=False):
    """`velha` (2 done items, until/r1.jsonl, spec docs/spec/velha.md) closed 8
    days ago and moved by the real `archive` command (or by git mv when the repo
    ignores `.claude/`, where `archive` cannot stage the new path)."""
    root = new_repo(tmp, ignore_claude, gitignore)
    items = [item("v-1", "done", evidence="feito", sem_epic=True),
             item("v-2", "done", human_pending=None)]
    write_queue(root, "velha", items,
                source=source or "docs/spec/velha.md (2 critérios)")
    if spec:
        write_spec(root, "velha")
    if extra_queue:
        write_queue(root, extra_queue, items, source="docs/spec/velha.md (outra)")
    if tracked_log:  # a log someone versioned before the pattern existed
        (qdir(root, "velha") / "until" / "r2.log").write_text("velho\n")
    tracked_add(root, ".")
    git(root, "commit", "-qm", "velha", when=days_ago(8))
    if run_log:  # raw output of a run: untracked, and ignored at the live path
        (qdir(root, "velha") / "until" / "r1.log").write_text("saida bruta\n")
    if use_archive_cmd:
        p = cli(root, "archive")
        check("fixture: archive exits 0", p.returncode == 0, p.stdout + p.stderr)
    else:
        (root / ".claude/queues/_archive").mkdir()
        git(root, "mv", ".claude/queues/velha", ".claude/queues/_archive/velha")
        if spec:
            (root / "docs/spec/_archive").mkdir()
            git(root, "mv", "docs/spec/velha.md", "docs/spec/_archive/velha.md")
            text = (adir(root, "velha") / "queue.yaml").read_text().replace(
                "docs/spec/velha.md", "docs/spec/_archive/velha.md")
            (adir(root, "velha") / "queue.yaml").write_text(text)
        git(root, "commit", "-qam", "archive", when=days_ago(7))
    return root


def porcelain(root):
    return git(root, "status", "--porcelain").strip()


def untouched(root):
    """True when the archived state is exactly as the fixture left it."""
    return (adir(root, "velha") / "queue.yaml").is_file() \
        and not qdir(root, "velha").exists()


def test_declared_red():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        check("fixture: queue and spec are in the archive",
              (adir(root, "velha") / "until" / "r1.jsonl").is_file()
              and (root / "docs/spec/_archive/velha.md").is_file()
              and not (root / "docs/spec/velha.md").exists())
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        out = p.stdout + p.stderr
        check("add exits 0", p.returncode == 0, out)
        check("says restaurada do arquivo", RESTORED in p.stdout, out)
        plan = plan_of(root, "velha") if (qdir(root, "velha") / "queue.yaml").is_file() else {}
        ids = [i["id"] for i in plan.get("items", [])]
        check("old items plus N-1", ids == ["v-1", "v-2", "N-1"], str(ids))
        check("source starts with docs/spec/velha.md",
              str(plan.get("source", "")).startswith("docs/spec/velha.md"),
              str(plan.get("source")))
        check("until/r1.jsonl is back", (qdir(root, "velha") / "until" / "r1.jsonl").is_file())
        check("spec is back", (root / "docs/spec/velha.md").is_file()
              and not (root / "docs/spec/_archive/velha.md").exists())
        check("archive folder is gone", not adir(root, "velha").exists())
        check("old items kept their status",
              [i["status"] for i in plan.get("items", [])][:2] == ["done", "done"])
        check("add committed the whole move: tree clean", porcelain(root) == "",
              porcelain(root))
        show = git(root, "show", "--no-renames", "--stat", "--format=%s", "HEAD")
        check("one commit holds old and new paths of folder and spec",
              "_archive/velha/queue.yaml" in show and "queues/velha/queue.yaml" in show
              and "docs/spec/_archive/velha.md" in show
              and "docs/spec/velha.md" in show, show)


def test_refusals_restore_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        before = git(root, "status", "--porcelain")
        cases = {
            "duplicate id": ["add", "velha", "v-1", "--title", "t"],
            "bad --before": ["add", "velha", "N-1", "--title", "t",
                             "--before", "nao-existe", "--why", "w"],
            "--before without --why": ["add", "velha", "N-1", "--title", "t",
                                       "--before", "v-1"],
            "ghost --blocked-by": ["add", "velha", "N-1", "--title", "t",
                                   "--blocked-by", "fantasma"],
        }
        for label, args in cases.items():
            p = cli(root, *args)
            check(f"{label}: refuses", p.returncode != 0, p.stdout + p.stderr)
            check(f"{label}: restores nothing", untouched(root)
                  and (root / "docs/spec/_archive/velha.md").is_file()
                  and not (root / "docs/spec/velha.md").exists()
                  and git(root, "status", "--porcelain") == before
                  and RESTORED not in p.stdout, p.stdout + p.stderr)
        items = root / "items.json"
        items.write_text(json.dumps([{"id": "N-9", "title": "t", "why": "w", "human_pending": None}]))
        p = cli(root, "write", "velha", "--items", str(items))
        check("write without --on-missing: refuses (4)", p.returncode == 4,
              p.stdout + p.stderr)
        check("write refusal restores nothing", untouched(root), p.stdout)
        items.write_text(json.dumps([{"id": "N-9", "title": "t", "why": "", "human_pending": None}]))
        p = cli(root, "write", "velha", "--items", str(items), "--on-missing", "keep")
        check("write with a validation gap: refuses", p.returncode == 2,
              p.stdout + p.stderr)
        check("validation gap restores nothing", untouched(root), p.stdout)


def test_write_merges_like_active():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        items = root / "items.json"
        items.write_text(json.dumps([
            {"id": "v-2", "title": "novo título", "why": "w2", "human_pending": None},
            {"id": "N-9", "title": "novo", "why": "w9", "human_pending": None}]))
        p = cli(root, "write", "velha", "--items", str(items),
                "--on-missing", "keep", "--dry-run")
        check("dry-run exits 0", p.returncode == 0, p.stdout + p.stderr)
        check("dry-run previews against the archived items (v-1 kept, status done)",
              "v-1" in p.stdout and "done" in p.stdout, p.stdout)
        check("dry-run restores nothing", untouched(root)
              and not (root / "docs/spec/velha.md").exists()
              and RESTORED not in p.stdout, p.stdout)
        check("dry-run says on stderr the queue would be restored and nothing moved",
              "a fila velha está no arquivo e seria restaurada antes de gravar; "
              "nada foi movido" in p.stderr, p.stderr)
        p = cli(root, "write", "velha", "--items", str(items), "--on-missing", "keep")
        check("write exits 0", p.returncode == 0, p.stdout + p.stderr)
        check("write says restaurada do arquivo", RESTORED in p.stdout, p.stdout)
        plan = plan_of(root, "velha")
        by = {i["id"]: i for i in plan["items"]}
        check("merged: statuses preserved, new one pending",
              by["v-2"]["status"] == "done" and by["v-1"]["status"] == "done"
              and by["N-9"]["status"] == "pending", str(plan["items"]))
        check("merged: source is the spec's live path, not the archive",
              str(plan["source"]).startswith("docs/spec/velha.md"), str(plan["source"]))
        check("write: spec and until back",
              (root / "docs/spec/velha.md").is_file()
              and (qdir(root, "velha") / "until" / "r1.jsonl").is_file()
              and not adir(root, "velha").exists())
        check("write did not commit", git(root, "log", "-1", "--format=%s").strip() == "archive closed queues: velha",
              git(root, "log", "-1", "--format=%s"))
        staged = git(root, "diff", "--cached", "--name-status")
        check("write left the whole move staged (nothing half-staged)",
              "_archive/velha/queue.yaml" in staged and "queues/velha/queue.yaml" in staged
              and "docs/spec/_archive/velha.md" in staged
              and "docs/spec/velha.md" in staged
              and "until/r1.jsonl" in staged, staged)
        check("write says what is missing", "commit" in p.stdout, p.stdout)
        check("no unstaged leftovers", git(root, "diff", "--name-only").strip() == "",
              git(root, "diff", "--name-only"))


def test_from_spec_of_the_archived_spec():
    for typed in ("docs/spec/velha.md", "docs/spec/_archive/velha.md"):
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp)
            p = cli(root, "write", "velha", "--from-spec", typed, "--on-missing", "keep")
            check(f"--from-spec {typed}: exits 0", p.returncode == 0, p.stdout + p.stderr)
            plan = plan_of(root, "velha") if (qdir(root, "velha") / "queue.yaml").is_file() else {}
            check(f"--from-spec {typed}: source names docs/spec/velha.md",
                  str(plan.get("source", "")).startswith("docs/spec/velha.md")
                  and "_archive" not in str(plan.get("source")), str(plan.get("source")))
            check(f"--from-spec {typed}: spec is back, items from the spec",
                  (root / "docs/spec/velha.md").is_file()
                  and {"CS-1", "CS-2"} <= {i["id"] for i in plan.get("items", [])},
                  str([i["id"] for i in plan.get("items", [])]))


def test_commit_without_sweeping_and_ignored_claude():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        (root / "README").write_text("sujo\n")
        (root / "solto.txt").write_text("novo\n")
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("dirty repo: add exits 0", p.returncode == 0, p.stdout + p.stderr)
        left = git(root, "status", "--porcelain")
        check("unrelated changes stay out of the commit",
              " M README" in left and "?? solto.txt" in left
              and ".claude" not in left and "docs/spec" not in left, left)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, ignore_claude=True, use_archive_cmd=False)
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("ignored .claude/: add exits 0", p.returncode == 0, p.stdout + p.stderr)
        check("ignored .claude/: tree clean", porcelain(root) == "", porcelain(root))
        show = git(root, "show", "--no-renames", "--stat", "--format=%s", "HEAD")
        check("ignored .claude/: commit holds folder and spec, old and new",
              "_archive/velha/queue.yaml" in show and "queues/velha/queue.yaml" in show
              and "until/r1.jsonl" in show and "docs/spec/_archive/velha.md" in show
              and "docs/spec/velha.md" in show, show)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        p = cli(root, "add", "velha", "N-1", "--title", "novo", "--no-commit")
        check("--no-commit: exits 0, move staged and nothing half-staged",
              p.returncode == 0 and git(root, "diff", "--name-only").strip() == ""
              and "docs/spec/velha.md" in git(root, "diff", "--cached", "--name-only"),
              p.stdout + p.stderr + git(root, "status", "--porcelain"))


def log_state(root, name="velha"):
    rel = f".claude/queues/{name}/until/r1.log"
    return {
        "on_disk": (root / rel).is_file(),
        "in_a_commit": bool(git(root, "log", "--all", "--format=%h", "--", rel,
                                f".claude/queues/_archive/{name}/until/r1.log").strip()),
        "staged": bool(git(root, "diff", "--cached", "--name-only", "--", rel).strip()),
    }


def check_log_stays_out(label, root):
    st = log_state(root)
    check(f"{label}: .log is on disk in the restored folder", st["on_disk"], str(st))
    check(f"{label}: .log is in no commit", not st["in_a_commit"], str(st))
    check(f"{label}: .log is not staged", not st["staged"], str(st))
    check(f"{label}: .log is still ignored there",
          subprocess.run(["git", "-C", str(root), "check-ignore", "-q", "--no-index",
                          ".claude/queues/velha/until/r1.log"], env=ENV).returncode == 0)
    check(f"{label}: until/r1.jsonl is committed",
          bool(git(root, "ls-tree", "-r", "--name-only", "HEAD",
                   ".claude/queues/velha/until/r1.jsonl").strip())
          or label.endswith("write (uncommitted)"))


def test_ignored_log_travels_but_is_never_versioned():
    # the repo's own patterns: live ignore only, and live plus `_archive`; the
    # client repo has only the first and must not be stuck nor commit the log
    for tag, ign in (("live pattern only", LIVE_LOG_IGNORE),
                     ("live + archive pattern", LIVE_LOG_IGNORE + ARCHIVE_LOG_IGNORE)):
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp, gitignore=ign, run_log=True)
            arch_log = ".claude/queues/_archive/velha/until/r1.log"
            check(f"{tag}: archive did not commit the .log",
                  not git(root, "log", "--all", "--format=%h", "--", arch_log).strip())
            check(f"{tag}: archive left the .log on disk", (root / arch_log).is_file())
            check(f"{tag}: nothing but the ignored-at-home log is left over",
                  porcelain(root) in ("", "?? " + arch_log), porcelain(root))
            p = cli(root, "add", "velha", "N-1", "--title", "novo")
            check(f"{tag}: add exits 0", p.returncode == 0, p.stdout + p.stderr)
            check_log_stays_out(f"{tag}: add", root)
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp, gitignore=ign, run_log=True)
            items = root / "items.json"
            items.write_text(json.dumps([{"id": "N-9", "title": "n", "why": "w",
                                          "human_pending": None}]))
            p = cli(root, "write", "velha", "--items", str(items), "--on-missing", "keep")
            check(f"{tag}: write exits 0", p.returncode == 0, p.stdout + p.stderr)
            check(f"{tag}: write stages no .log",
                  not log_state(root)["staged"], git(root, "status", "--porcelain"))
            run_printed(root, p.stdout, f"{tag}: write")
            check_log_stays_out(f"{tag}: write", root)


def test_tracked_log_follows_the_move():
    # live pattern only (a client repo) and live + `_archive` (this repo): a log
    # git already versioned must follow both moves, even where the pattern
    # would ignore it, and never have its deletion committed by `archive`
    for tag, ign in (("live pattern only", LIVE_LOG_IGNORE),
                     ("live + archive pattern", LIVE_LOG_IGNORE + ARCHIVE_LOG_IGNORE)):
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp, gitignore=ign, tracked_log=True)
            rel = ".claude/queues/velha/until/r2.log"
            arch = ".claude/queues/_archive/velha/until/r2.log"
            check(f"{tag}: archive versions the tracked log at the archive path",
                  bool(git(root, "ls-tree", "-r", "--name-only", "HEAD", arch).strip()),
                  git(root, "show", "--stat", "HEAD"))
            check(f"{tag}: archive left the tree clean", porcelain(root) == "",
                  porcelain(root))
            p = cli(root, "add", "velha", "N-1", "--title", "novo")
            check(f"{tag}: add exits 0", p.returncode == 0, p.stdout + p.stderr)
            check(f"{tag}: versioned at the restored path although ignored there",
                  bool(git(root, "ls-tree", "-r", "--name-only", "HEAD", rel).strip()))
            check(f"{tag}: tree clean after add", porcelain(root) == "", porcelain(root))


def test_other_archived_queue_follows_the_spec():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, extra_queue="gemea")
        check("fixture: both archived, both source in _archive",
              "docs/spec/_archive/velha.md" in (adir(root, "gemea") / "queue.yaml").read_text())
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("exits 0", p.returncode == 0, p.stdout + p.stderr)
        text = (adir(root, "gemea") / "queue.yaml").read_text()
        check("the other archived queue now cites the live spec",
              "docs/spec/velha.md" in text and "_archive/velha.md" not in text, text)
        check("tree clean (the rewrite went in the commit)", porcelain(root) == "",
              porcelain(root))


def test_conflicts_and_nothing_to_move():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        (root / "docs/spec/velha.md").write_text("outra coisa\n")
        p = cli(root, "add", "velha", "N-1", "--title", "novo", "--no-commit")
        check("destination taken: exits 0, queue restored",
              p.returncode == 0 and RESTORED in p.stdout and qdir(root, "velha").is_dir(),
              p.stdout + p.stderr)
        check("destination taken: nothing overwritten, says so",
              (root / "docs/spec/velha.md").read_text() == "outra coisa\n"
              and (root / "docs/spec/_archive/velha.md").is_file()
              and "nada foi sobrescrito" in p.stdout, p.stdout)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        (root / "docs/spec/_archive/velha.md").unlink()
        git(root, "commit", "-qam", "spec sumiu")
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("spec missing in the archive: exits 0, queue restored, says so",
              p.returncode == 0 and RESTORED in p.stdout
              and "não existe no arquivo" in p.stdout and qdir(root, "velha").is_dir(),
              p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, source="docs/epics/x.md, ciclo 1", spec=False)
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("Epic source: restored, no spec line, clean",
              p.returncode == 0 and RESTORED in p.stdout and "especificação" not in p.stdout
              and porcelain(root) == ""
              and plan_of(root, "velha")["source"] == "docs/epics/x.md, ciclo 1",
              p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        text = (adir(root, "velha") / "queue.yaml").read_text().replace(
            "source: docs/spec/_archive/velha.md (2 critérios)",
            "source: >-\n  docs/spec/_archive/velha.md (2 critérios)")
        (adir(root, "velha") / "queue.yaml").write_text(text)
        git(root, "commit", "-qam", "source dobrado")
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("source that cannot be rewritten: queue restored, spec move rolled back",
              p.returncode == 0 and RESTORED in p.stdout
              and (root / "docs/spec/_archive/velha.md").is_file()
              and not (root / "docs/spec/velha.md").exists()
              and "especificação não restaurada" in p.stdout, p.stdout + p.stderr)


def test_live_folder_without_queue_refuses():
    # `.claude/queues/velha/` exists with no queue.yaml while `velha` is in the
    # archive: restoring over it would mix two folders; both commands refuse
    for cmd in (["add", "velha", "N-1", "--title", "novo"],
                ["write", "velha", "--items", "ITEMS", "--on-missing", "keep"]):
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp)
            stray = qdir(root, "velha") / "until"
            stray.mkdir(parents=True)
            (stray / "r9.jsonl").write_text('{"ev": "x"}\n')
            items = root / "items.json"
            items.write_text(json.dumps([{"id": "N-9", "title": "n", "why": "w",
                                          "human_pending": None}]))
            before = porcelain(root)
            p = cli(root, *[str(items) if a == "ITEMS" else a for a in cmd])
            tag = f"live folder without queue.yaml ({cmd[0]})"
            check(f"{tag}: exits non-zero", p.returncode != 0, p.stdout + p.stderr)
            check(f"{tag}: names the folder that is in the way",
                  "já existe sem queue.yaml" in p.stderr, p.stderr)
            check(f"{tag}: archive untouched",
                  (adir(root, "velha") / "queue.yaml").is_file()
                  and (root / "docs/spec/_archive/velha.md").is_file()
                  and not (qdir(root, "velha") / "queue.yaml").exists()
                  and not (root / "docs/spec/velha.md").exists(), p.stdout)
            check(f"{tag}: nothing staged or committed", porcelain(root) == before,
                  porcelain(root))


def test_active_queue_wins():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        write_queue(root, "velha", [item("viva-1", "pending")])
        p = cli(root, "add", "velha", "N-1", "--title", "novo", "--no-commit")
        check("active wins: exits 0, nothing restored",
              p.returncode == 0 and RESTORED not in p.stdout
              and (adir(root, "velha") / "queue.yaml").is_file()
              and [i["id"] for i in plan_of(root, "velha")["items"]] == ["viva-1", "N-1"],
              p.stdout + p.stderr)
        check("active wins: spec stays in the archive",
              (root / "docs/spec/_archive/velha.md").is_file())


def run_printed(root, text, what):
    """Executes the printed `Falta commitar:` command verbatim."""
    line = next((l for l in text.splitlines() if "Falta commitar: " in l), "")
    cmd = line.split("Falta commitar: ", 1)[1].split(" \u2014 ou passe", 1)[0]
    p = subprocess.run(cmd, shell=True, capture_output=True, text=True, env=ENV)
    check(f"{what}: the printed command exits 0", p.returncode == 0,
          f"{cmd}\n{p.stdout}{p.stderr}")
    show = git(root, "show", "--no-renames", "--name-only", "--format=%s", "HEAD")
    check(f"{what}: the commit holds the whole move, not the .bak",
          "_archive/velha/queue.yaml" in show and "queues/velha/queue.yaml" in show
          and "until/r1.jsonl" in show and "docs/spec/_archive/velha.md" in show
          and "docs/spec/velha.md" in show and ".bak" not in show, show)
    tracked = [l for l in git(root, "status", "--porcelain").splitlines()
               if not l.startswith("??")]
    check(f"{what}: no leftover tracked changes", not tracked, str(tracked))


def test_printed_command_runs():
    env = ENV.pop("CEPA_RUN", None)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp)
            items = root / "items.json"
            items.write_text(json.dumps([{"id": "N-9", "title": "n", "why": "w",
                                          "human_pending": None}]))
            p = cli(root, "write", "velha", "--items", str(items), "--on-missing", "keep")
            check("write: exits 0", p.returncode == 0, p.stdout + p.stderr)
            run_printed(root, p.stdout, "write")
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp)
            p = cli(root, "add", "velha", "N-1", "--title", "novo", "--no-commit")
            check("add --no-commit: exits 0", p.returncode == 0, p.stdout + p.stderr)
            run_printed(root, p.stdout, "add --no-commit")
    finally:
        if env is not None:
            ENV["CEPA_RUN"] = env


def test_dirty_archive_refuses_and_staged_archive_restores():
    dirt = {"spec": ("docs/spec/_archive/velha.md", "a mais\n"),
            "queue": (".claude/queues/_archive/velha/until/r1.jsonl", "a mais\n")}
    for label, (rel, extra) in dirt.items():
        with tempfile.TemporaryDirectory() as tmp:
            root = archived_repo(tmp)
            with open(root / rel, "a") as f:
                f.write(extra)
            before = git(root, "status", "--porcelain")
            for args in (["add", "velha", "N-1", "--title", "t"],
                         ["write", "velha", "--from-spec", "docs/spec/velha.md",
                          "--on-missing", "keep"]):
                p = cli(root, *args)
                out = p.stdout + p.stderr
                check(f"dirty {label} ({args[0]}): refuses, names the path, says commit",
                      p.returncode != 0 and rel in out and "commite antes" in out, out)
                check(f"dirty {label} ({args[0]}): nothing moved",
                      untouched(root) and git(root, "status", "--porcelain") == before,
                      out)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, extra_queue="gemea")
        with open(adir(root, "gemea") / "queue.yaml", "a") as f:
            f.write("# nota\n")
        p = cli(root, "add", "velha", "N-1", "--title", "t")
        check("dirty other archived queue that cites the spec: refuses, names it",
              p.returncode != 0 and "gemea/queue.yaml" in p.stdout + p.stderr
              and untouched(root), p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp)
        (adir(root, "velha") / "until" / "novo.jsonl").write_text("x\n")
        p = cli(root, "add", "velha", "N-1", "--title", "t")
        check("untracked file in the archived folder: refuses",
              p.returncode != 0 and "novo.jsonl" in p.stdout + p.stderr
              and untouched(root), p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, ignore_claude=True, use_archive_cmd=False)
        (adir(root, "velha") / "until" / "ignorado.jsonl").write_text("x\n")
        p = cli(root, "add", "velha", "N-1", "--title", "t", "--no-commit")
        check("ignored file in the archived folder: still restorable",
              p.returncode == 0 and RESTORED in p.stdout, p.stdout + p.stderr)
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, use_archive_cmd=False)
        git(root, "reset", "-q", "--soft", "HEAD~1")  # the archive is staged, not committed
        check("fixture: archive staged, not committed",
              "_archive/velha" in git(root, "diff", "--cached", "--name-only"))
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("archive --no-commit state: restorable", p.returncode == 0
              and RESTORED in p.stdout and porcelain(root) == "",
              p.stdout + p.stderr + porcelain(root))


def test_failed_write_rolls_back_the_restore():
    with tempfile.TemporaryDirectory() as tmp:
        root = archived_repo(tmp, use_archive_cmd=False)
        # a tracked directory where the write wants its temp file: the write
        # really fails after the folder moved back
        blocker = adir(root, "velha") / "queue.yaml.tmp"
        blocker.mkdir()
        (blocker / "x").write_text("x\n")
        git(root, "add", "-f", "-A", ".")
        git(root, "commit", "-qm", "blocker")
        before = git(root, "status", "--porcelain", "--ignored")
        for args in (["write", "velha", "--from-spec", "docs/spec/velha.md",
                      "--on-missing", "keep"],):
            p = cli(root, *args)
            check("failed write: exits non-zero", p.returncode != 0, p.stdout + p.stderr)
            check("failed write: queue and spec back in the archive, nothing left",
                  untouched(root) and (root / "docs/spec/_archive/velha.md").is_file()
                  and not (root / "docs/spec/velha.md").exists()
                  and not (adir(root, "velha") / "queue.yaml.bak").exists()
                  and git(root, "status", "--porcelain", "--ignored") == before,
                  git(root, "status", "--porcelain", "--ignored") + p.stderr[-300:])
        p = cli(root, "add", "velha", "N-1", "--title", "novo")
        check("failed add: exits non-zero, nothing moved",
              p.returncode != 0 and untouched(root)
              and git(root, "status", "--porcelain", "--ignored") == before,
              p.stdout + p.stderr[-300:])


def test_name_unknown_still_refuses():
    with tempfile.TemporaryDirectory() as tmp:
        root = new_repo(tmp)
        p = cli(root, "add", "nada", "N-1", "--title", "novo")
        check("unknown queue: still refuses (2)", p.returncode == 2, p.stdout + p.stderr)


def main():
    for t in (test_declared_red, test_refusals_restore_nothing,
              test_write_merges_like_active, test_from_spec_of_the_archived_spec,
              test_commit_without_sweeping_and_ignored_claude,
              test_other_archived_queue_follows_the_spec,
              test_ignored_log_travels_but_is_never_versioned,
              test_tracked_log_follows_the_move,
              test_conflicts_and_nothing_to_move, test_live_folder_without_queue_refuses,
              test_active_queue_wins,
              test_name_unknown_still_refuses, test_printed_command_runs,
              test_dirty_archive_refuses_and_staged_archive_restores,
              test_failed_write_rolls_back_the_restore):
        print(t.__name__)
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} failed: {FAILURES}")
        return 1
    print("\nall ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
