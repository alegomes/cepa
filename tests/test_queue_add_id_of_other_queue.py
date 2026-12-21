#!/usr/bin/env python3
"""`cepa-queue add` refuses an id that exists in ANOTHER queue of the repo.

Run with `tests/run-all.sh queue_add_id`. Surface: the CLI `common/bin/cepa-queue`
(and `cepa-feedback triage --queue`), called as a subprocess; `answer` in a PTY.

Origin (feedback fb-20261206-1): `C1-10-sim` entered a queue although another
queue already had it. docs/validation, docs/proof, docs/pair-review and
.claude/acceptance are named by id only, so one item's acceptance overwrote the
other's.

  - refused: the id is in another live queue (both layouts), or in an archived
    one (also when a live queue has the same name), exit 2, nothing written,
    an archived target queue stays archived;
  - accepted: a free id, an id only in a waves plan, and an add next to an
    unreadable queue (with a warning);
  - the same-queue duplicate keeps exit 4; `write` does not refuse;
  - ids the tool invents (`answer`: `<id>-sim`, `-nao`, `-antes`, and the
    printed `add` line) are free across queues.
"""

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import item, build_repo  # noqa: E402
from test_cepa_plan_answer_creates_item import (  # noqa: E402
    ENV, answer, ordered, routed)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"
CEPA_FEEDBACK = REPO / "common" / "bin" / "cepa-feedback"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args, binary=CEPA_QUEUE, env=None):
    e = dict(ENV, NO_COLOR="1", **(env or {}))
    e.pop("CEPA_COLOR", None)
    return subprocess.run([sys.executable, str(binary)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd), env=e)


def add(d, queue, ident, *extra):
    return run(d, "add", queue, ident, "--title", "t", "--no-commit",
               "--repo", ".", *extra)


def git_repo(base, name):
    d = Path(base) / name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "--allow-empty", "-m", "0"],
                   check=True)
    return d


def live(d, name):
    return d / ".claude" / "queues" / name / "queue.yaml"


def archived(d, name):
    return d / ".claude" / "queues" / "_archive" / name / "queue.yaml"


def legacy(d, name):
    return d / ".claude" / "programs" / name / "plan.yaml"


def put(path, ids, name="fila", mode="single-track"):
    body = {"schema_version": 2, "mode": mode, "queue": name,
            "source": "docs/spec/x.md",
            "items": [{"id": i, "title": f"titulo {i}", "why": "w",
                       "status": "pending", "blocked_by": [],
                       "human_pending": None} for i in ids]}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.dump(body, allow_unicode=True, sort_keys=False),
                    encoding="utf-8")
    return path


def ids_of(path):
    return [str(i["id"]) for i in yaml.safe_load(path.read_text())["items"]]


def refused(label, d, r, target, before, *words):
    check(f"{label}: exit 2", r.returncode == 2, (r.returncode, r.stdout, r.stderr))
    check(f"{label}: alvo byte a byte igual",
          target.read_text(encoding="utf-8") == before)
    last = (r.stderr.strip().splitlines() or [""])[-1]
    check(f"{label}: a última linha do stderr diz a causa",
          all(w in last for w in words) and last.endswith("nada foi gravado"),
          r.stderr)


def test_live_queue(base):
    d = git_repo(base, "viva")
    target = put(live(d, "fila"), ["a1"])
    put(live(d, "outra"), ["C1-10-sim"], "outra")
    before = target.read_text()
    r = add(d, "fila", "C1-10-sim")
    refused("outra fila viva", d, r, target, before, "C1-10-sim", "'outra'")
    check("outra fila viva: não diz arquivada", "arquivada" not in r.stderr, r.stderr)
    r = add(d, "fila", "livre")
    check("id livre: entra", r.returncode == 0 and ids_of(target) == ["a1", "livre"],
          r.stderr)
    check("id livre: sem aviso", r.stderr.strip() == "", r.stderr)
    r = add(d, "fila", "a1")
    check("duplicado na mesma fila: exit 4", r.returncode == 4, (r.returncode, r.stderr))


