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
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
