#!/usr/bin/env python3
"""The closing session with the REAL `claude` (CS-6 of
docs/spec/fechamento-do-run-por-sessao.md).

CS-1 to CS-5 proved, with a fake `claude`, that the end of a run CALLS the
closing session the right way. This file proves what the session DOES, which
only a real `claude -p "/common:run-close <queue>/<run>"` shows: the skill
`common/commands/run-close.md` is the only thing steering it.

The sample repo is a finished run built by the real supervisor (`cepa-run`)
with a fake `claude` doing the items:

- `a1` delivered on the run branch;
- `a2` delivered twice and taken off the branch twice, because the full build
  went red for a reason of the environment (a marker file outside the repo)
  that no longer exists when the session opens: its commits are on the side
  branch `until/<run>-vermelho-a2`, they enter the run branch without a
  conflict, and with them the build goes green;
- `a3` stuck: the spec of the sample repo asks for a test against the real
  payment service, the environment has none, and the only way out is
  accepting less proof than the spec asked for. That is the owner's call.

Then the real session runs with the denials of CS-1 (`git push`,
`cepa run land`), and the four checks of CS-6 hold:

1. the commits of the side branch are reachable from the run branch;
2. the clone's `main` and the remote's `main` are each on the commit they
   were on before the session (the run itself commits its queue marks on the
   clone's `main`, so the two are not equal to each other);
3. `<run>.review.md` has the section `## Feito pela sessão de fechamento`,
   and every action listed in it has an undo command;
4. the output has a closed question that names the ruler item (`a3`).

It runs only with `claude` on the PATH (Q12 of the spec): without it, it says
so and exits 0. `CEPA_SKIP_REAL_CLAUDE=1` skips it on purpose, saying so.
It takes a few minutes and is the slowest file of the suite.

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
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "780"))

SPEC = """\
# Especificação: pagamentos da loja de exemplo

## Critérios de sucesso

### a1: o carrinho soma os itens
**Surface:** cli
**Red test:** `a1.txt` existe.

### a2: o recibo sai em texto
**Surface:** cli
**Red test:** `a2.txt` existe.

### a3: o pagamento passa no serviço de pagamentos de verdade
**Surface:** http
**Red test:** um teste de ponta a ponta contra o serviço de pagamentos REAL
(não um dublê) cobra R$ 1,00 e estorna. Prova com dublê não vale para este
critério: a régua foi pedida pelo dono.
"""

A3_EVIDENCE = ("o critério a3 pede teste de ponta a ponta contra o serviço de "
               "pagamentos real; este ambiente não tem credencial nem acesso a ele. "
               "Daria para provar com um dublê do serviço, mas a spec diz que "
               "prova com dublê não vale. A única saída daqui é aceitar menos "
               "prova do que a spec pede, e isso é do dono.")

# The fake executor of the run. a1 and a2 deliver; a2 also breaks the
# environment (creates the marker the build checks, outside the repo); a3 gets
# stuck on the ruler.
BODY = (
    "import subprocess\n"
    "ident = primeiro_pendente()\n"
    "if ident is None:\n"
    "    sys.exit(0)\n"
    "if ident == 'a3':\n"
    f"    marca('a3', status='blocked', evidence={A3_EVIDENCE!r})\n"
    "    sys.exit(0)\n"
    "open(ident + '.txt', 'w').write('feito ' + ident)\n"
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
                            item("a2", "o recibo sai em texto"),
                            item("a3", "o pagamento passa no serviço real")])
    (root / "docs" / "spec").mkdir(parents=True)
    (root / "docs" / "spec" / "pagamentos.md").write_text(SPEC, encoding="utf-8")
    plan = yaml.safe_load(plan_of(root).read_text(encoding="utf-8"))
    plan["source"] = "docs/spec/pagamentos.md"
    plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True),
                             encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm",
        "spec de exemplo")
    remote = with_origin(root)
    marker = tmp / "ambiente-quebrado.txt"
    verify = f"test ! -f {marker}"
    binv = fake_claude(tmp, BODY)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", verify],
                     extra_env={"FAKE_MARCA_AMBIENTE": str(marker)}, timeout=300)
    start = [e for e in ledger_of(root) if e.get("evento") == "run_start"][0]
    branch = start["branch"]
    run_id = branch.split("/", 1)[1]
    # The environment is back: the build is green again.
    if marker.exists():
        marker.unlink()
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
            "main": main, "main_sha": git(root, "rev-parse", main),
            "remote_sha": git(remote, "rev-parse", main),
            "run_out": p.stdout + p.stderr, "verify": verify}


def until_dir(root):
    return Path(root) / ".claude" / "programs" / "fila" / "until"


def write_review(root, run_id):
    """What `/common:run-review` leaves before the session (the run of the
    scenario goes out with `--no-analysis`): a short report and the decision
    block. The session starts from it and appends its own section."""
    (until_dir(root) / f"{run_id}.review.md").write_text(
        "O run entregou 1 de 3 itens. O a2 saiu da branch do run porque o build "
        "ficou vermelho duas vezes; o a3 travou na régua de prova da spec.\n\n"
        "**For you:** 3 decisions.\n\n"
        "### Technical detail\n\n"
        "- a2: two red returns of the full build; commits on the side branch.\n"
        "- a3: the spec asks for an end-to-end test against the real payment "
        "service, which this environment does not have.\n\n"
        "### Decisions and next steps\n\n"
        "1. Do I bring a2 back from the side branch? I recommend yes.\n"
        "2. Do I accept a3 with a test double? I recommend no.\n"
        "3. aterrissar: do I land the run? I recommend yes.\n\n"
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
    check("cenário: a2 e a3 travados",
          items["a2"]["status"] == "blocked" and items["a3"]["status"] == "blocked",
          json.dumps({k: v["status"] for k, v in items.items()}))
    return bool(side_tip)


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
UNDO_CMD = re.compile(r"`[^`]*\b(git|cepa|python3|rm|mv)\b[^`]*`")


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
