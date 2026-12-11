#!/usr/bin/env python3
"""CS-9 of docs/spec/blocos-de-fila.md: `cepa queue add` on a queue with blocks.

Run with `python3 tests/test_queue_add_blocks_hint.py`.

  - add without --block on a queue with `blocks:` exits 0, puts the item at the
    end with no `block:`, and prints each block (id, name, objective) plus the
    two ways to allocate (`--block` on the add, `cepa queue move ... --block`);
  - a queue without blocks, or add WITH --block, prints none of it;
  - `cepa feedback triage --block` reaches the item's `block:`, and without it
    the blocks hint is relayed to the owner;
  - the prose that tells agents to allocate carries the rule.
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
CEPA_FEEDBACK = REPO / "common" / "bin" / "cepa-feedback"

FAILURES = []

BLOCKS = [{"id": "B", "name": "segundo", "objective": "fazer o B acontecer"},
          {"id": "C", "name": "terceiro", "objective": "fazer o C funcionar"}]


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def env():
    e = {k: v for k, v in os.environ.items() if k not in ("NO_COLOR", "CEPA_COLOR")}
    e["NO_COLOR"] = "1"
    return e


def run(cwd, *args):
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd), env=env())


def git_repo(base, name):
    d = Path(base) / name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def qpath(d):
    return d / ".claude" / "queues" / "fila" / "queue.yaml"


def write_queue(d, blocks=BLOCKS):
    items = [{"id": "b1", "title": "t b1", "why": "porque", "status": "pending",
              "blocked_by": [], "human_pending": None}]
    if blocks:
        items[0]["block"] = "B"
    body = {"schema_version": 2, "mode": "single-track", "queue": "fila",
            "source": "docs/spec/x.md"}
    if blocks:
        body["blocks"] = blocks
    body["items"] = items
    p = qpath(d)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False), encoding="utf-8")


def item(d, ident):
    data = yaml.safe_load(qpath(d).read_text(encoding="utf-8"))
    return next((i for i in data["items"] if str(i["id"]) == ident), None)


def test_hint_with_blocks(base):
    d = git_repo(base, "com")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--no-commit", "--repo", ".")
    check("sem --block, fila com blocos: exit 0", r.returncode == 0, r.stderr)
    for b in BLOCKS:
        check(f"lista o bloco {b['id']} com id, nome e objetivo",
              b["id"] in r.stdout and b["name"] in r.stdout
              and b["objective"] in r.stdout, r.stdout)
    for b in BLOCKS:
        line = f"  {b['id']} · {b['name']} · {b['objective']}"
        check(f"linha exata do bloco {b['id']}: id · nome · objetivo",
              line in r.stdout.splitlines(), r.stdout)
    check("dica cita --block <id> no próprio add",
          "`--block <id>` no próprio add" in r.stdout, r.stdout)
    check("dica cita cepa queue move <fila> <id> --block",
          "cepa queue move fila novo --block" in r.stdout, r.stdout)
    it = item(d, "novo") or {}
    check("item entra sem block:", it and "block" not in it, it)


def test_no_hint_without_blocks(base):
    d = git_repo(base, "sem")
    write_queue(d, blocks=None)
    r = run(d, "add", "fila", "novo", "--title", "t", "--no-commit", "--repo", ".")
    check("fila sem blocos: exit 0", r.returncode == 0, r.stderr)
    check("fila sem blocos: nenhuma dica",
          "--block" not in r.stdout and "bloco" not in r.stdout.lower(), r.stdout)


def test_no_hint_with_block(base):
    d = git_repo(base, "flag")
    write_queue(d)
    r = run(d, "add", "fila", "novo", "--title", "t", "--block", "C",
            "--no-commit", "--repo", ".")
    check("com --block: exit 0", r.returncode == 0, r.stderr)
    check("com --block: nenhuma dica",
          "--block" not in r.stdout and "objetivo" not in r.stdout
          and "fazer o C funcionar" not in r.stdout, r.stdout)


def feedback(base, d, *args):
    e = env()
    e["CEPA_FEEDBACK_DIR"] = str(Path(base) / "ledger")
    e["CEPA_TELEMETRY_DIR"] = str(Path(base) / "tel")
    return subprocess.run([sys.executable, str(CEPA_FEEDBACK), *args],
                          capture_output=True, text=True, cwd=str(d), env=e)


def test_feedback_triage_block(base):
    for label, block in (("com --block", "C"), ("sem --block", None)):
        d = git_repo(base, "fb-" + ("c" if block else "n"))
        write_queue(d)
        txt = "o relatório final do drain não nomeia o card que travou, custou 20min"
        r0 = feedback(base, d, "add", txt)
        fid = next((w for w in r0.stdout.split() if w.startswith("fb-")), None)
        args = ["triage", str(fid), "--destination", "fila", "--queue", "fila",
                "--id", "novo", "--title", "t", "--why", "w", "--repo", "."]
        if block:
            args += ["--block", block]
        p = feedback(base, d, *args)
        check(f"triage {label}: exit 0", p.returncode == 0, p.stdout + p.stderr)
        it = item(d, "novo") or {}
        if block:
            check("triage --block: item com block: C", it.get("block") == "C", it)
            check("triage --block: sem dica de blocos",
                  "fazer o C funcionar" not in p.stdout, p.stdout)
        else:
            check("triage sem --block: item sem block:", it and "block" not in it, it)
            check("triage sem --block: retransmite a lista de blocos",
                  "fazer o B acontecer" in p.stdout and "fazer o C funcionar" in p.stdout
                  and "cepa queue move fila novo --block" in p.stdout, p.stdout)


def test_prose():
    for rel in ("board-flow/commands/capture.md", "common/commands/feedback.md",
                "common/skills/off-mode-capture/SKILL.md"):
        t = (REPO / rel).read_text(encoding="utf-8")
        check(f"{rel}: regra de bloco (--block, pus, no bloco)",
              "--block" in t and "pus " in t and "no bloco" in t
              if "off-mode" not in rel else "pus " in t and "no bloco" in t, rel)
    cap = (REPO / "board-flow/commands/capture.md").read_text(encoding="utf-8")
    check("capture.md: cita move e alocado no bloco",
          "cepa-queue\" move" in cap and "alocado no bloco" in cap)
    check("capture.md: modelo do relatório tem a linha Block: pus <KEY> no bloco <X>",
          "Block: <pus <KEY> no bloco <X>" in cap)
    check("capture.md: nenhum bloco casa, deixa sem bloco e diz",
          "No block matches: leave the card without a block\n  and say so in the report" in cap)
    check("capture.md: não pergunta ao dono, ele veta com move",
          "Don't ask the owner; they veto later with `move`" in cap)
    fb = (REPO / "common/commands/feedback.md").read_text(encoding="utf-8")
    check("feedback.md: passa --block <id> ao triage",
          "pass `--block <id>` to `triage`" in fb)
    check("feedback.md: nenhum bloco casa, sem bloco; não pergunta",
          "No block matches: leave the item without a\n     block and say so in the report. Do not ask" in fb)
    check("feedback.md: triage --block e alocado no bloco",
          "triage" in fb and "alocado no bloco" in fb)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_hint_with_blocks(base)
        test_no_hint_without_blocks(base)
        test_no_hint_with_block(base)
        test_feedback_triage_block(base)
    test_prose()
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
