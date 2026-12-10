#!/usr/bin/env python3
"""CS-6 of docs/spec/blocos-de-fila.md: `cepa-queue status` groups the items by block.

Run with `python3 tests/test_queue_status_blocks.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

  - a queue with blocks: one header "<id> · <name> · done/total" per block with
    its items under it, and the items with no block in a group "sem bloco";
  - dropped items stay out of the block's denominator;
  - the same in the decorated terminal renderer (CEPA_COLOR=always);
  - `--status` filters the items listed, not the block's progress;
  - `--json` carries `block` on each item and a `blocos` list;
  - a queue without `blocks:` keeps the status-grouped output.
"""

import json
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
ANSI = re.compile(r"\x1b\[[0-9;]*m")

FAILURES = []

BLOCKS = [{"id": "A", "name": "primeiro", "objective": "fazer o A"},
          {"id": "B", "name": "segundo", "objective": "fazer o B"}]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args, env=None):
    e = {k: v for k, v in os.environ.items()
         if k not in ("NO_COLOR", "CEPA_COLOR")}
    e.update(env or {})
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
        if status == "blocked":
            it["evidence"] = "Condicao de fora: o dono precisa decidir X"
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


BASIC = [("a1", "A", "done"), ("a2", "A", "pending"), ("x1", None, "pending")]


def first(lines, needle):
    return next((i for i, l in enumerate(lines) if needle in l), None)


def check_grouped(label, out):
    lines = out.splitlines()
    ha = first(lines, "A · primeiro · 1/2")
    hs = first(lines, "sem bloco")
    check(f"{label}: header do A com progresso 1/2", ha is not None, out)
    check(f"{label}: grupo 'sem bloco'", hs is not None, out)
    if ha is None or hs is None:
        return
    check(f"{label}: grupo A antes de 'sem bloco'", ha < hs, out)
    a1 = first(lines[ha:], "a1")
    a2 = first(lines[ha:], "a2")
    check(f"{label}: os dois itens do A abaixo do header e antes de 'sem bloco'",
          a1 is not None and a2 is not None
          and ha + a1 < hs and ha + a2 < hs, out)
    x1 = first(lines[hs:], "x1")
    check(f"{label}: x1 abaixo de 'sem bloco'", x1 is not None, out)
    check(f"{label}: sem o agrupamento por status",
          "pendentes (" not in out, out)


def test_plain(base):
    d = git_repo(base, "plain")
    write_queue(d, BASIC, BLOCKS[:1])
    r = run(d, "status", "fila", "--repo", ".", env={"NO_COLOR": "1"})
    check("plain: exit 0", r.returncode == 0, r.stderr)
    check_grouped("plain", r.stdout)
    lines = r.stdout.splitlines()
    ha = first(lines, "A · primeiro · 1/2")
    if ha is not None:
        under = "\n".join(lines[ha:first(lines, "sem bloco")])
        check("plain: cada item mostra o status", "concluíd" in under
              and "pendent" in under, under)


def test_order(base):
    d = git_repo(base, "order")
    write_queue(d, [("x0", None, "pending"), ("b1", "B", "pending"),
                    ("a1", "A", "pending"), ("c1", "C", "pending")],
                BLOCKS + [{"id": "C", "name": "terceiro", "objective": "c"},
                          {"id": "D", "name": "vazio", "objective": "d"}])
    # invalid contiguity does not matter for status; order is first-appearance
    r = run(d, "status", "fila", "--repo", ".", env={"NO_COLOR": "1"})
    lines = r.stdout.splitlines()
    pos = [first(lines, h) for h in ("B · segundo · 0/1", "A · primeiro · 0/1",
                                     "C · terceiro · 0/1", "D · vazio · 0/0",
                                     "sem bloco")]
    check("ordem: B, A, C, D vazio, sem bloco por último",
          None not in pos and pos == sorted(pos), r.stdout)


def test_dropped(base):
    d = git_repo(base, "dropped")
    write_queue(d, [("a1", "A", "done"), ("a2", "A", "pending"),
                    ("a3", "A", "dropped")], BLOCKS[:1])
    r = run(d, "status", "fila", "--repo", ".", env={"NO_COLOR": "1"})
    check("descartado fora do denominador: 1/2", "A · primeiro · 1/2" in r.stdout,
          r.stdout)
    check("o descartado continua listado", "a3" in r.stdout, r.stdout)
    check("sem itens soltos: nada de 'sem bloco'", "sem bloco" not in r.stdout,
          r.stdout)


def test_screen(base):
    d = git_repo(base, "screen")
    write_queue(d, BASIC, BLOCKS[:1])
    r = run(d, "status", "fila", "--repo", ".", env={"CEPA_COLOR": "always"})
    check("tela: exit 0", r.returncode == 0, r.stderr)
    check("tela: usou cor", "\x1b[" in r.stdout, repr(r.stdout[:200]))
    check_grouped("tela", ANSI.sub("", r.stdout))


def test_filter(base):
    d = git_repo(base, "filter")
    write_queue(d, BASIC + [("b1", "B", "done")], BLOCKS)
    for label, env in (("plain", {"NO_COLOR": "1"}),
                       ("tela", {"CEPA_COLOR": "always"})):
        r = run(d, "status", "fila", "--status", "pending", "--repo", ".",
                env=env)
        out = ANSI.sub("", r.stdout)
        check(f"filtro {label}: progresso do bloco inteiro (1/2)",
              "A · primeiro · 1/2" in out, out)
        body = out.split("A · primeiro", 1)[-1]
        check(f"filtro {label}: só o item pendente do A", "a2" in body
              and "a1" not in body, out)
        check(f"filtro {label}: grupo sem item visível omitido",
              "B · segundo" not in out, out)
        check(f"filtro {label}: sem bloco lista o pendente", "x1" in out, out)


