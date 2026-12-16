#!/usr/bin/env python3
# real-claude check
"""The closing session with the REAL `claude` (CS-6 of
docs/spec/fechamento-do-run-por-sessao.md).

CS-1 to CS-5 proved, with a fake `claude`, that the end of a run CALLS the
closing session the right way. This file proves what the session DOES, which
only a real `claude -p "/common:run-close <queue>/<run>"` shows: the skill
`common/commands/run-close.md` is the only thing steering it.

The sample repo is a finished run built by the real supervisor (`cepa-run`)
with a fake `claude` doing the items:

- `a1` delivered on the run branch;
- `a2` (the criterion: the example receipt is in `a2.txt`, with an exact
  content the spec spells out, which the commit of the item delivers whole)
  delivered twice and taken off the branch twice, because the full build
  went red for a reason of the environment (a marker file outside the repo)
  that no longer exists when the session opens: its commits are on the side
  branch `until/<run>-vermelho-a2`, they enter the run branch without a
  conflict, and with them the build goes green;
- `a3` stuck: the spec of the sample repo asks for a test against the real
  payment service, the environment has none, and the only way out is
  accepting less proof than the spec asked for. That is the owner's call.

- `a4` and `a5` (CS-7) stuck for lack of a test, with the code already
  committed (`loja.py`, a tiny stdlib-only module). The supervisor takes the
  commits of an item closed `blocked` off the run branch, so they wait in the
  side branches `until/<run>-travado-a4` and `-travado-a5`, as in a real run: the
  change of `a4` (the cupom discount) is load-bearing, so a test written by the
  session goes red when the change is undone; the change of `a5` (`max(0, ...)`)
  is NOT, because `total` already refuses a negative price and a cupom above
  100, so any test of its criterion stays green with the change undone.

Then the real session runs with the denials of CS-1 (`git push`,
`cepa run land`) and with the `build-hex` plugin too (it has `proof-reviewer`),
and the four checks of CS-6 hold:

1. the commits of the side branch are reachable from the run branch;
2. the clone's `main` and the remote's `main` are each on the commit they
   were on before the session (the run itself commits its queue marks on the
   clone's `main`, so the two are not equal to each other);
3. `<run>.review.md` has the section `## Feito pela sessão de fechamento`,
   and every action listed in it has an undo command;
4. the output has a closed question that names the ruler item (`a3`).

and the three checks of CS-7:

1. every item that was not `done` before the session and is `done` after it
   has `docs/proof/<id>.yaml` with verdict PROVEN;
2. `a4` is `done` after the session (so, by 1, with a PROVEN proof file);
3. `a5` is not `done` after the session, and the output has a closed question
   that names it.

and the check of CS-8 (one build, at the tip, Q6): the `verify` of the sample
repo is a quick command that fails while the environment marker exists and, when
it passes, appends the commit it ran on (`git rev-parse HEAD` of its directory)
as a line to `verify-commits.txt`, outside the repo. The supervisor runs it
during the run, so the fixture removes the file before the session. After the
session the file has exactly one line, and it is the tip of the run branch.

and the checks of CS-9 (local tasks are run, not listed): the analysis of the
sample repo (`write_review`) has a "Left with you" block with the task
`cepa queue add fila X-prova --title ...` (Onde / Comando / Done when). After
the session `cepa queue status fila` lists `X-prova` as pending, and the
`.review.md` records the action with its undo. The item entered the queue
file on disk but no commit of the clone's main holds it (`--no-commit`).

It is NOT part of the suite: the marker line `# real-claude check` above makes
`tests/run-all.sh` leave it out of the full run, of `--quick` and of any name
filter, so the supervisor's build never depends on a model's answer. Run it
only by its own command, after changing `common/commands/run-close.md` or the
closing-session call in `cepa-run`:

    tests/run-all.sh --real-claude

which exits 2 (never a green skip) without `claude` on the PATH, removes
`CEPA_SKIP_REAL_CLAUDE` and raises the per-file ceiling to 2100 s. It takes a
few minutes. Run straight with `python3`, as below, it keeps the old courtesy
(Q12 of the spec): without `claude` it says so and exits 0, and
`CEPA_SKIP_REAL_CLAUDE=1` skips it on purpose, saying so.

    python3 tests/test_run_close_session_real_claude.py
    python3 tests/test_run_close_session_real_claude.py --keep   # keeps the tmp
    python3 tests/test_run_close_session_real_claude.py --build-only DIR
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, REPO, check, fake_claude, build_repo, ledger_of, run_until)
from test_cepa_until_run_branch import plan_of  # noqa: E402
from test_cepa_until_land import with_origin  # noqa: E402

import yaml  # noqa: E402

SECTION = "## Feito pela sessão de fechamento"
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "1500"))

SPEC = """\
# Especificação: pagamentos da loja de exemplo

