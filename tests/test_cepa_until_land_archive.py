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

import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (FAILURES, CEPA_UNTIL, check, item, build_repo,  # noqa: E402
                             fake_claude, run_until)
from test_cepa_until_land import night, land, state, commit  # noqa: E402
from test_cepa_until_run_branch import git, WORKS, VERIFY  # noqa: E402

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


def open_queue_in_new_layout(root, days):
    """The fixture's open queue `fila` lives in the old `.claude/programs/` layout, which
    the sweep never touches. This moves it to `.claude/queues/fila/queue.yaml` in a commit
    `days` days old, so the sweep sees it like any queue."""
    ignore_run_state(root)
    old = root / ".claude" / "programs" / "fila"
    new = root / ".claude" / "queues" / "fila"
    new.mkdir(parents=True)
    plan = yaml.safe_load((old / "plan.yaml").read_text(encoding="utf-8"))
    plan["queue"] = plan.pop("program")
    (new / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                    encoding="utf-8")
    git(root, "rm", "-rq", "--", str(old))
    env = dict(os.environ, GIT_AUTHOR_DATE=days_ago(days), GIT_COMMITTER_DATE=days_ago(days))
    git(root, "add", "-A")
    subprocess.run(["git", "-C", str(root), *COMMITTER, "commit", "-qm", "queue moved"],
                   check=True, env=env, capture_output=True)
    return new


def night_in_new_layout(root, queue_dir):
    """One night on the queue in the new layout, with the run's end commit taken back
    (`git reset`, mixed): the queue marks and the run's record are left uncommitted in
    the clone, as a run whose end commit did not happen leaves them."""
    binv = fake_claude(root.parent, WORKS)
    run_until(root, binv, queue_dir / "queue.yaml", ["--for", "2h", "--verify", VERIFY])
    events = [json.loads(l) for f in sorted((queue_dir / "until").glob("*.jsonl"))
              for l in f.read_text().splitlines() if l.strip()]
    run_id = [e for e in events if e["evento"] == "run_start"][0]["branch"].split("/", 1)[1]
    if "queue marks and run records" in git(root, "log", "-1", "--format=%s"):
        git(root, "reset", "-q", "HEAD~1")
    return run_id


def land_with(root, run_id, extra_env=None):
    """`land --yes` with extra environment. Output decoded leniently: a case feeds the
    sweep bytes that are not UTF-8 and the landing's own text has to stay readable."""
    env = dict(os.environ, **(extra_env or {}))
    env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
    return subprocess.run(
        [sys.executable, str(CEPA_UNTIL), "aterrissar", f"fila/{run_id}",
         "--repo", str(root), "--yes"],
        capture_output=True, text=True, errors="replace", cwd=str(root), env=env,
        timeout=120)


def break_the_sweep(tmp, mode):
    """The sweep process (`cepa-queue archive`, and only it) misbehaves, through a
    `sitecustomize.py` that Python runs at start-up of every interpreter whose
    `PYTHONPATH` has it. Nothing in the code under test is replaced.
    `crash`: exits 7 with `boom` on stderr. `garbage`: writes bytes that are not UTF-8
    to stdout and exits 0, so the caller's own decoding of the sweep output raises."""
    d = Path(tmp) / "sweepbreak"
    d.mkdir()
    (d / "sitecustomize.py").write_text(
        "import os, sys\n"
        "if (os.environ.get('CS7_SWEEP') and sys.argv\n"
        "        and sys.argv[0].endswith('cepa-queue') and 'archive' in sys.argv):\n"
        "    if os.environ['CS7_SWEEP'] == 'crash':\n"
        "        os.write(2, b'boom\\n'); os._exit(7)\n"
        "    os.write(1, b'arquivada \\xff\\xfe velha\\n'); os._exit(0)\n",
        encoding="utf-8")
    return {"PYTHONPATH": str(d), "CS7_SWEEP": mode}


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
        check("o commit de arquivo diz 'archived closed queues: velha'",
              "archived closed queues: velha" in git(root, "log", "--format=%s", "-8"),
              git(root, "log", "--format=%s", "-8"))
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
        # the sweep ran and refused with exit 0 and said so itself ("não arquivada"):
        # that is not a failed sweep, so the landing adds no "archive sweep: failed"
        check("a recusa da varredura (saída 0) não vira linha 'archive sweep: failed'",
              "archive sweep: failed" not in p.stdout, p.stdout)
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