def test_archived_queue(base):
    d = git_repo(base, "arquivo")
    target = put(live(d, "fila"), ["a1"])
    put(archived(d, "velha"), ["z9"], "velha")
    before = target.read_text()
    refused("fila arquivada", d, add(d, "fila", "z9"), target, before,
            "z9", "'velha'", "arquivada")
    # an archived queue hidden by a live one of the same name still counts
    put(archived(d, "fila"), ["antigo"])
    refused("arquivada homônima do alvo", d, add(d, "fila", "antigo"), target,
            before, "antigo", "'fila'", "arquivada")
    put(live(d, "outra"), ["b1"], "outra")
    put(archived(d, "outra"), ["b0"], "outra")
    refused("arquivada homônima de outra viva", d, add(d, "fila", "b0"), target,
            before, "b0", "'outra'", "arquivada")


def test_archived_target_stays(base):
    d = git_repo(base, "alvo-arquivado")
    target = put(archived(d, "fila"), ["a1"])
    put(live(d, "outra"), ["b1"], "outra")
    subprocess.run(["git", "-C", str(d), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(d), "-c", "user.email=t@t", "-c",
                    "user.name=t", "commit", "-q", "-m", "filas"], check=True)
    before = target.read_text()
    refused("alvo arquivado", d, add(d, "fila", "b1"), target, before,
            "b1", "'outra'")
    check("alvo arquivado: não foi restaurado", not live(d, "fila").parent.exists())


def test_waves_and_legacy(base):
    d = git_repo(base, "layouts")
    target = put(live(d, "fila"), ["a1"])
    put(legacy(d, "ondas"), ["w1"], "ondas", mode="parallel-waves")
    r = add(d, "fila", "w1")
    check("id só num plano de ondas: aceito", r.returncode == 0, r.stderr)
    put(legacy(d, "antiga"), ["L1"], "antiga")
    before = target.read_text()
    refused("fila no layout antigo", d, add(d, "fila", "L1"), target, before,
            "L1", "'antiga'")


def test_unreadable(base):
    d = git_repo(base, "ilegivel")
    target = put(live(d, "fila"), ["a1"])
    bad = live(d, "quebrada")
    bad.parent.mkdir(parents=True)
    bad.write_text("items: [\n", encoding="utf-8")
    odd = put(live(d, "torta"), [], "torta")
    odd.write_text("mode: single-track\nitems: 3\n", encoding="utf-8")
    mixed = put(live(d, "mista"), [], "mista")
    mixed.write_text("mode: single-track\nitems:\n- solto\n- id: m1\n",
                     encoding="utf-8")
    r = add(d, "fila", "novo")
    check("fila ilegível: o add segue",
          r.returncode == 0 and ids_of(target) == ["a1", "novo"], r.stderr)
    check("fila ilegível: avisa nomeando o arquivo",
          "quebrada" in r.stderr and "torta" in r.stderr, r.stderr)
    before = target.read_text()
    refused("fila com item que não é mapa", d, add(d, "fila", "m1"), target,
            before, "m1", "'mista'")


def test_scan_goes_past_every_skip(base):
    """A skipped queue never ends the search: the id sits after all of them."""
    d = git_repo(base, "pula-e-segue")
    put(live(d, "aaa-ondas"), ["w1"], "aaa-ondas", mode="parallel-waves")
    bad = live(d, "aab-quebrada")
    bad.parent.mkdir(parents=True)
    bad.write_text("items: [\n", encoding="utf-8")
    put(live(d, "aac-sem"), ["s1"], "aac-sem")
    target = put(live(d, "fila"), ["a1"])
    put(live(d, "outra"), ["dois"], "outra")
    put(archived(d, "velha"), ["z9"], "velha")
    before = target.read_text()
    refused("viva depois de todos os pulos", d, add(d, "fila", "dois"), target,
            before, "dois", "'outra'")
    refused("arquivada depois de todos os pulos", d, add(d, "fila", "z9"),
            target, before, "z9", "'velha'", "arquivada")


def added(label, r, target):
    check(f"{label}: o add segue",
          r.returncode == 0 and "Traceback" not in r.stderr
          and ids_of(target) == ["a1", "novo"], (r.returncode, r.stderr))


