#!/usr/bin/env python3
"""CS-11 of docs/spec/blocos-de-fila.md: `cepa-queue batch --json` carries the
block of each batch item and that block's progress, and /common:next shows both.

Run with `python3 tests/test_queue_batch_block.py`. Surface: the CLI
`common/bin/cepa-queue` as a subprocess, plus the prose of common/commands/next.md.

  - next item in block C, 1 done of 5 (a dropped item in C stays out of the
    denominator): `block: C`, `block_progress` 1/5 with name and objective;
  - an item with no block, in a queue with blocks: `block: null`, no progress;
  - a queue without `blocks:`: no progress, the batch keeps its old fields;
  - the human output shows the "bloco C · nome · 1/5" line;
  - next.md reads the block and progress from `batch ... --json`.
"""

import json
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
NEXT_MD = REPO / "common" / "commands" / "next.md"

FAILURES = []

BLOCKS = [{"id": "C", "name": "terceiro", "objective": "fazer o C"}]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args):
    e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "CEPA_COLOR")}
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


def write_queue(d, layout, blocks=None):
    """`layout`: list of (id, block or None, status)."""
    items = []
    for ident, block, status in layout:
        it = {"id": ident, "title": f"titulo {ident}", "why": f"porque {ident}",
              "status": status, "blocked_by": [], "human_pending": None}
        if status == "done":
            it["evidence"] = "commit abc"
        if status == "dropped":
            it["evidence"] = "descartado: nao vale mais"
        if block is not None:
            it["block"] = block
        items.append(it)
    body = {"schema_version": 2, "mode": "single-track", "queue": "fila",
            "source": "docs/spec/x.md"}
    if blocks is not None:
        body["blocks"] = blocks
    body["items"] = items
    p = d / ".claude" / "queues" / "fila" / "queue.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                 encoding="utf-8")


C_LAYOUT = [("c1", "C", "done"), ("c2", "C", "pending"), ("c3", "C", "pending"),
            ("c4", "C", "pending"), ("c5", "C", "pending"),
            ("c6", "C", "dropped"), ("x1", None, "pending")]


def batch_json(d, *extra):
    r = run(d, "batch", "fila", "--max", "1", "--json", "--repo", ".", *extra)
    try:
        return r, json.loads(r.stdout)
    except ValueError:
        return r, {}


def test_block_and_progress(base):
    d = git_repo(base, "withblock")
    write_queue(d, C_LAYOUT, BLOCKS)
    r, out = batch_json(d)
    check("batch --json sai com código 0", r.returncode == 0, r.stderr)
    entry = (out.get("batch") or [{}])[0]
    check("o item do lote é o c2", entry.get("id") == "c2", str(entry))
    check("o item traz block C", entry.get("block") == "C", str(entry))
    bp = entry.get("block_progress") or {}
    check("progresso 1/5, com o descartado fora do total",
          (bp.get("done"), bp.get("total")) == (1, 5), str(bp))
    check("o progresso traz id, nome e objetivo",
          (bp.get("id"), bp.get("name"), bp.get("objective"))
          == ("C", "terceiro", "fazer o C"), str(bp))
    check("os campos antigos continuam",
          all(k in entry for k in ("title", "why", "blocked_by", "pendencias")),
          str(entry))


def test_item_without_block(base):
    d = git_repo(base, "noblockitem")
    write_queue(d, [("c1", "C", "done"), ("x1", None, "pending")], BLOCKS)
    r, out = batch_json(d)
    entry = (out.get("batch") or [{}])[0]
    check("item sem bloco: x1 é o do lote", entry.get("id") == "x1", str(entry))
    check("item sem bloco: block é null", "block" in entry
          and entry["block"] is None, str(entry))
    check("item sem bloco: sem progresso", not entry.get("block_progress"),
          str(entry))


def test_queue_without_blocks(base):
    d = git_repo(base, "noblocks")
    write_queue(d, [("a1", None, "pending")])
    r, out = batch_json(d)
    entry = (out.get("batch") or [{}])[0]
    check("fila sem blocks: o lote sai", entry.get("id") == "a1", r.stderr)
    check("fila sem blocks: block null e sem progresso",
          entry.get("block") is None and not entry.get("block_progress"),
          str(entry))


def test_human_output(base):
    d = git_repo(base, "human")
    write_queue(d, C_LAYOUT, BLOCKS)
    r = run(d, "batch", "fila", "--max", "1", "--repo", ".")
    check("saída humana mostra 'bloco C · terceiro · 1/5'",
          "bloco C · terceiro · 1/5" in r.stdout, r.stdout)


def test_next_prose():
    f = NEXT_MD.read_text(encoding="utf-8")
    clean = f.replace("`", "")
    check("next.md lê o bloco do `cepa-queue batch ... --json`",
          "cepa-queue batch" in clean and "--json" in clean
          and "block_progress" in f, "o bloco e o progresso vêm do comando")
    check("next.md mostra a linha 'bloco:' no relatório", "bloco:" in f)
    check("next.md só usa o bloco quando batch[0].id é o do candidato",
          "batch[0].id" in f and "omit the block" in f.lower(),
          "o bloco de outro item não pode aparecer sob o candidato")
    flat = " ".join(clean.split())
    check("next.md diz que nunca escolhe o candidato pelo bloco",
          "never filters the queue by it and never chooses the candidate by it"
          in flat, "a negação precisa estar na frase")
    check("next.md diz 'Never count by eye' para o progresso",
          "Never count by eye" in flat, "o progresso vem do comando")
    check("next.md diz que só mostra o bloco, nunca filtra",
          "never filter" in f.lower() or "never filters" in f.lower(), "")


def main():
    with tempfile.TemporaryDirectory() as base:
        for t in (test_block_and_progress, test_item_without_block,
                  test_queue_without_blocks, test_human_output):
            t(base)
    test_next_prose()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