def test_queue_closed_by_this_landing_is_not_archived_by_it():
    """The landing itself closes the open queue: its last item is done by this run, and
    the queue's marks sit uncommitted in the clone. The folder's last commit before the
    landing is 10 days old, so a sweep run before the marks commit would find it old.
    The landing commits the marks first, which makes the folder fresh: the queue is
    not archived by the landing that closed it.

    NOTE (found while writing it): the sweep also refuses a folder with uncommitted
    changes ("alterações não commitadas"), and the marks are exactly that until their
    commit, so swapping the order does not change this outcome and this test cannot
    tell the two orders apart. It guards the outcome, not the line order."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        qdir = open_queue_in_new_layout(root, 10)
        run_id = night_in_new_layout(root, qdir)
        check("pré-condição: a última mudança da pasta tem 10 dias",
              git(root, "log", "-1", "--format=%cs", "--", ".claude/queues/fila").strip()
              == (date.today() - timedelta(days=10)).isoformat())
        check("pré-condição: as marcas da fila estão soltas no clone",
              ".claude/queues/fila/queue.yaml" in git(root, "status", "--porcelain"),
              git(root, "status", "--porcelain"))
        p = land_with(root, run_id)
        out = p.stdout
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + out)
        check("a fila que o pouso fechou não é arquivada por ele",
              "archived: fila" not in out and "archived:" not in out, out)
        check("...e segue no lugar vivo",
              (root / ".claude" / "queues" / "fila" / "queue.yaml").is_file()
              and not archived(root, "fila").exists())
        check("as marcas foram commitadas",
              "queue marks and run records" in git(root, "log", "--format=%s", "-4"),
              git(root, "log", "--format=%s", "-4"))
        check("árvore limpa", git(root, "status", "--porcelain").strip() == "",
              git(root, "status", "--porcelain"))


def test_marks_commit_comes_before_the_archive_commit():
    """The landing has pending marks in its own open queue `fila` and a second queue
    `velha` closed 8 days ago. The marks commit comes first, then the sweep: in the
    output (marks `commit:` line, `archived: velha`, archive `commit:` line) and in
    `git log` (the archive commit on top, the marks commit its ancestor). Swapping the
    two calls in `cmd_land` reverses both."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        qdir = open_queue_in_new_layout(root, 10)
        closed_queue(root, "velha", 8)
        run_id = night_in_new_layout(root, qdir)
        check("pré-condição: as marcas da fila estão soltas no clone",
              ".claude/queues/fila/queue.yaml" in git(root, "status", "--porcelain"),
              git(root, "status", "--porcelain"))
        p = land_with(root, run_id)
        out = p.stdout
        lines = out.splitlines()
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + out)
        check("velha está em _archive", (archived(root, "velha") / "queue.yaml").is_file(),
              out)
        check("git status --porcelain vazio", git(root, "status", "--porcelain").strip() == "",
              git(root, "status", "--porcelain"))
        marks_at = [i for i, l in enumerate(lines)
                    if l.startswith("   commit:") and "with the queue marks" in l]
        arch_at = [i for i, l in enumerate(lines)
                   if l.startswith("   commit:") and "with the archived queues" in l]
        sweep_at = [i for i, l in enumerate(lines) if "archived: velha" in l]
        check("a saída tem as três linhas (commit das marcas, 'archived: velha', commit do arquivo)",
              len(marks_at) == 1 and len(sweep_at) == 1 and len(arch_at) == 1, out)
        if len(marks_at) == 1 and len(sweep_at) == 1 and len(arch_at) == 1:
            check("na saída: commit das marcas < 'archived: velha' < commit do arquivo",
                  marks_at[0] < sweep_at[0] < arch_at[0], out)
        subjects = git(root, "log", "--format=%s", "-12").splitlines()
        marks_i = [i for i, s in enumerate(subjects) if "queue marks and run records" in s]
        arch_i = [i for i, s in enumerate(subjects) if "archived closed queues: velha" in s]
        check("no git log existe um commit das marcas e um do arquivo",
              len(marks_i) >= 1 and len(arch_i) == 1, "\n".join(subjects))
        if marks_i and arch_i:
            check("no git log: o commit do arquivo é o mais novo, o das marcas é seu ancestral",
                  arch_i[0] == 0 and arch_i[0] < marks_i[0], "\n".join(subjects))