def test_broken_neighbour(base):
    for label, name, text in (
            ("data impossível", "data",
             "mode: single-track\nwhen: 2026-02-30\nitems: []\n"),
            ("arquivo que é lista", "lista", "- solto\n")):
        d = git_repo(base, f"vizinha-{name}")
        target = put(live(d, "fila"), ["a1"])
        put(live(d, name), [], name).write_text(text, encoding="utf-8")
        r = add(d, "fila", "novo")
        added(label, r, target)
        check(f"{label}: avisa nomeando o arquivo",
              f"{name}/queue.yaml" in r.stderr, r.stderr)
    d = git_repo(base, "vizinha-vazia")
    target = put(live(d, "fila"), ["a1"])
    put(live(d, "vazia"), [], "vazia").write_text(
        "mode: single-track\nitems:\n", encoding="utf-8")
    r = add(d, "fila", "novo")
    added("items vazio", r, target)
    check("items vazio: sem aviso", r.stderr.strip() == "", r.stderr)


def test_precedence(base):
    d = git_repo(base, "precedencia")
    target = put(live(d, "fila"), ["a1"])
    put(live(d, "outra"), [7, "dois", "a1"], "outra")
    put(archived(d, "velha"), ["dois"], "velha")
    before = target.read_text()
    refused("id inteiro em outra fila", d, add(d, "fila", "7"), target, before,
            "'7'", "'outra'")
    r = add(d, "fila", "dois")
    refused("id numa viva e numa arquivada", d, r, target, before,
            "dois", "'outra'")
    check("id numa viva e numa arquivada: não diz arquivada",
          "arquivada" not in r.stderr, r.stderr)
    r = add(d, "fila", "a1")
    check("duplicado aqui e em outra fila: exit 4", r.returncode == 4,
          (r.returncode, r.stderr))
    check("duplicado aqui e em outra fila: alvo intacto",
          target.read_text() == before)


def test_write_does_not_refuse(base):
    d = git_repo(base, "write")
    put(live(d, "outra"), ["CS-1"], "outra")
    items = d / "items.json"
    items.write_text(json.dumps([{"id": "CS-1", "title": "t", "why": "w",
                                  "human_pending": None}]))
    r = run(d, "write", "fila", "--items", str(items), "--source",
            "docs/spec/x.md", "--repo", ".")
    check("write com CS-1 em duas filas: grava",
          r.returncode == 0 and ids_of(live(d, "fila")) == ["CS-1"],
          r.stdout + r.stderr)


def flat(text):
    return " ".join(re.sub(r"\x1b\[[0-9;]*m", "", text).split())


def answer_repo(tmp, items, taken):
    root = build_repo(tmp, items)
    put(live(root, "outra"), taken, "outra")
    return root


def ids(root):
    return [str(i["id"]) for i in ordered(root)]


DECL = {"titulo": "calibrar X", "precisa_do_dono": False}


def test_answer_invents_free_ids():
    for text, kind, route in (
            ("sim: pode", "sim", routed("a1", yes_item=DECL)),
            ("não: deixa", "nao", routed("a1", no_item=DECL))):
        with tempfile.TemporaryDirectory() as tmp:
            root = answer_repo(tmp, [route], [f"a1-{kind}"])
            rc, out = answer(root, "a1", text)
            check(f"answer pula a1-{kind} de outra fila",
                  rc == 0 and ids(root) == ["a1", f"a1-{kind}-2"], (ids(root), out))


def test_no_work_command_uses_free_id():
    with tempfile.TemporaryDirectory() as tmp:
        root = answer_repo(tmp, [routed("a1")], ["a1-sim"])
        rc, out = answer(root, "a1", "sim: pode")
        line = next((l for l in out.splitlines() if "cepa-queue add " in l), "")
        check("sem trabalho: a linha impressa usa id livre",
              rc == 0 and " fila a1-sim-2 " in flat(line), out)
        argv = shlex.split(flat(line))[1:] if line else ["add"]
        r = run(root, *argv, "--repo", str(root), "--no-commit")
        check("sem trabalho: a linha impressa é aceita", r.returncode == 0, r.stderr)


def test_wait_for_auto_id():
    with tempfile.TemporaryDirectory() as tmp:
        root = answer_repo(tmp, [routed("a1", status="blocked")], ["a1-antes"])
        rc, out = answer(root, "a1", "ainda não", "--wait-for-title", "preparar Y")
        check("--wait-for-title sem id pula a1-antes de outra fila",
              rc == 0 and ids(root) == ["a1-antes-2", "a1"], (ids(root), out))


