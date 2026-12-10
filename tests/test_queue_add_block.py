#!/usr/bin/env python3
"""CS-7 of docs/spec/blocos-de-fila.md: `cepa-queue add --block C`.

Run with `python3 tests/test_queue_add_block.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

  - `--block C` puts the item right after the last item of C, with `block: C`;
  - `--block C --before <item of B>` is refused and writes nothing;
  - `--block C --before <item of C>` inserts there, with `block: C`;
  - `--block Z` (undeclared) is refused listing the declared blocks;
  - `--block` on a queue without `blocks:` is refused;
  - a declared block with no items yet: the item goes to the end of the queue;
  - the result keeps `blocks:` and `cepa-queue validate` exits 0.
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


def test_end_of_block(base):
    d = git_repo(base, "end")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "C",
            "--no-commit", "--repo", ".")
    check("fim do C: exit 0", r.returncode == 0, r.stderr)
    check("fim do C: logo depois do último do C",
          ids(d) == ["b1", "b2", "c1", "c2", "novo", "x1"], ids(d))
    it = by_id(d, "novo") or {}
    check("fim do C: item com block: C", it.get("block") == "C", it)
    check("fim do C: why diz 'ainda não priorizado'",
          "ainda não priorizado" in str(it.get("why")), it.get("why"))
    check("fim do C: blocks: preservado", load(d).get("blocks") == BLOCKS,
          load(d).get("blocks"))
    v = run(d, "validate", "fila", "--repo", ".")
    check("fim do C: validate sai 0", v.returncode == 0, v.stdout + v.stderr)


def test_before_other_block_refused(base):
    d = git_repo(base, "fora")
    before = write_queue(d)
    r = run(d, "add", "fila", "outro", "--title", "t", "--block", "C",
            "--before", "b1", "--why", "w", "--no-commit", "--repo", ".")
    check("--before fora do C: exit 2", r.returncode == 2, r.stdout)
    check("--before fora do C: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)
    check("--before fora do C: mensagem cita o bloco do alvo e o C",
          "b1" in r.stderr and "'B'" in r.stderr and "'C'" in r.stderr,
          r.stderr)
    r2 = run(d, "add", "fila", "outro", "--title", "t", "--block", "C",
             "--before", "x1", "--why", "w", "--no-commit", "--repo", ".")
    check("--before item sem bloco com --block C: exit 2",
          r2.returncode == 2, r2.stdout)
    check("--before item sem bloco: mensagem diz que x1 não tem bloco",
          "x1 não tem bloco" in r2.stderr, r2.stderr)
    check("--before item sem bloco: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_before_same_block(base):
    d = git_repo(base, "dentro")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "C",
            "--before", "c2", "--why", "w", "--no-commit", "--repo", ".")
    check("--before dentro do C: exit 0", r.returncode == 0, r.stderr)
    check("--before dentro do C: posição antes do c2",
          ids(d) == ["b1", "b2", "c1", "novo", "c2", "x1"], ids(d))
    check("--before dentro do C: block: C",
          (by_id(d, "novo") or {}).get("block") == "C")
    v = run(d, "validate", "fila", "--repo", ".")
    check("--before dentro do C: validate sai 0", v.returncode == 0,
          v.stdout + v.stderr)


def test_undeclared(base):
    d = git_repo(base, "z")
    before = write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "Z",
            "--no-commit", "--repo", ".")
    check("--block Z: exit 2", r.returncode == 2, r.stdout)
    check("--block Z: lista os blocos declarados",
          all(b in r.stderr for b in ("B", "C", "D")) and "Z" in r.stderr,
          r.stderr)
    check("--block Z: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_no_blocks(base):
    d = git_repo(base, "sem")
    before = write_queue(d, [("i1", None), ("i2", None)], None)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "C",
            "--no-commit", "--repo", ".")
    check("fila sem blocks: exit 2", r.returncode == 2, r.stdout)
    check("fila sem blocks: mensagem diz que não há blocos",
          "blocks" in r.stderr, r.stderr)
    check("fila sem blocks: nada gravado",
          qpath(d).read_text(encoding="utf-8") == before)


def test_empty_block(base):
    d = git_repo(base, "vazio")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "D",
            "--no-commit", "--repo", ".")
    check("bloco D vazio: exit 0", r.returncode == 0, r.stderr)
    check("bloco D vazio: item no fim da fila",
          ids(d) == ["b1", "b2", "c1", "c2", "x1", "novo"], ids(d))
    check("bloco D vazio: block: D",
          (by_id(d, "novo") or {}).get("block") == "D")


def test_without_block_unchanged(base):
    d = git_repo(base, "semflag")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--no-commit",
            "--repo", ".")
    check("sem --block: exit 0", r.returncode == 0, r.stderr)
    check("sem --block: item no fim, sem campo block",
          ids(d)[-1] == "novo" and "block" not in (by_id(d, "novo") or {}),
          load(d)["items"][-1])


def main():
    with tempfile.TemporaryDirectory() as base:
        test_end_of_block(base)
        test_before_other_block_refused(base)
        test_before_same_block(base)
        test_undeclared(base)
        test_no_blocks(base)
        test_empty_block(base)
        test_without_block_unchanged(base)
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