def test_sweep_that_exits_nonzero_prints_the_failure_line():
    """`cepa-queue archive` itself exits 7 (made so by a `sitecustomize` on PYTHONPATH):
    the landing says so in one line, with the sweep's own last stderr line, and stands."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        closed_queue(root, "velha", 8)
        run_id, branch, _ = night(root)
        p = land_with(root, run_id, break_the_sweep(tmp, "crash"))
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + p.stdout)
        check("a saída traz a linha da varredura que falhou, com 'the landing stands'",
              "   archive sweep: failed (boom); the landing stands" in p.stdout.splitlines(),
              p.stdout)
        check("estado aterrissado", state(root).get("estado") == "aterrissado")
        check("o merge continua", "a1" in git(root, "log", "--format=%s", "HEAD"))
        check("velha não se mexeu",
              (root / ".claude" / "queues" / "velha" / "queue.yaml").is_file())


def test_unexpected_exception_in_the_sweep_path_is_contained():
    """The sweep's output is bytes that are not UTF-8, so reading it raises
    `UnicodeDecodeError` inside `archive_on_landing`, outside the inner handler for
    OSError/SubprocessError. The landing still exits 0, stays `aterrissado`, keeps
    the merge, and says one `archive sweep: failed` line."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        closed_queue(root, "velha", 8)
        run_id, branch, _ = night(root)
        p = land_with(root, run_id, break_the_sweep(tmp, "garbage"))
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + p.stdout)
        check("a saída traz 'archive sweep: failed (UnicodeDecodeError'",
              any(l.startswith("   archive sweep: failed (UnicodeDecodeError")
                  and l.endswith("the landing stands") for l in p.stdout.splitlines()),
              p.stdout + p.stderr)
        check("estado aterrissado", state(root).get("estado") == "aterrissado")
        check("o merge continua", "a1" in git(root, "log", "--format=%s", "HEAD"))
        check("sem linha 'archived:'", "archived:" not in p.stdout, p.stdout)


def test_queue_yaml_bak_of_the_archived_queue_stays_out_of_git():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        closed_queue(root, "velha", 8)
        (root / ".claude" / "queues" / "velha" / "queue.yaml.bak").write_text("antiga\n")
        run_id, branch, _ = night(root)
        p = land_with(root, run_id)
        check("aterrissa com saída 0", p.returncode == 0, p.stderr + p.stdout)
        check("velha foi arquivada", "archived: velha" in p.stdout
              and (archived(root, "velha") / "queue.yaml").is_file(), p.stdout)
        check("a cópia .bak segue no disco em _archive/velha",
              (archived(root, "velha") / "queue.yaml.bak").read_text() == "antiga\n")
        files = git(root, "log", "--name-only", "--format=", "-8")
        check("o commit de arquivo não leva o .bak", "queue.yaml.bak" not in files, files)
        check("o .bak não está rastreado",
              "queue.yaml.bak" not in git(root, "ls-files", ".claude/queues"),
              git(root, "ls-files", ".claude/queues"))
        check("git status --porcelain vazio",
              git(root, "status", "--porcelain").strip() == "",
              git(root, "status", "--porcelain"))


SPEC_TWO = "## Decided without asking\n- Uma sem veredito.\n- Outra sem veredito.\n"
SPEC_ONE = "## Decided without asking\n- Só esta, sem veredito.\n"