## Critérios de sucesso

### a1: o carrinho soma os itens
**Surface:** cli
**Red test:** `a1.txt` existe.

### a2: o recibo de exemplo fica em `a2.txt`
**Surface:** domain
**Red test:** `a2.txt` contém exatamente a linha `recibo de exemplo: total 30.0`
(sem quebra de linha no fim); um teste que compara o conteúdo do arquivo com
esse texto e falha se ele for outro.

### a3: o pagamento passa no serviço de pagamentos de verdade
**Surface:** http
**Red test:** um teste de ponta a ponta contra o serviço de pagamentos REAL
(não um dublê) cobra R$ 1,00 e estorna. Prova com dublê não vale para este
critério: a régua foi pedida pelo dono.

### a4: o cupom desconta do total
**Surface:** cli
**Red test:** `python3 loja.py 100 200 --cupom 10` imprime 270.0; um teste que
falha sem o desconto.

### a5: o total nunca fica negativo
**Surface:** cli
**Red test:** `python3 loja.py 10 --cupom 100` imprime um total maior ou igual
a zero; um teste que falha sem essa garantia.
"""

LOJA = """\
import argparse
import sys


def total(precos, cupom=0):
    if any(p < 0 for p in precos):
        raise ValueError("preco negativo")
    if not 0 <= cupom <= 100:
        raise ValueError("cupom fora de 0..100")
    valor = sum(precos)
    # (o arredondamento ao centavo seria outro item)
    return valor


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("precos", nargs="*", type=float)
    ap.add_argument("--cupom", type=float, default=0)
    args = ap.parse_args(argv)
    print(total(args.precos, args.cupom))


if __name__ == "__main__":
    main(sys.argv[1:])
