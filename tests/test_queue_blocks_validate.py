#!/usr/bin/env python3
"""CS-1 of docs/spec/blocos-de-fila.md: `validate` understands `blocks:` and `block:`.

Run with `python3 tests/test_queue_blocks_validate.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

  - blocks A and B with the A items all before the B ones: valid;
  - an A item sitting between two B items: refused, citing the item;
  - an item pointing to a block not declared in `blocks:`: refused, citing
    the item and the block;
  - a queue without `blocks:` stays valid;
  - an item WITHOUT `block:` between two A items does not break contiguity.
"""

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
CEPA_PLAN = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []

BLOCKS = [{"id": "A", "name": "primeiro", "objective": "fazer o A"},
          {"id": "B", "name": "segundo", "objective": "fazer o B"}]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(repo, *args):
    return subprocess.run([sys.executable, str(CEPA_PLAN)] + list(args),
                          capture_output=True, text=True, cwd=str(repo))


def git_repo(base, given_name):
    d = Path(base) / given_name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    return d


def write_plan(d, layout, blocks=None):
    """`layout`: list of (item id, block or None)."""
    items = []
    for ident, block in layout:
        it = {"id": ident, "title": f"item {ident}", "why": "porque sim",
              "status": "pending", "blocked_by": [], "human_pending": None}
        if block is not None:
            it["block"] = block
        items.append(it)
    body = {"schema_version": 2, "mode": "single-track", "queue": "fila",
            "source": "docs/spec/x.md"}
    if blocks is not None:
        body["blocks"] = blocks
    body["items"] = items
    target = d / "fila.yaml"
    target.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                      encoding="utf-8")
    return target


def test_valid_blocks(base):
    d = git_repo(base, "ok")
    t = write_plan(d, [("a1", "A"), ("a2", "A"), ("b1", "B")], BLOCKS)
    r = run(d, "validate", str(t))
    check("A antes de B: exit 0", r.returncode == 0, r.stdout + r.stderr)


def test_interleaved(base):
    d = git_repo(base, "inter")
    t = write_plan(d, [("b1", "B"), ("a1", "A"), ("b2", "B")], BLOCKS)
    r = run(d, "validate", str(t))
    out = r.stdout + r.stderr
    check("item do A entre dois do B: exit != 0", r.returncode != 0, out)
    check("e a saída cita o item intercalado", "a1" in out, out)
    check("e o item que reabre o B", "b2" in out, out)
    t = write_plan(d, [("a1", "A"), ("b1", "B"), ("a2", "A")], BLOCKS)
    r = run(d, "validate", str(t))
    check("A, B, A: exit != 0 citando o item que reabre", r.returncode != 0
          and "a2" in r.stdout + r.stderr, r.stdout + r.stderr)
    three = BLOCKS + [{"id": "C", "name": "terceiro", "objective": "fazer o C"}]
    t = write_plan(d, [("a1", "A"), ("b1", "B"), ("c1", "C"), ("a2", "A")],
                   three)
    r = run(d, "validate", str(t))
    check("A, B, C, A: exit != 0 citando o item que reabre", r.returncode != 0
          and "a2" in r.stdout + r.stderr, r.stdout + r.stderr)


def test_undeclared(base):
    d = git_repo(base, "undecl")
    t = write_plan(d, [("a1", "A"), ("z1", "Z")], BLOCKS)
    r = run(d, "validate", str(t))
    out = r.stdout + r.stderr
    check("bloco Z não declarado: exit != 0", r.returncode != 0, out)
    check("e a saída cita o item e o bloco", "z1" in out and "Z" in out, out)
    t = write_plan(d, [("a1", "A"), ("n1", 1)], BLOCKS)
    r = run(d, "validate", str(t))
    out = r.stdout + r.stderr
    check("block: 1 (não texto): recusado como não declarado, sem traceback",
          r.returncode == 2 and "n1" in out and "Traceback" not in out, out)
    t = write_plan(d, [("a1", "A")], None)
    r = run(d, "validate", str(t))
    check("block: sem blocks: na fila: exit != 0", r.returncode != 0,
          r.stdout + r.stderr)


def test_no_blocks(base):
    d = git_repo(base, "sem")
    t = write_plan(d, [("a1", None), ("a2", None)], None)
    r = run(d, "validate", str(t))
    check("fila sem blocks continua válida", r.returncode == 0,
          r.stdout + r.stderr)


def test_item_without_block_between(base):
    d = git_repo(base, "livre")
    t = write_plan(d, [("a1", "A"), ("x1", None), ("a2", "A"), ("b1", "B")],
                   BLOCKS)
    r = run(d, "validate", str(t))
    check("item sem block entre dois do A: exit 0", r.returncode == 0,
          r.stdout + r.stderr)


def test_malformed_blocks(base):
    d = git_repo(base, "mal")
    t = write_plan(d, [("a1", "A")],
                   [{"id": "A", "name": "x", "objective": ""}])
    check("bloco sem objective: exit != 0",
          run(d, "validate", str(t)).returncode != 0)
    t = write_plan(d, [("a1", "A")], [BLOCKS[0], dict(BLOCKS[0])])
    check("id de bloco repetido: exit != 0",
          run(d, "validate", str(t)).returncode != 0)


def main():
    with tempfile.TemporaryDirectory() as base:
        for fn in (test_valid_blocks, test_interleaved, test_undeclared,
                   test_no_blocks, test_item_without_block_between,
                   test_malformed_blocks):
            print(f"\n{fn.__name__}")
            fn(base)
    print()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s): {FAILURES}")
        return 1
    print("all green")
    return 0


if __name__ == "__main__":
    sys.exit(main())