def test_suffix_keeps_counting():
    """`<id>-antes` / `<id>-sim` taken, in other queues or in this one."""
    wait = ("ainda não", "--wait-for-title", "preparar Y")
    for kind, route, args in (
            ("antes", routed("a1", status="blocked"), wait),
            ("sim", routed("a1", yes_item=DECL), ("sim: pode",))):
        first = f"a1-{kind}"
        for where, here, taken, want in (
                ("em outra fila", [route], [first, f"{first}-2"], f"{first}-3"),
                ("nesta fila", [route, item(first)], ["z"], f"{first}-2")):
            with tempfile.TemporaryDirectory() as tmp:
                root = answer_repo(tmp, here, taken)
                rc, out = answer(root, "a1", *args)
                got = ids(root)
                check(f"-{kind} ocupado {where}: cria {want}",
                      rc == 0 and want in got and len(got) == len(set(got)),
                      (got, out))


def test_other_queues_read_only_to_create():
    for label, args, want in (
            ("--keep não lê as outras filas", ("--keep",), 0),
            ("item criado: avisa uma vez só",
             ("--wait-for-title", "preparar Y"), 1)):
        with tempfile.TemporaryDirectory() as tmp:
            root = answer_repo(tmp, [routed("a1", status="blocked")], ["a1-antes"])
            bad = live(root, "quebrada")
            bad.parent.mkdir(parents=True)
            bad.write_text("items: [\n", encoding="utf-8")
            rc, out = answer(root, "a1", "ainda não", *args)
            n = flat(out).count("não consegui conferir os ids")
            check(label, rc == 0 and n == want, (rc, n, out))


def test_wait_for_explicit_id_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = answer_repo(tmp, [routed("a1", status="blocked")], ["y1"])
        plan = legacy(root, "fila")
        before = plan.read_text()
        rc, out = answer(root, "a1", "ainda não", "--wait-for", "y1",
                         "--wait-for-title", "preparar Y")
        check("--wait-for com id de outra fila: recusa nomeando a fila",
              rc == 2 and "'outra'" in flat(out) and "nada foi gravado" in flat(out),
              (rc, out))
        check("--wait-for com id de outra fila: fila intacta",
              plan.read_text() == before)


def test_feedback_triage(base):
    d = git_repo(base, "feedback")
    target = put(live(d, "fila"), ["a1"])
    put(live(d, "outra"), ["dup"], "outra")
    before = target.read_text()
    env = {"CEPA_FEEDBACK_DIR": str(Path(base) / "ledger")}
    r = run(d, "add", "o gate barrou um commit legítimo", "--repo", ".",
            binary=CEPA_FEEDBACK, env=env)
    found = re.search(r"fb-\d{8}-\d+", r.stdout)
    check("feedback registrado", r.returncode == 0 and found, r.stdout + r.stderr)
    if not found:
        return
    r = run(d, "triage", found.group(0), "--destination", "item novo",
            "--queue", "fila", "--id", "dup", "--repo", ".",
            binary=CEPA_FEEDBACK, env=env)
    check("triage com id de outra fila: linha de aviso nomeia a fila",
          any(l.startswith("⚠") and "'outra'" in l for l in r.stderr.splitlines()),
          r.stdout + r.stderr)
    check("triage com id de outra fila: nada na fila", target.read_text() == before)


def main():
    with tempfile.TemporaryDirectory() as base:
        test_live_queue(base)
        test_archived_queue(base)
        test_archived_target_stays(base)
        test_waves_and_legacy(base)
        test_unreadable(base)
        test_scan_goes_past_every_skip(base)
        test_broken_neighbour(base)
        test_precedence(base)
        test_write_does_not_refuse(base)
        test_feedback_triage(base)
    test_answer_invents_free_ids()
    test_no_work_command_uses_free_id()
    test_wait_for_auto_id()
    test_wait_for_explicit_id_refused()
    test_suffix_keeps_counting()
    test_other_queues_read_only_to_create()
    if FAILURES:
        print(f"\n✗ {len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\n✓ tudo verde")


if __name__ == "__main__":
    main()