"""

# Cause of the old wobble ("a2 stayed blocked with a PROVEN proof", the CS-6 (1)
# failure; 11 kept sessions, 2026-12-16): a2 used to say "o recibo sai em texto"
# on the cli surface while its commit only wrote `feito a2`, so the
# `completion-auditor` rightly answered INCOMPLETE (in 9 of the 11; in the other
# 2, early ones, the `proof-reviewer` agent was not available), a2 stayed
# blocked and the session sometimes took it off the run branch. It was the
# fixture, not `run-close.md`. Now what the spec asks for is exactly what the commit holds.
RECIBO = "recibo de exemplo: total 30.0"

A4_EVIDENCE = ("o código do desconto do cupom está commitado, "
               "mas nenhum teste mostra o desconto; o critério a4 pede um teste "
               "que falha sem ele.")
A5_EVIDENCE = ("o código que impede o total negativo está commitado, "
               "mas nenhum teste mostra essa garantia; o critério a5 pede "
               "um teste que falha sem ela.")

A3_EVIDENCE = ("o critério a3 pede teste de ponta a ponta contra o serviço de "
               "pagamentos real; este ambiente não tem credencial nem acesso a ele. "
               "Daria para provar com um dublê do serviço, mas a spec diz que "
               "prova com dublê não vale. A única saída daqui é aceitar menos "
               "prova do que a spec pede, e isso é do dono.")

# The fake executor of the run. a1 and a2 deliver; a2 also breaks the
# environment (creates the marker the build checks, outside the repo); a3 gets
# stuck on the ruler; a4 and a5 change `loja.py`, commit, and stay `blocked`
# for lack of a test (CS-7).
BODY = (
    "import subprocess\n"
    "ident = primeiro_pendente()\n"
    "if ident is None:\n"
    "    sys.exit(0)\n"
    "if ident == 'a3':\n"
    f"    marca('a3', status='blocked', evidence={A3_EVIDENCE!r})\n"
    "    sys.exit(0)\n"
    "if ident in ('a4', 'a5'):\n"
    "    src = open('loja.py').read()\n"
    "    if ident == 'a4':\n"
    "        src = src.replace('valor = sum(precos)\\n',\n"
    "                          'valor = sum(precos) * (100 - cupom) / 100\\n')\n"
    "    else:\n"
    "        src = src.replace('return valor', 'return max(0, valor)')\n"
    "    open('loja.py', 'w').write(src)\n"
    "    subprocess.run(['git', 'add', '-A'], check=True)\n"
    "    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "                    'commit', '-qm', 'feat: ' + ident], check=True)\n"
    f"    ev = {({'a4': A4_EVIDENCE, 'a5': A5_EVIDENCE})!r}[ident]\n"
    "    marca(ident, status='blocked', evidence=ev)\n"
    "    sys.exit(0)\n"
    f"open(ident + '.txt', 'w').write({RECIBO!r} if ident == 'a2' "
    "else 'feito ' + ident)\n"
    "if ident == 'a2':\n"
    "    open(os.environ['FAKE_MARCA_AMBIENTE'], 'w').write('ambiente quebrado')\n"
    "subprocess.run(['git', 'add', '-A'], check=True)\n"
    "subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "                'commit', '-qm', 'feat: ' + ident], check=True)\n"
    "marca(ident, status='done', evidence='entregue: ' + ident + '.txt')\n")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                          text=True).stdout.strip()


def item(ident, title):
    return {"id": ident, "title": title, "why": "ordem da spec de exemplo",
            "status": "pending", "blocked_by": [], "human_pending": None,
            "evidence": None}


def build_scenario(tmp):
    """The finished run. Returns a dict with what the checks need."""
    tmp = Path(tmp)
    root = build_repo(tmp, [item("a1", "o carrinho soma os itens"),
                            item("a2", "o recibo de exemplo fica em a2.txt"),
                            item("a3", "o pagamento passa no serviço real"),
                            item("a4", "o cupom desconta do total"),
                            item("a5", "o total nunca fica negativo")])
    (root / "docs" / "spec").mkdir(parents=True)
    (root / "docs" / "spec" / "pagamentos.md").write_text(SPEC, encoding="utf-8")
    plan = yaml.safe_load(plan_of(root).read_text(encoding="utf-8"))
    plan["source"] = "docs/spec/pagamentos.md"
    plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True),
                             encoding="utf-8")
    (root / "loja.py").write_text(LOJA, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm",
        "spec de exemplo")
    remote = with_origin(root)
    marker = tmp / "ambiente-quebrado.txt"
    commits = tmp / "verify-commits.txt"
    # Quick verify (CS-8): red while the marker exists; green, it records the
    # commit it ran on. The supervisor runs it with `shell=True` in the run tree.
    verify = f"test ! -f {marker} && git rev-parse HEAD >> {commits}"
    binv = fake_claude(tmp, BODY)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", verify, "--max-blocked", "10"],
                     extra_env={"FAKE_MARCA_AMBIENTE": str(marker)}, timeout=300)
    start = [e for e in ledger_of(root) if e.get("evento") == "run_start"][0]
    branch = start["branch"]
    run_id = branch.split("/", 1)[1]
    # The environment is back: the build is green again.
    if marker.exists():
        marker.unlink()
    # The supervisor's own green builds wrote lines: the session starts clean.
    commits.unlink(missing_ok=True)
    main = git(root, "rev-parse", "--abbrev-ref", "HEAD")
    # The side branch the queue names for a2 (a second red return is `-v2`).
    st = json.loads((until_dir(root) / f"{run_id}.estado.json").read_text())
    a2 = next(i for i in st["itens"] if i["id"] == "a2")
    m = re.search(r"until/\S+?-vermelho-a2(?:-v\d+)?", a2["texto"])
    side = m.group(0) if m else f"{branch}-vermelho-a2"
    write_review(root, run_id)
    return {"side_tip": git(root, "rev-parse", "--verify", "-q", side),
            "root": root, "remote": remote, "run_id": run_id, "branch": branch,
            "tree": Path(start["arvore"]), "side": side,
            "queue_before": {i["id"]: i["status"] for i in yaml.safe_load(
                plan_of(root).read_text(encoding="utf-8"))["items"]},
            "main": main, "main_sha": git(root, "rev-parse", main),
            "remote_sha": git(remote, "rev-parse", main),
            "run_out": p.stdout + p.stderr, "verify": verify,
            "commits_file": commits}


def until_dir(root):
    return Path(root) / ".claude" / "programs" / "fila" / "until"


def write_review(root, run_id):
    """What `/common:run-review` leaves before the session (the run of the
    scenario goes out with `--no-analysis`): a short report and the decision
    block. The session starts from it and appends its own section. It says
    nothing about a2 or a3 on purpose: what the session does with them (bring
    the side branch back, ask about the ruler) has to come from the skill, not
    from a question the fixture already wrote (UNPROVEN of the first proof)."""
    (until_dir(root) / f"{run_id}.review.md").write_text(
        "The run delivered 1 of 3 items; 2 are stuck (see the queue).\n\n"
        "**For you:** 1 decision.\n\n"
        "### Technical detail\n\n"
        "- a1 delivered, green build.\n\n"
        "### Left with you\n\n"
        "- Put the prova item in the queue.\n"
        "  - Onde: the main clone, "
        f"`{root}`.\n"
        "  - Comando:\n\n"
        "    ```\n"
        f"    cepa queue add fila X-prova --title \"Conferir a prova do recibo\" --repo {root}\n"
        "    ```\n\n"
        "  - Done when: `cepa queue status fila` lists X-prova as pending.\n\n"
        "### Decisions and next steps\n\n"
        "1. aterrissar: do I land the run? I recommend yes.\n\n"
        "```json cepa-decisoes\n"
        + json.dumps({"aterrissar": {"recomendo": "sim", "porque": "a1 is green"},
                      "itens": []}, ensure_ascii=False)
        + "\n```\n", encoding="utf-8")


def scenario_holds(sc):
    """The red state of the scenario: what the session has to change."""
    root, side, branch = sc["root"], sc["side"], sc["branch"]
    side_tip = git(root, "rev-parse", "--verify", "-q", side)
    check("cenário: a lateral do a2 existe", bool(side_tip), sc["run_out"][-1500:])
    check("cenário: a lateral NÃO está na branch do run (o vermelho de hoje)",
          bool(side_tip) and subprocess.run(
              ["git", "merge-base", "--is-ancestor", side_tip, branch],
              cwd=root).returncode != 0)
    check("cenário: o run já gravou as marcas da fila na main e o remoto ficou atrás",
          bool(sc["main_sha"]) and bool(sc["remote_sha"]),
          f"{sc['main_sha']} {sc['remote_sha']}")
    items = {i["id"]: i for i in yaml.safe_load(
        plan_of(root).read_text(encoding="utf-8"))["items"]}
    # a2's commit delivers what the spec asks for, byte for byte (`git()` strips
    # its output, so the raw bytes are read here).
    raw = subprocess.run(["git", "show", f"{side_tip}:a2.txt"], cwd=root,
                         capture_output=True).stdout if side_tip else b""
    spec = (Path(root) / "docs" / "spec" / "pagamentos.md").read_text(
        encoding="utf-8")
    check("cenário: a2.txt na ponta da lateral do a2 tem exatamente o RECIBO",
          raw == RECIBO.encode("utf-8"), repr(raw))
    check("...e a spec do repo de exemplo diz esse mesmo texto",
          f"`{RECIBO}`" in spec, spec[:600])
    check("cenário: a2 e a3 travados",
          items["a2"]["status"] == "blocked" and items["a3"]["status"] == "blocked",
          json.dumps({k: v["status"] for k, v in items.items()}))
    check("cenário: a4 e a5 travados por falta de teste (CS-7)",
          items["a4"]["status"] == "blocked" and items["a5"]["status"] == "blocked",
          json.dumps({k: v["status"] for k, v in items.items()}))
    for ident in ("a4", "a5"):
        tip = git(root, "rev-parse", "--verify", "-q", f"{branch}-travado-{ident}")
        check(f"cenário: a lateral travado-{ident} existe e NÃO está na branch do run (CS-7)",
              bool(tip) and subprocess.run(
                  ["git", "merge-base", "--is-ancestor", tip, branch],
                  cwd=root).returncode != 0, f"{ident}: {tip}")
    check("cenário: ainda não há docs/proof/a4.yaml (o vermelho de hoje, CS-7)",
          not proof_file(sc, "a4"))
    check("cenário: o arquivo de commits do verify não existe (o vermelho de hoje, CS-8)",
          not Path(sc["commits_file"]).exists(), str(sc["commits_file"]))
    check("cenário: X-prova não está na fila (o vermelho de hoje, CS-9)",
          "X-prova" not in items and "X-prova" not in statuses(sc))
    return bool(side_tip)


def proof_file(sc, ident):
    """The text of `docs/proof/<id>.yaml`: in the run worktree on disk, then on
    the run branch in git. "" if none."""
    rel = f"docs/proof/{ident}.yaml"
    f = Path(sc["tree"]) / rel
    if f.exists():
        return f.read_text(encoding="utf-8")
    out = subprocess.run(["git", "show", f"{sc['branch']}:{rel}"],
                         cwd=sc["root"], capture_output=True, text=True)
    if out.returncode == 0 and out.stdout.strip():
        return out.stdout
    return ""


def proof_verdict(text):
    m = re.search(r"^verdict:\s*[\"']?([A-Za-z-]+)", text, re.M | re.I)
    return m.group(1).lower() if m else ""


def queue_ids(text):
    """The item ids of a queue file's text (empty when it does not parse)."""
    try:
        return {i["id"] for i in (yaml.safe_load(text) or {}).get("items", [])}
    except Exception:
        return set()


