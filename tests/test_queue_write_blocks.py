#!/usr/bin/env python3
"""CS-10 of docs/spec/blocos-de-fila.md: `cepa-queue write --blocks`.

Run with `python3 tests/test_queue_write_blocks.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess.

  - 12 open items + `--blocks FILE`: `blocks:` in the header, `block:` on every
    open item, `validate` exits 0, and stdout lists each block;
  - 10+ open items without blocks: refused (exit 2) unless `--no-blocks`;
  - under 10 open items: no `blocks:`, and `--blocks` is refused;
  - refusals (unknown id, item in two blocks, open item left out, interleaved)
    write nothing;
  - a rewrite without `--blocks` keeps `blocks:` and `block:` from disk;
    a rewrite with `--blocks` replaces them.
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

FAILURES = []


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


def load(d):
    if not qpath(d).is_file():
        return {"items": []}
    return yaml.safe_load(qpath(d).read_text(encoding="utf-8"))


def make_spec(d, n):
    parts = ["# Spec\n\n## Critérios de sucesso\n"]
    for i in range(1, n + 1):
        parts.append(f"\n### CS-{i}: critério {i}\n\n"
                     f"**Superfície:** arquivo{i}.py\n\n"
                     f"**Teste vermelho:** o teste {i} falha hoje.\n")
    p = d / "spec.md"
    p.write_text("".join(parts), encoding="utf-8")
    return p


def blocks_file(d, groups, name="b.json"):
    """groups: list of (id, [item ids])."""
    data = [{"id": bid, "name": f"nome {bid}", "objective": f"objetivo {bid}",
             "items": its} for bid, its in groups]
    p = d / name
    p.write_text(json.dumps(data), encoding="utf-8")
    return p


def cs(a, b):
    return [f"CS-{i}" for i in range(a, b + 1)]


def write(d, *extra):
    return run(d, "write", "fila", "--from-spec", "spec.md", "--repo", ".", *extra)


def test_twelve_with_blocks(base):
    d = git_repo(base, "doze")
    make_spec(d, 12)
    bf = blocks_file(d, [("A", cs(1, 4)), ("B", cs(5, 8)), ("C", cs(9, 12))])
    r = write(d, "--blocks", str(bf))
    check("12+blocks: exit 0", r.returncode == 0, r.stderr)
    plan = load(d)
    check("12+blocks: blocks não vazio e sem items",
          [b["id"] for b in plan.get("blocks", [])] == ["A", "B", "C"]
          and all(set(b) == {"id", "name", "objective"} for b in plan["blocks"]),
          plan.get("blocks"))
    check("12+blocks: todo item aberto com block",
          len(plan["items"]) == 12 and all(it.get("block") for it in plan["items"]),
          plan["items"])
    check("12+blocks: CS-5 está no B",
          (plan["items"][4:5] or [{}])[0].get("block") == "B")
    keys = list(plan)
    check("12+blocks: blocks antes de items",
          keys.index("blocks") < keys.index("items"), keys)
    v = run(d, "validate", "fila", "--repo", ".")
    check("12+blocks: validate sai 0", v.returncode == 0, v.stdout + v.stderr)
    out = r.stdout
    check("12+blocks: relatório lista nome e objetivo de cada bloco",
          all(f"{b} · nome {b} · objetivo {b}" in out for b in "ABC"), out)
    check("12+blocks: relatório lista itens do bloco",
          "itens: CS-1, CS-2, CS-3, CS-4" in out
          and "itens: CS-9, CS-10, CS-11, CS-12" in out, out)


def test_twelve_without_blocks(base):
    d = git_repo(base, "semblocos")
    make_spec(d, 12)
    r = write(d)
    check("12 sem blocks: exit 2", r.returncode == 2, r.stdout)
    check("12 sem blocks: nada gravado", not qpath(d).exists())
    check("12 sem blocks: mensagem cita --blocks e --no-blocks",
          "--blocks" in r.stderr and "--no-blocks" in r.stderr, r.stderr)
    r2 = write(d, "--no-blocks")
    check("12 --no-blocks: exit 0", r2.returncode == 0, r2.stderr)
    check("12 --no-blocks: sem blocks:", "blocks" not in load(d))
    check("12 --no-blocks: avisa que não dividiu",
          "sem blocos" in r2.stdout, r2.stdout)
    bf = blocks_file(d, [("A", cs(1, 12))])
    r3 = write(d, "--no-blocks", "--blocks", str(bf))
    check("--blocks e --no-blocks juntos: exit 2", r3.returncode == 2,
          r3.stdout)


def test_nine(base):
    d = git_repo(base, "nove")
    make_spec(d, 9)
    r = write(d)
    check("9 sem blocks: exit 0", r.returncode == 0, r.stderr)
    check("9 sem blocks: sem blocks:", "blocks" not in load(d))
    d2 = git_repo(base, "nove2")
    make_spec(d2, 9)
    bf = blocks_file(d2, [("A", cs(1, 4)), ("B", cs(5, 9))])
    r2 = write(d2, "--blocks", str(bf))
    check("9 com blocks: exit 2", r2.returncode == 2, r2.stdout)
    check("9 com blocks: mensagem diz 10 e 9",
          "blocos só a partir de 10 itens abertos; esta fila tem 9" in r2.stderr,
          r2.stderr)
    check("9 com blocks: nada gravado", not qpath(d2).exists())


def test_refusals(base):
    d = git_repo(base, "recusas")
    make_spec(d, 12)
    bf = blocks_file(d, [("A", cs(1, 5)), ("B", cs(6, 11))])
    r = write(d, "--blocks", str(bf))
    check("item fora dos blocos: exit 2", r.returncode == 2, r.stdout)
    check("item fora dos blocos: cita CS-12", "CS-12" in r.stderr, r.stderr)
    check("item fora dos blocos: nada gravado", not qpath(d).exists())

    bf = blocks_file(d, [("A", cs(1, 6) + ["CS-99"]), ("B", cs(7, 12))])
    r = write(d, "--blocks", str(bf))
    check("id desconhecido: exit 2", r.returncode == 2, r.stdout)
    check("id desconhecido: cita CS-99", "CS-99" in r.stderr, r.stderr)
    check("id desconhecido: nada gravado", not qpath(d).exists())

    bf = blocks_file(d, [("A", cs(1, 6)), ("B", cs(6, 12))])
    r = write(d, "--blocks", str(bf))
    check("item em dois blocos: exit 2", r.returncode == 2, r.stdout)
    check("item em dois blocos: cita CS-6", "CS-6" in r.stderr, r.stderr)
    check("item em dois blocos: nada gravado", not qpath(d).exists())

    bf = blocks_file(d, [("A", ["CS-1", "CS-2", "CS-3", "CS-7", "CS-8",
                                "CS-9"]),
                         ("B", cs(4, 6) + cs(10, 12))])
    r = write(d, "--blocks", str(bf))
    check("intercalado: exit 2", r.returncode == 2, r.stdout)
    check("intercalado: diz que o bloco é fatia contígua",
          "intercalado" in r.stderr, r.stderr)
    check("intercalado: nada gravado", not qpath(d).exists())


def test_rewrite(base):
    d = git_repo(base, "regrava")
    make_spec(d, 12)
    bf = blocks_file(d, [("A", cs(1, 6)), ("B", cs(7, 12))])
    r = write(d, "--blocks", str(bf))
    check("regrava: 1ª escrita exit 0", r.returncode == 0, r.stderr)
    r = write(d)
    check("regrava sem --blocks: exit 0", r.returncode == 0, r.stderr)
    plan = load(d)
    check("regrava sem --blocks: blocks: mantido",
          [b["id"] for b in plan.get("blocks", [])] == ["A", "B"],
          plan.get("blocks"))
    check("regrava sem --blocks: block: dos itens mantido",
          [it.get("block") for it in plan["items"]] == ["A"] * 6 + ["B"] * 6,
          [it.get("block") for it in plan["items"]])
    v = run(d, "validate", "fila", "--repo", ".")
    check("regrava sem --blocks: validate sai 0", v.returncode == 0, v.stderr)
    bf = blocks_file(d, [("X", cs(1, 3)), ("Y", cs(4, 12))], "b2.json")
    r = write(d, "--blocks", str(bf))
    check("regrava com --blocks: exit 0", r.returncode == 0, r.stderr)
    plan = load(d)
    check("regrava com --blocks: substitui",
          [b["id"] for b in plan["blocks"]] == ["X", "Y"]
          and [it["block"] for it in plan["items"]] == ["X"] * 3 + ["Y"] * 9,
          plan.get("blocks"))
    r = write(d, "--no-blocks")
    check("regrava --no-blocks sobre fila com blocos: exit 0", r.returncode == 0,
          r.stderr)
    check("regrava --no-blocks: blocks removido",
          "blocks" not in load(d)
          and not any("block" in it for it in load(d)["items"]))


def test_new_open_item_warns(base):
    d = git_repo(base, "aviso")
    items = [{"id": f"i{n}", "title": f"t{n}", "why": f"w{n}",
              "human_pending": None} for n in range(1, 13)]
    (d / "items.json").write_text(json.dumps(items), encoding="utf-8")
    bf = blocks_file(d, [("A", [f"i{n}" for n in range(1, 7)]),
                         ("B", [f"i{n}" for n in range(7, 13)])])
    r = run(d, "write", "fila", "--items", "items.json", "--blocks", str(bf),
            "--repo", ".")
    check("aviso: 1ª escrita exit 0", r.returncode == 0, r.stderr)
    items.append({"id": "i13", "title": "t13", "why": "w13",
                  "human_pending": None})
    (d / "items.json").write_text(json.dumps(items), encoding="utf-8")
    r = run(d, "write", "fila", "--items", "items.json", "--repo", ".")
    check("aviso: exit 0", r.returncode == 0, r.stderr)
    check("aviso: stderr nomeia i13 e como alocar",
          "aviso" in r.stderr and "i13" in r.stderr
          and "--blocks" in r.stderr and "--block <X>" in r.stderr, r.stderr)
    check("aviso: blocks mantidos", len(load(d).get("blocks", [])) == 2)


def items12(n=12, closed=()):
    return [{"id": f"i{k}", "title": f"t{k}", "why": f"w{k}",
             "human_pending": None} for k in range(1, n + 1)]


def put_items(d, items):
    (d / "items.json").write_text(json.dumps(items), encoding="utf-8")


def write_items(d, *extra):
    return run(d, "write", "fila", "--items", "items.json", "--repo", ".",
               *extra)


def seed(base, name, n=12, split=6):
    d = git_repo(base, name)
    put_items(d, items12(n))
    bf = blocks_file(d, [("A", [f"i{k}" for k in range(1, split + 1)]),
                         ("B", [f"i{k}" for k in range(split + 1, n + 1)])])
    r = write_items(d, "--blocks", str(bf))
    check(f"{name}: semente exit 0", r.returncode == 0, r.stderr)
    return d


def edit_disk(d, fn):
    plan = load(d)
    fn(plan)
    qpath(d).write_text(yaml.dump(plan, allow_unicode=True, sort_keys=False),
                        encoding="utf-8")


def test_disk_blocks_do_not_fit(base):
    d = seed(base, "naocabe")
    before = qpath(d).read_text(encoding="utf-8")
    items = items12()
    items[2], items[7] = items[7], items[2]  # i8 enters block A's slice
    put_items(d, items)
    r = write_items(d)
    check("blocos do disco não cabem: exit 2", r.returncode == 2, r.stdout)
    check("blocos do disco não cabem: mensagem",
          "os blocos do disco não combinam" in r.stderr, r.stderr)
    check("blocos do disco não cabem: arquivo intacto",
          qpath(d).read_text(encoding="utf-8") == before)


def test_warning_counts_only_open(base):
    d = seed(base, "soabertos")

    def close_first(plan):
        plan["items"][0]["status"] = "done"
        plan["items"][0].pop("block")
    edit_disk(d, close_first)
    put_items(d, items12(13))
    r = write_items(d)
    check("aviso só abertos: exit 0", r.returncode == 0, r.stderr)
    check("aviso só abertos: nomeia i13", "i13" in r.stderr, r.stderr)
    check("aviso só abertos: não nomeia o fechado i1",
          "i1," not in r.stderr and "i1." not in r.stderr
          and "i1 " not in r.stderr.replace("i13", ""), r.stderr)
    check("relatório: linha de itens abertos sem bloco",
          "1 item(ns) aberto(s) sem bloco: i13" in r.stdout, r.stdout)


def test_blocks_clears_stale_block(base):
    d = seed(base, "limpa", n=13, split=7)

    def close_first(plan):
        plan["items"][0]["status"] = "done"  # keeps block: A on disk
    edit_disk(d, close_first)
    put_items(d, items12(13))
    bf = blocks_file(d, [("A", [f"i{k}" for k in range(2, 8)]),
                         ("B", [f"i{k}" for k in range(8, 14)])], "b3.json")
    r = write_items(d, "--blocks", str(bf))
    check("block velho: exit 0", r.returncode == 0, r.stderr)
    check("block velho: item fora da divisão perde o block:",
          "block" not in load(d)["items"][0], load(d)["items"][0])


def test_empty_block_and_dict_form(base):
    d = git_repo(base, "vazio")
    make_spec(d, 12)
    bf = blocks_file(d, [("A", cs(1, 12)), ("B", [])])
    r = write(d, "--blocks", str(bf))
    check("bloco sem itens: exit 2", r.returncode == 2, r.stdout)
    check("bloco sem itens: mensagem", "não tem nenhum item" in r.stderr,
          r.stderr)
    check("bloco sem itens: nada gravado", not qpath(d).exists())
    p = d / "dict.json"
    p.write_text(json.dumps({"blocks": [
        {"id": "A", "name": "n", "objective": "o", "items": cs(1, 6)},
        {"id": "B", "name": "n2", "objective": "o2", "items": cs(7, 12)}]}),
        encoding="utf-8")
    r = write(d, "--blocks", str(p))
    check("forma {blocks: [...]}: exit 0", r.returncode == 0, r.stderr)
    check("forma {blocks: [...]}: gravou 2 blocos",
          len(load(d).get("blocks", [])) == 2)


def test_no_blocks_source(base):
    d = git_repo(base, "fonte")
    make_spec(d, 12)
    r = write(d, "--no-blocks")
    check("--no-blocks 12: exit 0", r.returncode == 0, r.stderr)
    check("--no-blocks 12: source registra a decisão",
          "; escrita sem blocos (--no-blocks) com 12 itens abertos"
          in load(d)["source"], load(d)["source"])
    r = write(d, "--no-blocks")
    check("--no-blocks regravado: frase não empilha",
          load(d)["source"].count("escrita sem blocos") == 1, load(d)["source"])
    d2 = git_repo(base, "fonte9")
    make_spec(d2, 9)
    r = write(d2, "--no-blocks")
    check("--no-blocks 9: exit 0", r.returncode == 0, r.stderr)
    check("--no-blocks 9: source sem a frase",
          "escrita sem blocos" not in load(d2)["source"], load(d2)["source"])


def test_prompt_contract(base):
    t = (REPO / "common" / "commands" / "queue.md").read_text(encoding="utf-8")
    low = " ".join(t.split()).lower()
    for frag in ("with 10 or more open items, propose a division into blocks",
                 "contiguous slice of the order",
                 "short id", "a name and an objective",
                 "--blocks <blocks.json>",
                 "pass `--no-blocks` only when the owner said not to divide",
                 "refuses",
                 "a · <name> · <objective>", "items: cs-1"):
        check(f"queue.md diz: {frag}", frag in low)


def test_no_blocks_note_edges(base):
    note = "escrita sem blocos (--no-blocks) com"
    d = git_repo(base, "borda10")
    make_spec(d, 10)
    r = write(d, "--no-blocks")
    check("nota: exatamente 10 abertos tem a nota (10)",
          r.returncode == 0 and f"{note} 10 itens abertos" in load(d)["source"],
          load(d).get("source"))

    d = seed(base, "semflag")
    r = write_items(d)
    check("nota: 12 abertos SEM --no-blocks (blocos do disco): exit 0",
          r.returncode == 0, r.stderr)
    check("nota: sem --no-blocks não há nota",
          "escrita sem blocos" not in load(d)["source"], load(d)["source"])

    d = git_repo(base, "duas")
    put_items(d, items12(12))
    check("nota: 1ª escrita --no-blocks",
          write_items(d, "--no-blocks").returncode == 0)
    put_items(d, items12(11))
    r = write_items(d, "--no-blocks", "--on-missing", "drop")
    src = load(d)["source"]
    check("nota: 2ª escrita exit 0", r.returncode == 0, r.stderr)
    check("nota: exatamente uma nota", src.count("escrita sem blocos") == 1, src)
    check("nota: com a contagem mais recente (11, não 12)",
          f"{note} 11 itens abertos" in src and "com 12 itens" not in src, src)

    d = git_repo(base, "fechados")
    put_items(d, items12(14))
    check("nota: 14 abertos --no-blocks",
          write_items(d, "--no-blocks").returncode == 0)

    def close_two(plan):
        plan["items"][0]["status"] = "done"
        plan["items"][1]["status"] = "dropped"
    edit_disk(d, close_two)
    r = write_items(d, "--no-blocks")
    src = load(d)["source"]
    check("nota: com fechados exit 0", r.returncode == 0, r.stderr)
    check("nota: conta só os abertos (12 de 14, com 1 done e 1 dropped)",
          f"{note} 12 itens abertos" in src and "com 14 itens" not in src
          and "com 13 itens" not in src, src)


def test_items_source(base):
    d = git_repo(base, "items")
    items = [{"id": f"i{n}", "title": f"t{n}", "why": f"w{n}", "human_pending": None}
             for n in range(1, 11)]
    (d / "items.json").write_text(json.dumps(items), encoding="utf-8")
    bf = blocks_file(d, [("A", [f"i{n}" for n in range(1, 6)]),
                         ("B", [f"i{n}" for n in range(6, 11)])])
    r = run(d, "write", "fila", "--items", "items.json", "--blocks", str(bf),
            "--repo", ".")
    check("--items com 10 + blocks: exit 0", r.returncode == 0, r.stderr)
    check("--items: blocks gravado", len(load(d).get("blocks", [])) == 2)
    r = run(d, "write", "fila2", "--items", "items.json", "--repo", ".",
            "--dry-run")
    check("--items 10 sem blocks (dry-run): exit 2", r.returncode == 2,
          r.stdout)


def main():
    with tempfile.TemporaryDirectory() as base:
        for t in (test_twelve_with_blocks, test_twelve_without_blocks,
                  test_nine, test_refusals, test_rewrite, test_new_open_item_warns, test_disk_blocks_do_not_fit,
                  test_warning_counts_only_open, test_blocks_clears_stale_block,
                  test_empty_block_and_dict_form, test_no_blocks_source,
                  test_prompt_contract, test_no_blocks_note_edges,
                  test_items_source):
            print(t.__name__)
            t(base)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntudo ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
