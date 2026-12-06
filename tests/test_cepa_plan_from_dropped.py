#!/usr/bin/env python3
"""CS-9 of proximo-passo-sem-fila: a queue born from a menu option says where it came from.

Run with `python3 tests/test_cepa_plan_from_dropped.py`. Surface: the CLI
`common/bin/cepa-queue`, called as a subprocess. The command under test is what
the "dropped items" option runs: `write <fila>-retomada --from-dropped <fila>`.

What these tests charge:

  - `show <new-queue> <id>` of EVERY carried item prints the reason
    "proposta do agente, aceita pelo dono em <data>", and the original `why`
    and the drop provenance stay visible;
  - only the `dropped` items come over, in the old order, as `pending`; a
    `blocked_by` to a carried item stays, one to an item left behind goes;
  - without --when the date is today's;
  - the old queue.yaml is byte-for-byte the same;
  - refusals (exit 2, nothing written): missing old queue, no dropped item,
    target equal to the source queue; --dry-run writes nothing.
"""

import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_QUEUE = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []

OLD = """schema_version: 2
mode: single-track
queue: kairos
source: ditada à mão
when: 2026-11-01
items:
- id: K-1
  title: Primeira peça
  why: base de tudo
  status: done
  blocked_by: []
  human_pending: null
  evidence: entregue e testado
- id: K-2
  title: Peça descartada com dependência
  why: o leitor precisa disso
  status: dropped
  blocked_by: [K-1]
  human_pending: null
  evidence: o dono disse que não vale o custo
- id: K-3
  title: Peça aberta
  why: ainda por fazer
  status: pending
  blocked_by: []
  human_pending: null
- id: K-4
  title: Peça descartada que dependia de outra descartada e de uma aberta
  why: fecha o ciclo
  status: dropped
  blocked_by: [K-2, K-3]
  human_pending: falta o acesso ao servidor
"""

REASON = "proposta do agente, aceita pelo dono em"
# A date that can never be today, so ignoring --when cannot pass by luck.
WHEN = "2031-01-17"


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(cwd, *args):
    return subprocess.run([sys.executable, str(CEPA_QUEUE)] + list(args),
                          capture_output=True, text=True, cwd=str(cwd),
                          stdin=subprocess.DEVNULL)


def repo_with_queue(base, given_name, name="kairos", text=OLD):
    d = Path(base) / given_name
    d.mkdir(parents=True)
    subprocess.run(["git", "-C", str(d), "init", "-q"], check=True)
    if text is not None:
        p = qfile(d, name)
        p.parent.mkdir(parents=True)
        p.write_text(text, encoding="utf-8")
    return d


def qfile(d, name):
    return d / ".claude" / "queues" / name / "queue.yaml"


def why_bullets(text):
    """The bullets of "por que nesta posição:" in `show <queue> <id>`."""
    block = text.split("por que nesta posição:", 1)[-1].split("\n\n", 1)[0]
    return [l.strip()[2:] for l in block.splitlines() if l.strip().startswith("- ")]


def test_writes_new_queue(base):
    d = repo_with_queue(base, "w")
    before = qfile(d, "kairos").read_bytes()
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos",
            "--when", WHEN, "--source", "outra origem", "--repo", ".")
    check("write --from-dropped sai 0", r.returncode == 0, r.stderr)
    new = qfile(d, "kairos-retomada")
    check("a fila nova foi gravada", new.is_file(), r.stdout + r.stderr)
    if r.returncode != 0 or not new.is_file():
        return
    items = (yaml.safe_load(new.read_text(encoding="utf-8")) or {}).get("items") or []
    check("só os descartados vieram, na ordem da fila velha",
          [i["id"] for i in items] == ["K-2", "K-4"], repr(items))
    check("todos entram como pending, com o mesmo título",
          all(i["status"] == "pending" for i in items)
          and [i["title"] for i in items] == [
              "Peça descartada com dependência",
              "Peça descartada que dependia de outra descartada e de uma aberta"],
          repr(items))
    check("blocked_by para item que veio fica; para item que ficou, sai",
          [i["blocked_by"] for i in items] == [[], ["K-2"]], repr(items))
    check("cada why gravado COMEÇA pela proposta do agente com a data de --when",
          all(str(i["why"]).startswith(f"{REASON} {WHEN} · descartado na fila kairos")
              for i in items), repr([i["why"] for i in items]))
    check("human_pending da fila velha não viaja (K-4 tinha uma rota aberta)",
          all(i.get("human_pending") is None for i in items), repr(items))
    check("evidência da fila velha não é carregada como evidência",
          all("evidence" not in i for i in items), repr(items))
    for i in items:
        s = run(d, "show", "kairos-retomada", i["id"], "--repo", ".")
        check(f"{i['id']}: show diz \"{REASON} {WHEN}\" (com --source diferente)",
              s.returncode == 0 and f"{REASON} {WHEN}" in s.stdout
              and why_bullets(s.stdout)[:1] == [f"{REASON} {WHEN}"],
              s.stdout + s.stderr)
        check(f"{i['id']}: show mostra que foi descartado na fila kairos",
              "descartado na fila kairos" in s.stdout, s.stdout)
    s2 = run(d, "show", "kairos-retomada", "K-2", "--repo", ".")
    check("K-2: o why original continua visível",
          "o leitor precisa disso" in s2.stdout, s2.stdout)
    check("K-2: o motivo do descarte gravado continua visível",
          "o dono disse que não vale o custo" in s2.stdout, s2.stdout)
    s3 = run(d, "show", "kairos-retomada", "--repo", ".")
    check("--source dado pelo dono vence o texto padrão",
          "outra origem" in s3.stdout, s3.stdout)
    check("a fila velha ficou byte a byte igual",
          qfile(d, "kairos").read_bytes() == before)
    check("os itens da fila velha seguem dropped",
          "dropped" in qfile(d, "kairos").read_text(encoding="utf-8"))


