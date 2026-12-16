#!/usr/bin/env python3
"""CS-12 of docs/spec/blocos-de-fila.md: the `cepa` queue carries its blocks
A-F as fields, not as text in the `why`.

Run with `python3 tests/test_cepa_queue_blocks_migrated.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess on a copy of the queue as the
migration commit (df458f0d) left it. Of the live queue it asks only that it
validates and that no `why` went back to the "Bloco " prefix.

  - `cepa-queue validate cepa` exits 0;
  - `cepa-queue status cepa` shows the groups A to F, in that order, each
    header with the name that used to sit in the `why`'s parenthesis and with
    the total the CLI computes from the live file (the block's items except
    the dropped ones, as `block_progress` counts them);
  - the 26 migrated items (the ids that carry the "Bloco X (...)" prefix in
    commit 990c2241) are in blocks A-F as 5, 3, 5, 4, 2 and 7;
  - no `why` starts with "Bloco ";
  - the rest of each migrated `why` is the one recorded before the migration
    (commit 990c2241), minus the prefix "Bloco X (...) · posição N de 26 entre
    os abertos: ";
  - the items already `done` or `dropped` at 990c2241 and the item
    `blocos-de-fila` have no block.

The claims are about the migration, a fact of 2026-12-10, so they are read at its
commit: the owner regroups, reorders, renames and closes the blocks of the live
queue at will (first time on 2026-12-16) and the test stays green.
"""

import os
import re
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
QUEUE = REPO / ".claude" / "queues" / "cepa" / "queue.yaml"
BEFORE = "990c2241"  # last commit of the queue before the migration
AFTER = "df458f0d"  # the migration itself
PREFIX = re.compile(r"^Bloco ([A-F]) \(([^)]*)\) · posição \d+ de 26 entre os "
                    r"abertos: ")

EXPECTED = [("A", "o run perde tempo ou entrega errado", 5),
            ("B", "o pouso trava ou dá conselho errado", 3),
            ("C", "as perguntas do cepa run decide", 5),
            ("D", "a tela de fechamento do run", 4),
            ("E", "travas que atrapalham a construção", 2),
            ("F", "cosmético ou raro", 7)]

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {str(detail)[:600]}")
        FAILURES.append(name)


def run(cwd, *args):
    e = {k: v for k, v in os.environ.items()
         if k not in ("NO_COLOR", "CEPA_COLOR")}
    e["NO_COLOR"] = "1"
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd), env=e)


def repo_with_copy(base, text):
    d = Path(base) / "r"
    (d / ".claude" / "queues" / "cepa").mkdir(parents=True)
    (d / ".claude" / "queues" / "cepa" / "queue.yaml").write_text(
        text, encoding="utf-8")
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def queue_at(commit):
    """The text of the `cepa` queue at `commit`, or None."""
    r = subprocess.run(["git", "-C", str(REPO), "show",
                        f"{commit}:.claude/queues/cepa/queue.yaml"],
                       capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def old_items():
    text = queue_at(BEFORE)
    if text is None:
        return None
    return {it["id"]: it for it in yaml.safe_load(text)["items"]}


def check_live():
    text = QUEUE.read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory() as base:
        d = repo_with_copy(base, text)
        r = run(d, "validate", "cepa", "--repo", ".")
        check("fila viva: validate cepa sai 0", r.returncode == 0,
              r.stdout + r.stderr)
    starts = [it["id"] for it in yaml.safe_load(text).get("items") or []
              if str(it.get("why") or "").startswith("Bloco ")]
    check("fila viva: nenhum why começa com 'Bloco '", not starts, starts)


def main():
    check_live()
    text = queue_at(AFTER)
    check(f"histórico: a fila em {AFTER} existe", text is not None)
    if text is None:
        sys.exit(1)
    plan = yaml.safe_load(text)
    items = plan.get("items") or []

    old = old_items()
    # id -> (block, why without the prefix) of the items migrated at 990c2241
    migrated = {}
    for ident, it in (old or {}).items():
        m = PREFIX.match(str(it.get("why") or ""))
        if m:
            migrated[ident] = (m.group(1), str(it["why"])[m.end():])

    def live_total(bid):
        # `block_progress`: the block's items except the dropped ones
        return sum(1 for it in items if it.get("block") is not None
                   and str(it["block"]) == bid and it.get("status") != "dropped")

    with tempfile.TemporaryDirectory() as base:
        d = repo_with_copy(base, text)
        r = run(d, "validate", "cepa", "--repo", ".")
        check("validate cepa sai 0", r.returncode == 0, r.stdout + r.stderr)

        r = run(d, "status", "cepa", "--repo", ".")
        check("status cepa sai 0", r.returncode == 0, r.stderr)
        lines = r.stdout.splitlines()
        pos = []
        for bid, name, _ in EXPECTED:
            total = live_total(bid)
            hit = [i for i, l in enumerate(lines)
                   if re.search(rf"\b{bid} · {re.escape(name)} · \d+/{total}\b",
                                l)]
            check(f"status: grupo {bid} · {name} com {total} itens", hit,
                  r.stdout)
            pos.append(hit[0] if hit else None)
        if None not in pos:
            check("status: grupos na ordem A..F", pos == sorted(pos), pos)

    declared = [(b.get("id"), b.get("name")) for b in plan.get("blocks") or []]
    check("blocks: declara A-F com o nome do parêntese",
          declared == [(b, n) for b, n, _ in EXPECTED], declared)
    check("blocks: todo bloco tem objective",
          all(isinstance(b.get("objective"), str) and b["objective"].strip()
              for b in plan.get("blocks") or []), plan.get("blocks"))

    starts = [it["id"] for it in items
              if str(it.get("why") or "").startswith("Bloco ")]
    check("nenhum why começa com 'Bloco '", not starts, starts)

    counts = {}
    for it in items:
        if it["id"] in migrated and it.get("block") is not None:
            counts[it["block"]] = counts.get(it["block"], 0) + 1
    check("block: 26 itens, 5/3/5/4/2/7",
          counts == {b: n for b, _, n in EXPECTED}, counts)

    closed_before = {i for i, it in (old or {}).items()
                     if it.get("status") in ("done", "dropped")}
    loose = [it["id"] for it in items if it.get("block") is not None
             and (it["id"] in closed_before or it["id"] == "blocos-de-fila")]
    check("done, dropped e blocos-de-fila ficam sem bloco", not loose, loose)

    check(f"histórico: a fila em {BEFORE} existe", old is not None)
    if old is not None:
        expected_block, bad = migrated, []
        check("histórico: 26 why com o prefixo antes da migração",
              len(expected_block) == 26, len(expected_block))
        now = {it["id"]: it for it in items}
        for ident, (blk, rest) in expected_block.items():
            it = now.get(ident)
            if it is None:
                bad.append(f"{ident}: sumiu da fila")
            elif it.get("block") != blk:
                bad.append(f"{ident}: block {it.get('block')!r}, esperado {blk}")
            elif it.get("why") != rest:
                bad.append(f"{ident}: why mudou além do prefixo")
        check("cada item migrado: bloco do prefixo e o resto do why igual",
              not bad, bad)

    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")


if __name__ == "__main__":
    main()
