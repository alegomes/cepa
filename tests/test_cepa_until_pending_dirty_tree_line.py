#!/usr/bin/env python3
"""`cepa-run pending` says why a run already in the upstream was not closed when
its worktree has uncommitted changes (spec docs/spec/pouso-ja-feito-sai-da-lista.md,
CS-8).

Against the real CLI, in a temporary git repo with a remote:

  - CS-8 red test: run `a/r1` of CS-1 (`esperando-dono`, `parou:
    build-vermelho`, branch inside `origin/main`) has a tracked file modified
    without commit in its worktree. `pending` keeps the record, the branch and
    the worktree (and the modification), and prints for `a/r1` a line that
    names the worktree and says there are uncommitted changes, not "with a red
    build", and no `closed:` line
  - the same for a run that never went through `land` (`aterrissagem: null`)
  - `--json`: the run carries `arvore_suja` with the worktree path, `fechados`
    is empty, stdout is valid JSON
  - controls: `a/r2` (merge only in local `main`) keeps the red build line
    with a dirty worktree; a clean worktree in upstream is closed
  - once the change is reverted, the next `pending` closes the run
  - `cepa queue waiting` names the worktree and says it has changes without
    commit, instead of "build vermelho"

Run with `python3 tests/test_cepa_until_pending_dirty_tree_line.py`.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until_pending_closes_landed import (  # noqa: E402
    CEPA_UNTIL, FAILURES, REPO, add_run, check, git, make_repo, read_state,
    state_path)

CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"


def pending(root, *extra):
    return subprocess.run([sys.executable, str(CEPA_UNTIL), "pending",
                           "--repo", str(root), *extra],
                          capture_output=True, text=True, cwd=str(root))


def add_tree(root, tmp, run):
    # Resolved: git lists the worktree by its real path, and the temp dir may
    # sit behind a symlink (macOS: /var -> /private/var).
    tree = (Path(tmp) / f"wt-{run}").resolve()
    git(root, "worktree", "add", "-q", str(tree), f"until/{run}")
    return tree


def line_of(out, run):
    return next((l for l in out.splitlines() if f"run {run}:" in l
                 and not l.startswith("closed:")), "")


def lines_of(out, run):
    return [l for l in out.splitlines() if f"run {run}:" in l
            and not l.startswith("closed:")]


def dirty(tree, run):
    (tree / f"{run}.txt").write_text("edited, not committed\n")


def red_test():
    print("CS-8: worktree com mudança sem commit: a linha diz por quê")
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        add_run(root, "r1", Path(tmp) / "m1")
        tree = add_tree(root, tmp, "r1")
        dirty(tree, "r1")
        git(root, "push", "-q", "origin", "main")
        add_run(root, "r2", Path(tmp) / "m2")
        tree2 = add_tree(root, tmp, "r2")
        dirty(tree2, "r2")
        p = pending(root)
        l1, l2 = line_of(p.stdout, "r1"), line_of(p.stdout, "r2")
        check("`pending` sai 0", p.returncode == 0, p.stderr)
        check("a/r1 segue esperando-dono",
              read_state(root, "r1")["estado"] == "esperando-dono")
        check("branch e worktree seguem",
              git(root, "branch", "--list", "until/r1") != "" and tree.exists())
        check("a modificação segue lá",
              (tree / "r1.txt").read_text() == "edited, not committed\n")
        check("a linha de a/r1 nomeia a worktree", str(tree) in l1, p.stdout)
        check("...e diz que há mudança sem commit", "uncommitted" in l1, l1)
        check("...e é a única linha de a/r1 (nenhuma linha antiga junto)",
              len(lines_of(p.stdout, "r1")) == 1, p.stdout)
        check("...e manda rodar `pending` de novo",
              "cepa run pending" in l1, l1)
        check("...sem 'with a red build' nem `land --yes`",
              "with a red build" not in l1 and "--yes" not in l1
              and "waits to land" not in l1, l1)
        check("nenhuma linha `closed:` para a/r1",
              "closed: queue a · run r1" not in p.stdout, p.stdout)
        check("controle: a/r2 (só no main local) segue com build vermelho",
              "merged in `main` with a red build" in l2
              and str(tree2) not in l2, l2)

        j = pending(root, "--json")
        try:
            data = json.loads(j.stdout)
        except ValueError:
            data = {}
            check("stdout do --json é JSON", False, j.stdout)
        entry = next((r for r in data.get("runs", []) if r.get("run") == "r1"), {})
        check("--json: a run traz `arvore_suja` com o caminho",
              entry.get("arvore_suja") == str(tree), entry)
        check("--json: `fechados` vazio", data.get("fechados") == [], data)
        other = next((r for r in data.get("runs", []) if r.get("run") == "r2"), {})
        check("--json: a/r2 sem `arvore_suja`", not other.get("arvore_suja"), other)

        plan = {"schema_version": 2, "mode": "single-track", "queue": "a",
                "source": "teste",
                "items": [{"id": "a1", "title": "item a1", "why": "porque",
                           "status": "done", "blocked_by": [],
                           "human_pending": None, "evidence": "feito"}]}
        (root / ".claude" / "queues" / "a" / "queue.yaml").write_text(
            yaml.safe_dump(plan, allow_unicode=True), encoding="utf-8")
        q = subprocess.run([sys.executable, str(CEPA_QUEUE), "waiting"],
                           capture_output=True, text=True, cwd=str(root))
        qa = next((l for l in q.stdout.splitlines() if "a/r1" in l), "")
        check("`cepa queue waiting` nomeia a worktree e diz mudança sem commit",
              str(tree) in qa and "sem commit" in qa, q.stdout + q.stderr)
        check("...e não diz build vermelho", "build vermelho" not in qa, qa)
        check("...diz que o run já está em `main` e o que fazer",
              "já está em `main`" in qa and "commite ou descarte" in qa, qa)
        check("...e o comando é `cepa-run pending`, sem `land`",
              qa.rstrip().endswith("cepa-run pending") and "land" not in qa, qa)
        check("...numa linha só para a/r1",
              len([l for l in q.stdout.splitlines() if "a/r1" in l]) == 1,
              q.stdout)

        git(tree, "checkout", "--", "r1.txt")
        p = pending(root)
        check("revertida a mudança, o run fecha",
              "closed: queue a · run r1: landed" in p.stdout, p.stdout)
        check("...e o registro vira aterrissado",
              read_state(root, "r1")["estado"] == "aterrissado")
        check("...e a worktree sai", not tree.exists())


def never_landed():
    print("CS-8: run sem `aterrissagem`, tip no upstream, worktree suja")
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        add_run(root, "r1", Path(tmp) / "m1")
        git(root, "push", "-q", "origin", "main")
        st = read_state(root, "r1")
        st["aterrissagem"] = None
        state_path(root, "r1").write_text(json.dumps(st), encoding="utf-8")
        tree = add_tree(root, tmp, "r1")
        dirty(tree, "r1")
        p = pending(root)
        l1 = line_of(p.stdout, "r1")
        check("a linha nomeia a worktree e diz mudança sem commit",
              str(tree) in l1 and "uncommitted" in l1, p.stdout)
        check("...e não diz 'waits to land'", "waits to land" not in l1, l1)
        check("...e é a única linha de a/r1",
              len(lines_of(p.stdout, "r1")) == 1, p.stdout)
        check("o registro segue esperando-dono",
              read_state(root, "r1")["estado"] == "esperando-dono")


def untracked_file():
    print("CS-8: arquivo novo não ignorado também segura a worktree")
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        add_run(root, "r1", Path(tmp) / "m1")
        git(root, "push", "-q", "origin", "main")
        tree = add_tree(root, tmp, "r1")
        (tree / "new.txt").write_text("x\n")
        p = pending(root)
        l1 = line_of(p.stdout, "r1")
        check("a linha nomeia a worktree e diz mudança sem commit",
              str(tree) in l1 and "uncommitted" in l1, p.stdout)


def locked_clean_tree():
    print("CS-8: worktree travada e limpa não é dita 'suja'")
    with tempfile.TemporaryDirectory() as tmp:
        root = make_repo(tmp)
        add_run(root, "r1", Path(tmp) / "m1")
        git(root, "push", "-q", "origin", "main")
        tree = add_tree(root, tmp, "r1")
        git(root, "worktree", "lock", str(tree))
        p = pending(root)
        l1 = line_of(p.stdout, "r1")
        check("a run segue na lista", l1 != "", p.stdout)
        check("a linha não fala em mudança sem commit",
              "uncommitted" not in l1, l1)
        data = json.loads(pending(root, "--json").stdout)
        entry = next((r for r in data.get("runs", []) if r.get("run") == "r1"), {})
        check("--json: sem `arvore_suja`", "arvore_suja" not in entry, entry)
        git(root, "worktree", "unlock", str(tree))


def help_says_it():
    print("CS-8: a ajuda de `pending` cita a worktree com mudança sem commit")
    p = pending(Path.cwd(), "--help")
    check("`pending --help` fala em 'uncommitted'",
          "uncommitted" in p.stdout and "names the worktree" in p.stdout,
          p.stdout)


if __name__ == "__main__":
    red_test()
    never_landed()
    untracked_file()
    locked_clean_tree()
    help_says_it()
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo passou")