def test_default_date_is_today(base):
    d = repo_with_queue(base, "t")
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("sem --when também sai 0", r.returncode == 0, r.stderr)
    s = run(d, "show", "kairos-retomada", "K-2", "--repo", ".")
    check("sem --when a data é a de hoje",
          f"{REASON} {date.today().isoformat()}" in s.stdout, s.stdout)
    s3 = run(d, "show", "kairos-retomada", "--repo", ".")
    check("show da fila diz de onde ela veio",
          "itens descartados da fila kairos" in s3.stdout
          and "2 itens" in s3.stdout
          and f"{REASON} {date.today().isoformat()}" in s3.stdout, s3.stdout)


def test_dry_run(base):
    d = repo_with_queue(base, "dry")
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos",
            "--when", WHEN, "--dry-run", "--repo", ".")
    check("--dry-run sai 0 e imprime a fila", r.returncode == 0
          and f"{REASON} {WHEN}" in r.stdout, r.stdout + r.stderr)
    check("--dry-run não grava nada", not qfile(d, "kairos-retomada").exists())


def test_refusals(base):
    d = repo_with_queue(base, "r1")
    r = run(d, "write", "kairos", "--from-dropped", "kairos", "--repo", ".")
    check("destino igual à fila de origem: recusa, sai 2",
          r.returncode == 2 and "própria fila" in r.stderr,
          f"{r.returncode} {r.stderr}")
    check("a recusa não tocou a fila de origem",
          qfile(d, "kairos").read_text(encoding="utf-8") == OLD)

    d = repo_with_queue(base, "r2", text=None)
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("fila de origem inexistente: recusa, sai 2, nada gravado",
          r.returncode == 2 and "não existe" in r.stderr and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")

    d = repo_with_queue(base, "r3", text="queue: kairos\nitems: [ unclosed\n")
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("fila de origem ilegível: recusa, sai 2, nada gravado",
          r.returncode == 2 and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")
    check("fila de origem ilegível: o erro diz que está ilegível, nomeia o "
          "arquivo e diz que nada foi gravado",
          "está ilegível" in r.stderr
          and str(Path(".claude") / "queues" / "kairos" / "queue.yaml") in r.stderr
          and "nada foi gravado" in r.stderr, r.stderr)

    d = repo_with_queue(base, "r3b", text=None)
    qfile(d, "kairos").parent.mkdir(parents=True)
    qfile(d, "kairos").write_bytes(b"queue: kairos\nmode: single-track\n"
                                   b"items:\n- id: K-1\n  title: \xff\xfe\n")
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("fila de origem com bytes fora do UTF-8: recusa limpa (sai 2, sem "
          "traceback, diz ilegível), nada gravado",
          r.returncode == 2 and "Traceback" not in r.stderr
          and "está ilegível" in r.stderr
          and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")

    badblk = ("schema_version: 2\nmode: single-track\nqueue: kairos\n"
              "source: manual\nitems:\n- id: K-2\n  title: t\n  why: w\n"
              "  status: dropped\n  blocked_by: 5\n")
    d = repo_with_queue(base, "r3c", text=badblk)
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("descartado com blocked_by que não é lista: recusa limpa (sai 2, sem "
          "traceback, nomeia o item), nada gravado",
          r.returncode == 2 and "Traceback" not in r.stderr
          and "K-2" in r.stderr and "blocked_by" in r.stderr
          and "nada foi gravado" in r.stderr
          and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")

    long_reason = "x" * 159 + "Y" + "Z" * 400
    longev = ("schema_version: 2\nmode: single-track\nqueue: kairos\n"
              "source: manual\nitems:\n- id: K-2\n  title: t\n  why: w\n"
              f"  status: dropped\n  evidence: {long_reason}\n")
    d = repo_with_queue(base, "r3d", text=longev)
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos",
            "--when", WHEN, "--repo", ".")
    why = ""
    if r.returncode == 0:
        why = str(((yaml.safe_load(qfile(d, "kairos-retomada").read_text(
            encoding="utf-8")) or {}).get("items") or [{}])[0].get("why"))
    check("motivo do descarte longo: o porquê leva só os 160 primeiros "
          "caracteres, seguidos de …",
          ("x" * 159 + "Y…)") in why and "Z" not in why, why or r.stderr)

    nodrop = OLD.replace("status: dropped", "status: pending")
    d = repo_with_queue(base, "r4", text=nodrop)
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("fila sem item descartado: recusa, sai 2, nada gravado",
          r.returncode == 2 and "nenhum item descartado" in r.stderr and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")

    waves = ("schema_version: 1\nmode: parallel-waves\nprogram: kairos\n"
             "source: ondas\nitems:\n- id: K-2\n  title: t\n  why: w\n"
             "  status: dropped\n")
    d = repo_with_queue(base, "r5", text=waves)
    r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos", "--repo", ".")
    check("origem que não é fila (plano de ondas): recusa, sai 2, nada gravado",
          r.returncode == 2 and "não é uma fila" in r.stderr
          and not qfile(d, "kairos-retomada").exists(),
          f"{r.returncode} {r.stderr}")

    r = run(d, "write", "x", "--repo", ".")
    check("write sem fonte de itens lista --from-dropped na mensagem de uso",
          r.returncode == 2 and "--from-dropped" in r.stderr, r.stderr)


def test_review_fixes(base):
    # 1. the same queue under another case (APFS is case-insensitive)
    d = repo_with_queue(base, "c1")
    before = qfile(d, "kairos").read_bytes()
    r = run(d, "write", "KAIROS", "--from-dropped", "kairos", "--repo", ".")
    check("destino que só difere em maiúsculas da origem: recusa, sai 2",
          r.returncode == 2 and "própria fila" in r.stderr,
          f"{r.returncode} {r.stdout} {r.stderr}")
    check("a fila de origem ficou byte a byte igual (caixa diferente)",
          qfile(d, "kairos").read_bytes() == before)

    # 1b. a symlink to the source queue directory
    d = repo_with_queue(base, "c2")
    before = qfile(d, "kairos").read_bytes()
    (d / ".claude" / "queues" / "apelido").symlink_to(
        d / ".claude" / "queues" / "kairos")
    r = run(d, "write", "apelido", "--from-dropped", "kairos", "--repo", ".")
    check("destino que é link para a fila de origem: recusa, sai 2",
          r.returncode == 2 and "própria fila" in r.stderr,
          f"{r.returncode} {r.stdout} {r.stderr}")
    check("a fila de origem ficou byte a byte igual (link)",
          qfile(d, "kairos").read_bytes() == before)

    # 2. another item source together with --from-dropped
    d = repo_with_queue(base, "m")
    other = d / "items.json"
    other.write_text("[]", encoding="utf-8")
    for flag, val in (("--items", str(other)), ("--from-spec", str(other)),
                      ("--from-triage", str(other)), ("--from-epic", str(other))):
        extra = [flag, val] + (["--cycle", "1"] if flag == "--from-epic" else [])
        r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos",
                *extra, "--repo", ".")
        check(f"--from-dropped junto com {flag}: recusa, sai 2, nada gravado",
              r.returncode == 2 and "--from-dropped" in r.stderr
              and not qfile(d, "kairos-retomada").exists(),
              f"{r.returncode} {r.stderr}")

    # 3. --when must be a real date
    d = repo_with_queue(base, "wh")
    for bad in ("ontem", "2026-13-40", "04/12/2026"):
        r = run(d, "write", "kairos-retomada", "--from-dropped", "kairos",
                "--when", bad, "--repo", ".")
        check(f"--when {bad!r} com --from-dropped: recusa, sai 2, nada gravado",
              r.returncode == 2 and "YYYY-MM-DD" in r.stderr
              and not qfile(d, "kairos-retomada").exists(),
              f"{r.returncode} {r.stderr}")


def main():
    with tempfile.TemporaryDirectory() as base:
        test_writes_new_queue(base)
        test_default_date_is_today(base)
        test_dry_run(base)
        test_refusals(base)
        test_review_fixes(base)
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        return 1
    print("\ntudo ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