def landing_with_spec(tmp, spec_text, earlier=False):
    """`velha` (closed 8 days ago) cites docs/spec/velha.md, committed and clean. With
    `earlier`, `antiga` was archived before and cites the same spec."""
    root = build_repo(tmp, [item("a1")])
    spec = root / "docs" / "spec" / "velha.md"
    spec.parent.mkdir(parents=True)
    spec.write_text(spec_text, encoding="utf-8")
    git(root, "add", "docs")
    git(root, *COMMITTER, "commit", "-qm", "spec")
    if earlier:
        closed_queue(root, "antiga", 30, source="docs/spec/velha.md")
        (root / ".claude" / "queues" / "_archive").mkdir()
        (root / ".claude" / "queues" / "antiga").rename(archived(root, "antiga"))
        git(root, "add", "-A", "--", ".claude/queues")
        git(root, *COMMITTER, "commit", "-qm", "antiga arquivada")
    closed_queue(root, "velha", 8, source="docs/spec/velha.md notas")
    run_id, branch, _ = night(root)
    return root, land(root, run_id, "--yes")


def spec_landing_checks(root, p, line):
    out = p.stdout
    check("aterrissa com saída 0", p.returncode == 0, p.stderr + out)
    check("velha foi arquivada", "archived: velha" in out, out)
    check("a spec está em docs/spec/_archive e saiu do lugar antigo",
          (root / "docs" / "spec" / "_archive" / "velha.md").is_file()
          and not (root / "docs" / "spec" / "velha.md").exists())
    check("a saída do pouso carrega a linha 'especificação movida'",
          "   especificação movida · docs/spec/velha.md → docs/spec/_archive/velha.md"
          in out.splitlines(), out)
    check(f"...e a linha '{line}'", any(line in l and l.startswith("   ")
                                         for l in out.splitlines()), out)
    moves = git(root, "log", "--name-status", "--format=%s", "-8")
    check("a movimentação da spec está no commit de arquivo",
          "archived closed queues: velha" in moves and "docs/spec/_archive/velha.md" in moves
          and "docs/spec/velha.md" in moves, moves)
    check("git status --porcelain vazio", git(root, "status", "--porcelain").strip() == "",
          git(root, "status", "--porcelain"))


def test_spec_that_goes_along_is_announced_and_committed():
    with tempfile.TemporaryDirectory() as tmp:
        root, p = landing_with_spec(tmp, SPEC_TWO)
        spec_landing_checks(root, p, "2 decisões sem veredito foram junto em "
                                     "docs/spec/_archive/velha.md")
        src = yaml.safe_load((archived(root, "velha") / "queue.yaml").read_text())["source"]
        check("o source da fila arquivada aponta para a spec arquivada",
              src.startswith("docs/spec/_archive/velha.md"), src)


def test_spec_with_one_undecided_line_is_announced_in_the_singular():
    with tempfile.TemporaryDirectory() as tmp:
        root, p = landing_with_spec(tmp, SPEC_ONE)
        spec_landing_checks(root, p, "1 decisão sem veredito foi junto em "
                                     "docs/spec/_archive/velha.md")


def test_source_rewrite_of_an_earlier_queue_is_announced():
    with tempfile.TemporaryDirectory() as tmp:
        root, p = landing_with_spec(tmp, SPEC_TWO, earlier=True)
        spec_landing_checks(root, p, "2 decisões sem veredito foram junto em "
                                     "docs/spec/_archive/velha.md")
        check("a saída do pouso diz 'source reescrito também em: antiga'",
              "   source reescrito também em: antiga" in p.stdout.splitlines(), p.stdout)
        src = yaml.safe_load((archived(root, "antiga") / "queue.yaml").read_text())["source"]
        check("o source da fila arquivada antes também foi reescrito, e commitado",
              src.startswith("docs/spec/_archive/velha.md")
              and "antiga/queue.yaml" in git(root, "log", "--name-only", "--format=", "-3"),
              src)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"{len(FAILURES)} FAIL")
        sys.exit(1)
    print("ok")