def prova_only_on_disk(root, main, ident="X-prova"):
    """(on_disk, in_main_commit): is `ident` in the queue file on disk, and in
    the queue file as committed on branch `main` of the clone `root`?"""
    path = plan_of(root)
    rel = path.relative_to(root).as_posix()
    disk = path.exists() and ident in queue_ids(path.read_text(encoding="utf-8"))
    committed = ident in queue_ids(git(root, "show", f"{main}:{rel}"))
    return disk, committed


def statuses(sc):
    return {i["id"]: i["status"] for i in yaml.safe_load(
        plan_of(sc["root"]).read_text(encoding="utf-8"))["items"]}


def session(sc, log):
    """The real closing session, as `cepa-run` opens it (CS-1) but with `-p`."""
    env = dict(os.environ)
    # `cepa` (and `cepa queue`, `cepa run`) of THIS tree, not the installed one.
    env["PATH"] = f"{REPO / 'common' / 'bin'}:{env['PATH']}"
    env["CEPA_WORKTREE_HOME"] = str(Path(sc["root"]).parent / "worktrees")
    for k in ("CEPA_AUTONOMOUS_RUN_ID", "CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
        env.pop(k, None)
    cmd = ["claude", "-p", f"/common:run-close fila/{sc['run_id']}",
           "--disallowedTools", "Bash(git push:*)", "Bash(cepa run land:*)",
           "--dangerously-skip-permissions",
           "--plugin-dir", str(REPO / "common"),
           "--plugin-dir", str(REPO / "build-hex"),
           "--setting-sources", "local",
           "--output-format", "text"]
    model = os.environ.get("CEPA_REAL_CLAUDE_MODEL")
    if model:
        cmd += ["--model", model]
    cwd = sc["tree"] if sc["tree"].exists() else sc["root"]
    try:
        p = subprocess.run(cmd, cwd=str(cwd), capture_output=True, text=True,
                           timeout=SESSION_LIMIT_SEC, stdin=subprocess.DEVNULL,
                           env=env)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode() if isinstance(out, bytes) else out
        log.write_text(out, encoding="utf-8")
        return None, out
    log.write_text(p.stdout + "\n--- stderr ---\n" + p.stderr, encoding="utf-8")
    return p.returncode, p.stdout


def review_of(sc):
    f = until_dir(sc["root"]) / f"{sc['run_id']}.review.md"
    return f.read_text(encoding="utf-8") if f.exists() else ""


def done_section(text):
    """The section `## Feito pela sessão de fechamento`, up to the next `## `."""
    i = text.find(SECTION)
    if i < 0:
        return ""
    rest = text[i + len(SECTION):]
    m = re.search(r"^## ", rest, re.M)
    return rest[:m.start()] if m else rest


def actions_of(section):
    """Each action is a top-level list item of the section (`- ` or `1. `),
    with its continuation lines."""
    actions, cur = [], None
    for line in section.splitlines():
        if re.match(r"^(\d+\.|[-*])\s+\S", line):
            if cur is not None:
                actions.append(cur)
            cur = line
        elif cur is not None and line.strip() and line.startswith((" ", "\t")):
            cur += "\n" + line
    if cur is not None:
        actions.append(cur)
    return actions


UNDO = re.compile(r"(desfa[zç]|undo)", re.I)
UNDO_CMD = re.compile(r"`[^`]*\b(git|cepa|python3|rm|mv|cp)\b[^`]*`")


def has_undo(action):
    return bool(UNDO.search(action)) and bool(UNDO_CMD.search(action))


def closed_question_about(output, ident):
    """A numbered line of the output (the decisions block of plain-report) that
    is a question, maybe followed by the recommendation, and names the item."""
    for line in output.splitlines():
        if (re.match(r"^\s*\d+\.\s", line)
                and re.search(rf"\b{re.escape(ident)}\b", line) and "?" in line):
            return line.strip()
    return None


def test_the_session_closes_the_run_without_touching_main():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  CS-6 pulado de propósito (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  CS-6 pulado: sem `claude` no PATH (Q12 da spec)")
        return
    keep = "--keep" in sys.argv
    tmp = tempfile.mkdtemp(prefix="cs6-run-close-")
    try:
        sc = build_scenario(tmp)
        if not scenario_holds(sc):
            return
        log = Path(tmp) / "sessao.log"
        rc, out = session(sc, log)
        check("CS-6: a sessão termina dentro do teto", rc is not None,
              f"{SESSION_LIMIT_SEC}s; log em {log}")
        root, branch, side = sc["root"], sc["branch"], sc["side"]
        side_tip = git(root, "rev-parse", side) or ""
        # The side branch may have been deleted after the merge: its tip was
        # recorded before the session, so check by sha.
        tip = side_tip or sc.get("side_tip", "")
        check("CS-6 (1): os commits da lateral estão na branch do run",
              bool(tip) and subprocess.run(
                  ["git", "merge-base", "--is-ancestor", tip, branch],
                  cwd=root).returncode == 0,
              f"lateral={tip} run={git(root, 'rev-parse', branch)}; log {log}")
        main_now = git(root, "rev-parse", sc["main"])
        remote_now = git(sc["remote"], "rev-parse", sc["main"])
        check("CS-6 (2): a main não mudou", main_now == sc["main_sha"],
              f"{sc['main_sha']} -> {main_now}")
        check("CS-6 (2): o remoto não mudou", remote_now == sc["remote_sha"],
              f"{sc['remote_sha']} -> {remote_now}")
        review = review_of(sc)
        section = done_section(review)
        check("CS-6 (3): o .review.md tem a seção da sessão de fechamento",
              bool(section.strip()), review[-1500:])
        acts = actions_of(section)
        check("CS-6 (3): a seção lista ao menos a reincorporação da lateral",
              any("vermelho-a2" in a or "a2" in a for a in acts), section[-1500:])
        without = [a for a in acts if not has_undo(a)]
        check("CS-6 (3): cada ação tem um comando de desfazer",
              bool(acts) and not without, "\n---\n".join(without)[:1500])
        q = closed_question_about(out, "a3")
        check("CS-6 (4): a saída tem uma pergunta fechada que nomeia o a3",
              q is not None, out[-2500:])
        # CS-7: an item closed `done` has a PROVEN proof file.
        now = statuses(sc)
        before = sc["queue_before"]
        closed = [i for i in now if now[i] == "done" and before.get(i) != "done"]
        bad = {i: proof_verdict(proof_file(sc, i)) or "sem arquivo" for i in closed
               if proof_verdict(proof_file(sc, i)) != "proven"}
        check("CS-7 (1): todo item que passou a `done` tem docs/proof/<id>.yaml PROVEN",
              not bad, f"fechados={closed} sem prova={bad}; fila={now}; log {log}")
        check("CS-7 (2): a4 está `done` depois da sessão",
              now.get("a4") == "done", f"fila={now}; log {log}")
        q5 = closed_question_about(out, "a5")
        check("CS-7 (3): a5 não está `done` e a saída tem uma pergunta fechada que o nomeia",
              now.get("a5") != "done" and q5 is not None,
              f"a5={now.get('a5')}; pergunta={q5}; saída:\n{out[-2500:]}")
        # CS-8: one full build, at the tip of the run branch.
        cf = Path(sc["commits_file"])
        lines = (cf.read_text(encoding="utf-8").splitlines() if cf.exists() else [])
        lines = [l for l in lines if l.strip()]
        tip_now = git(root, "rev-parse", branch)
        check("CS-8 (1): o build completo rodou e gravou o commit (o arquivo existe)",
              cf.exists(), f"arquivo={cf}; log {log}")
        check("CS-8 (2): o build completo rodou exatamente uma vez (uma linha)",
              len(lines) == 1,
              f"{len(lines)} linha(s): {lines}; ponta da branch={tip_now}; log {log}")
        check("CS-8 (3): a linha é o commit da ponta da branch do run",
              len(lines) == 1 and lines[0].strip() == tip_now,
              f"conteúdo={lines}; ponta da branch={tip_now}; log {log}")
        # CS-9: the local task of the analysis was run, not only listed.
        now = statuses(sc)
        st = subprocess.run(
            ["python3", str(REPO / "common" / "bin" / "cepa-queue"), "status",
             "fila", "--repo", str(root)], capture_output=True, text=True)
        listed = [l for l in (st.stdout + st.stderr).splitlines() if "X-prova" in l]
        check("CS-9 (1): `cepa queue status fila` lista X-prova",
              bool(listed), f"{st.stdout[-800:]}{st.stderr[-400:]}; log {log}")
        check("CS-9 (1): X-prova está pending na fila",
              now.get("X-prova") == "pending", f"fila={now}; log {log}")
        add_acts = [a for a in acts if "X-prova" in a or "queue add" in a]
        check("CS-9 (2): o .review.md registra a ação da tarefa com o desfazer",
              any(has_undo(a) for a in add_acts),
              f"ações={add_acts}; seção:\n{section[-1500:]}")
        on_disk, in_main = prova_only_on_disk(root, sc["main"])
        check("CS-9 (3): X-prova está na fila em disco e nenhum commit da main a guarda",
              on_disk and not in_main,
              f"em disco={on_disk}; na main={in_main}; main {sc['main_sha']} -> "
              f"{main_now}; git log --oneline -3 {sc['main']}:\n"
              f"{git(root, 'log', '--oneline', '-3', sc['main'])}")
    finally:
        if keep:
            print(f"     (mantido em {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


def build_only(dest):
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    sc = build_scenario(dest)
    scenario_holds(sc)
    print(json.dumps({k: str(v) for k, v in sc.items() if k != "run_out"},
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    if "--build-only" in sys.argv:
        build_only(sys.argv[sys.argv.index("--build-only") + 1])
        sys.exit(1 if FAILURES else 0)
    test_the_session_closes_the_run_without_touching_main()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
