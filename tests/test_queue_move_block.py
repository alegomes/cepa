#!/usr/bin/env python3
"""CS-8 of docs/spec/blocos-de-fila.md: `cepa-queue move <fila> <id> --block C`.

Run with `python3 tests/test_queue_move_block.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

  - moving an item of B to C leaves `block: C` right after the last item of C;
  - moving to a block with no items yet sends it to the end of the queue;
  - moving to the block it already has is a no-op success;
  - undeclared block or unknown id: exit 2, file unchanged;
  - `cepa-queue validate` exits 0 afterwards.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []

BLOCKS = [{"id": "B", "name": "segundo", "objective": "fazer o B"},
          {"id": "C", "name": "terceiro", "objective": "fazer o C"},
          {"id": "D", "name": "quarto", "objective": "fazer o D"}]

LAYOUT = [("b1", "B"), ("b2", "B"), ("c1", "C"), ("c2", "C"), ("x1", None)]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args):
    e = {k: v for k, v in os.environ.items()
         if k not in ("NO_COLOR", "CEPA_COLOR")}
    e["NO_COLOR"] = "1"
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd), env=e)


def git_repo(base, given_name):
    d = Path(base) / given_name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def qpath(d):
    return d / ".claude" / "queues" / "fila" / "queue.yaml"


def write_queue(d, layout=LAYOUT, blocks=BLOCKS):
    items = []
    for ident, block in layout:
        it = {"id": ident, "title": f"titulo {ident}", "why": f"porque {ident}",
              "status": "pending", "blocked_by": [], "human_pending": None}
        if block is not None:
            it["block"] = block
        items.append(it)
    body = {"schema_version": 2, "mode": "single-track", "queue": "fila",
            "source": "docs/spec/x.md"}
    if blocks is not None:
        body["blocks"] = blocks
    body["items"] = items
    p = qpath(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                 encoding="utf-8")
    return p.read_text(encoding="utf-8")


def load(d):
    return yaml.safe_load(qpath(d).read_text(encoding="utf-8"))


def ids(d):
    return [str(it["id"]) for it in load(d)["items"]]


def by_id(d, ident):
    return next((it for it in load(d)["items"] if str(it["id"]) == ident), None)


def test_move(base):
    d = git_repo(base, "mv")
    write_queue(d)
    before = load(d)["items"]
    r = run(d, "move", "fila", "b1", "--block", "C", "--no-commit", "--repo", ".")
    check("move b1 -> C: exit 0", r.returncode == 0, r.stderr)
    check("move b1 -> C: mensagem diz 'posição 4 de 5'",
          "posição 4 de 5" in r.stdout and "b1 movido para o bloco 'C'"
          in r.stdout, r.stdout)
    check("move b1 -> C: logo depois do último do C",
          ids(d) == ["b2", "c1", "c2", "b1", "x1"], ids(d))
    it = by_id(d, "b1") or {}
    check("move b1 -> C: block: C", it.get("block") == "C", it)
    orig = next(x for x in before if x["id"] == "b1")
    check("move b1 -> C: só o block mudou",
          {k: v for k, v in it.items() if k != "block"}
          == {k: v for k, v in orig.items() if k != "block"}, it)
    check("move b1 -> C: blocks: preservado", load(d).get("blocks") == BLOCKS)
    v = run(d, "validate", "fila", "--repo", ".")
    check("move b1 -> C: validate sai 0", v.returncode == 0, v.stdout + v.stderr)


def test_validate_before(base):
    d = git_repo(base, "pre")
    write_queue(d)
    v = run(d, "validate", "fila", "--repo", ".")
    check("antes: validate sai 0", v.returncode == 0, v.stdout + v.stderr)


def test_empty_block(base):
    d = git_repo(base, "vazio")
    write_queue(d)
    r = run(d, "move", "fila", "b1", "--block", "D", "--no-commit", "--repo", ".")
    check("bloco D vazio: exit 0", r.returncode == 0, r.stderr)
    check("bloco D vazio: item no fim da fila",
          ids(d) == ["b2", "c1", "c2", "x1", "b1"], ids(d))
    check("bloco D vazio: block: D", (by_id(d, "b1") or {}).get("block") == "D")
    v = run(d, "validate", "fila", "--repo", ".")
    check("bloco D vazio: validate sai 0", v.returncode == 0, v.stdout + v.stderr)


def test_same_block(base):
    d = git_repo(base, "mesmo")
    before = write_queue(d)
    r = run(d, "move", "fila", "b1", "--block", "B", "--no-commit", "--repo", ".")
    check("mesmo bloco: exit 0", r.returncode == 0, r.stderr)
    check("mesmo bloco: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_undeclared(base):
    d = git_repo(base, "z")
    before = write_queue(d)
    r = run(d, "move", "fila", "b1", "--block", "Z", "--no-commit", "--repo", ".")
    check("--block Z: exit 2", r.returncode == 2, r.stdout)
    check("--block Z: lista os blocos declarados",
          "não está declarado" in r.stderr
          and all(b in r.stderr for b in ("B", "C", "D")), r.stderr)
    check("--block Z: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_unknown_id(base):
    d = git_repo(base, "id")
    before = write_queue(d)
    r = run(d, "move", "fila", "nope", "--block", "C", "--no-commit", "--repo", ".")
    check("id desconhecido: exit 2", r.returncode == 2, r.stdout)
    check("id desconhecido: mensagem cita o id",
          "'nope' não existe" in r.stderr, r.stderr)
    check("id desconhecido: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_item_after_target(base):
    d = git_repo(base, "depois")
    write_queue(d, [("b1", "B"), ("b2", "B"), ("c1", "C"), ("c2", "C")])
    r = run(d, "move", "fila", "c1", "--block", "B", "--no-commit", "--repo", ".")
    check("item depois do alvo: exit 0", r.returncode == 0, r.stderr)
    check("item depois do alvo: ordem b1 b2 c1 c2",
          ids(d) == ["b1", "b2", "c1", "c2"], ids(d))
    check("item depois do alvo: c1 com block: B",
          (by_id(d, "c1") or {}).get("block") == "B")
    v = run(d, "validate", "fila", "--repo", ".")
    check("item depois do alvo: validate sai 0", v.returncode == 0,
          v.stdout + v.stderr)


def test_leaves_middle_of_block(base):
    d = git_repo(base, "meio")
    write_queue(d, [("b1", "B"), ("c1", "C"), ("c2", "C"), ("c3", "C")])
    r = run(d, "move", "fila", "c2", "--block", "B", "--no-commit", "--repo", ".")
    check("sai do meio do bloco: exit 0", r.returncode == 0, r.stderr)
    check("sai do meio do bloco: ordem b1 c2 c1 c3",
          ids(d) == ["b1", "c2", "c1", "c3"], ids(d))
    check("sai do meio do bloco: c2 com block: B",
          (by_id(d, "c2") or {}).get("block") == "B")
    v = run(d, "validate", "fila", "--repo", ".")
    check("sai do meio do bloco: validate sai 0", v.returncode == 0,
          v.stdout + v.stderr)


def git(d, *args):
    return subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                           "user.name=t", *args], capture_output=True,
                          text=True, check=True).stdout


def test_default_commit(base):
    d = git_repo(base, "commit")
    write_queue(d)
    (d / "outro.txt").write_text("a\n", encoding="utf-8")
    git(d, "add", "-f", "--", "outro.txt", str(qpath(d).relative_to(d)))
    git(d, "commit", "-q", "-m", "base")
    (d / "outro.txt").write_text("a\nsujo\n", encoding="utf-8")
    head0 = git(d, "rev-parse", "HEAD").strip()
    r = run(d, "move", "fila", "b1", "--block", "C", "--repo", ".")
    check("commit padrão: exit 0", r.returncode == 0, r.stderr)
    head1 = git(d, "rev-parse", "HEAD").strip()
    check("commit padrão: nasceu um commit novo", head0 != head1)
    touched = git(d, "show", "--name-only", "--format=", "HEAD").split()
    check("commit padrão: só o queue.yaml entrou",
          touched == [".claude/queues/fila/queue.yaml"], touched)
    check("commit padrão: mensagem cita o move",
          "move b1 to block C" in git(d, "log", "-1", "--format=%s"))
    status = git(d, "status", "--porcelain")
    check("commit padrão: arquivo alheio segue sujo e fora do commit",
          " M outro.txt" in status and "queue.yaml" not in status, status)


def test_missing_queue(base):
    d = git_repo(base, "sem-fila")
    r = run(d, "move", "fila", "b1", "--block", "C", "--no-commit", "--repo", ".")
    check("fila inexistente: exit 2", r.returncode == 2, r.stdout + r.stderr)
    check("fila inexistente: dica 'crie a fila primeiro'",
          "crie a fila primeiro" in r.stderr, r.stderr)


def test_waves_plan(base):
    d = git_repo(base, "ondas")
    write_queue(d)
    plan = load(d)
    plan["mode"] = "parallel-waves"
    qpath(d).write_text(yaml.dump(plan, allow_unicode=True, sort_keys=False),
                        encoding="utf-8")
    before = qpath(d).read_text(encoding="utf-8")
    r = run(d, "move", "fila", "b1", "--block", "C", "--no-commit", "--repo", ".")
    check("plano de ondas: exit 3", r.returncode == 3, r.stdout + r.stderr)
    check("plano de ondas: mensagem diz que não é fila",
          "não uma fila" in r.stderr, r.stderr)
    check("plano de ondas: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_result_gaps(base):
    d = git_repo(base, "lacuna")
    write_queue(d)
    plan = load(d)
    for it in plan["items"]:
        if it["id"] == "x1":
            it["why"] = ""
    qpath(d).write_text(yaml.dump(plan, allow_unicode=True, sort_keys=False),
                        encoding="utf-8")
    before = qpath(d).read_text(encoding="utf-8")
    r = run(d, "move", "fila", "b1", "--block", "C", "--no-commit", "--repo", ".")
    check("lacuna no resultado: exit 2", r.returncode == 2, r.stdout + r.stderr)
    check("lacuna no resultado: mensagem 'lacuna(s) no resultado'",
          "lacuna(s) no resultado" in r.stderr and "x1" in r.stderr, r.stderr)
    check("lacuna no resultado: arquivo idêntico byte a byte",
          qpath(d).read_text(encoding="utf-8") == before)


def test_no_commit_flag(base):
    d = git_repo(base, "semcommit")
    write_queue(d)
    rel = str(qpath(d).relative_to(d))
    git(d, "add", "-f", "--", rel)
    git(d, "commit", "-q", "-m", "base")
    head0 = git(d, "rev-parse", "HEAD").strip()
    r = run(d, "move", "fila", "b1", "--block", "C", "--no-commit", "--repo", ".")
    check("--no-commit: exit 0", r.returncode == 0, r.stderr)
    check("--no-commit: HEAD não mudou",
          git(d, "rev-parse", "HEAD").strip() == head0)
    status = git(d, "status", "--porcelain")
    check("--no-commit: queue.yaml aparece modificado",
          f" M {rel}" in status, status)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_validate_before(base)
        test_move(base)
        test_empty_block(base)
        test_same_block(base)
        test_undeclared(base)
        test_unknown_id(base)
        test_item_after_target(base)
        test_leaves_middle_of_block(base)
        test_default_commit(base)
        test_no_commit_flag(base)
        test_missing_queue(base)
        test_waves_plan(base)
        test_result_gaps(base)
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