def test_json(base):
    d = git_repo(base, "json")
    write_queue(d, BASIC, BLOCKS)
    r = run(d, "status", "fila", "--json", "--repo", ".")
    try:
        data = json.loads(r.stdout)
    except ValueError:
        check("json: saída é JSON", False, r.stdout + r.stderr)
        return
    by_id = {i["id"]: i for i in data.get("items", [])}
    check("json: item traz block", by_id.get("a1", {}).get("block") == "A"
          and "block" in by_id.get("x1", {}) and by_id["x1"]["block"] is None,
          str(by_id))
    check("json: lista blocos com progresso",
          data.get("blocos") == [
              {"id": "A", "name": "primeiro", "objective": "fazer o A",
               "done": 1, "total": 2},
              {"id": "B", "name": "segundo", "objective": "fazer o B",
               "done": 0, "total": 0}], str(data.get("blocos")))


def test_no_blocks(base):
    d = git_repo(base, "plainq")
    write_queue(d, [("p1", None, "pending"), ("d1", None, "done")])
    r = run(d, "status", "fila", "--repo", ".", env={"NO_COLOR": "1"})
    check("sem blocks: continua agrupado por status",
          "pendentes (1)" in r.stdout and "concluídos (1)" in r.stdout,
          r.stdout)
    check("sem blocks: nada de 'sem bloco'", "sem bloco" not in r.stdout,
          r.stdout)
    r = run(d, "status", "fila", "--json", "--repo", ".")
    check("sem blocks: json sem `blocos`", "blocos" not in json.loads(r.stdout),
          r.stdout)


def test_screen_status_marker(base):
    d = git_repo(base, "marker")
    write_queue(d, BASIC, BLOCKS[:1])
    r = run(d, "status", "fila", "--repo", ".", env={"CEPA_COLOR": "always"})
    lines = ANSI.sub("", r.stdout).splitlines()
    a2 = next((l for l in lines if l.strip().startswith("2") and "a2" in l), "")
    a1 = next((l for l in lines if "a1" in l), "")
    check("tela: item aberto mostra o glifo e o rótulo do status",
          "○ pendentes" in a2, a2)
    check("tela: item concluído termina com o glifo ✓",
          a1.rstrip().endswith("✓"), a1)


def test_undeclared_block(base):
    d = git_repo(base, "undeclared")
    write_queue(d, [("a1", "A", "pending"), ("z1", "Z", "pending")], BLOCKS[:1])
    for label, env in (("plain", {"NO_COLOR": "1"}),
                       ("tela", {"CEPA_COLOR": "always"})):
        r = run(d, "status", "fila", "--repo", ".", env=env)
        out = ANSI.sub("", r.stdout)
        lines = out.splitlines()
        hs = first(lines, "sem bloco")
        check(f"bloco não declarado {label}: item sob 'sem bloco'",
              r.returncode == 0 and hs is not None
              and first(lines[hs:], "z1") is not None, out + r.stderr)


def test_malformed_blocks(base):
    d = git_repo(base, "malformed")
    write_queue(d, BASIC, ["solto", {"name": "sem id"}, BLOCKS[0]])
    for label, env in (("plain", {"NO_COLOR": "1"}),
                       ("tela", {"CEPA_COLOR": "always"})):
        r = run(d, "status", "fila", "--repo", ".", env=env)
        out = ANSI.sub("", r.stdout)
        check(f"blocks malformado {label}: não quebra e o A segue 1/2",
              r.returncode == 0 and "A · primeiro · 1/2" in out,
              out + r.stderr)
    r = run(d, "status", "fila", "--json", "--repo", ".")
    try:
        ids = [b["id"] for b in json.loads(r.stdout).get("blocos", [])]
    except ValueError:
        ids = None
    check("blocks malformado json: só o bloco válido", ids == ["A"],
          r.stdout + r.stderr)


def test_screen_blocked_reason(base):
    d = git_repo(base, "reason")
    write_queue(d, [("a1", "A", "blocked"), ("x1", None, "pending")],
                BLOCKS[:1])
    r = run(d, "status", "fila", "--repo", ".", env={"CEPA_COLOR": "always"})
    check("tela, com blocos: item bloqueado mostra '↳ motivo:'",
          "↳ motivo:" in ANSI.sub("", r.stdout), ANSI.sub("", r.stdout))
    d = git_repo(base, "reason2")
    write_queue(d, [("a1", None, "blocked")])
    r = run(d, "status", "fila", "--repo", ".", env={"CEPA_COLOR": "always"})
    check("tela, sem blocos: item bloqueado mostra '↳ motivo:'",
          "↳ motivo:" in ANSI.sub("", r.stdout), ANSI.sub("", r.stdout))


def main():
    with tempfile.TemporaryDirectory() as base:
        for t in (test_plain, test_order, test_dropped, test_screen,
                  test_filter, test_json, test_no_blocks,
                  test_screen_status_marker, test_undeclared_block,
                  test_malformed_blocks, test_screen_blocked_reason):
            t(base)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
