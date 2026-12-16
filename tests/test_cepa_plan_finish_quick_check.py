#!/usr/bin/env python3
"""`cepa-queue finish <queue> <id> --status done` runs the repo's quick check.

Why (BACKLOG "Agentes fecham item sem rodar os testes do repo inteiro"): agents
closed items without the repo-wide checks and the supervisor's full suite (62 to
87 min) came back red. A repo declares its quick check in `.claude/quick-check`
(one line with the command; blank and `#` lines ignored). When the session
root has that file, `finish --status done` runs the command there and refuses
(exit 2, nothing closed, the reason kept in `finish_recusado`) when it exits
non-zero or passes the ceiling (540 s; `CEPA_QUICK_CHECK_CEILING` seconds
shortens it for tests). It runs only after the cheap refusals, with the agent
session variables removed, and the plan is re-read from disk afterwards so a
write by another session during the check is not lost. `--supervisor` skips
it; `blocked`/`pending` never run it; no file, nothing changes.

Run with `python3 tests/test_cepa_plan_finish_quick_check.py`. Subprocess
against the real CLI in temporary git repos.
"""

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

try:
    import yaml
except ImportError:
    print("✗ precisa de PyYAML (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

REPO = Path(__file__).resolve().parent.parent
CEPA_PLAN = REPO / "common" / "bin" / "cepa-queue"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run(repo, *args, session=None, env_extra=None):
    env = dict(os.environ)
    for v in ("CEPA_WT_CLAIM", "CEPA_RUN", "CEPA_UNTIL_RUN", "CLAUDECODE",
              "CEPA_QUICK_CHECK_CEILING"):
        env.pop(v, None)
    if session:
        env["CLAUDE_SESSION_ID"] = session
    else:
        env.pop("CLAUDE_SESSION_ID", None)
    env.update(env_extra or {})
    return subprocess.run([sys.executable, str(CEPA_PLAN)] + list(args),
                          capture_output=True, text=True, cwd=str(repo), env=env)


def git(d, *args):
    return subprocess.run(["git", "-C", str(d), *args], capture_output=True,
                          text=True, check=True).stdout.strip()


def item(ident):
    return {"id": ident, "title": f"item {ident}", "why": f"porque {ident}",
            "status": "pending", "blocked_by": [], "human_pending": None}


def make_repo(base, given_name, quick=None, prep=None):
    """Git repo with a queue of two items; `quick` is the content of
    .claude/quick-check (committed, so the tree starts clean)."""
    d = Path(base) / given_name
    d.mkdir(parents=True)
    git(d, "init", "-q")
    git(d, "config", "user.email", "t@t")
    git(d, "config", "user.name", "t")
    (d / "code.py").write_text("x = 1\n")
    if prep:
        prep(d)
    p = d / "itens.json"
    p.write_text(json.dumps([item("A"), item("B")]), encoding="utf-8")
    r = run(d, "write", "fila", "--items", str(p), "--source", "teste",
            "--when", "2026-12-16", "--repo", ".")
    assert r.returncode == 0, r.stderr
    p.unlink()
    if quick is not None:
        (d / ".claude").mkdir(exist_ok=True)
        (d / ".claude" / "quick-check").write_text(quick, encoding="utf-8")
    git(d, "add", "-A", "-f")
    git(d, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "init")
    r = run(d, "start", "fila", "A", "--repo", ".", session="s1")
    assert r.returncode == 0, r.stderr
    return d


def plan_item(d, ident="A"):
    plan = yaml.safe_load((d / ".claude/queues/fila/queue.yaml")
                          .read_text(encoding="utf-8"))
    return {i["id"]: i for i in plan["items"]}[ident]


def finish(d, status="done", *extra, env_extra=None, session="s1"):
    return run(d, "finish", "fila", "A", "--status", status, "--evidence",
               "feito", "--repo", ".", *extra, session=session,
               env_extra=env_extra)


def test_red_check_does_not_close(base):
    d = make_repo(base, "red", quick="# o quick check\n\n"
                  "echo 'FALHA   tests/test_x.py  (saída 1)'; echo 'Traceback boom'; "
                  "echo '  - tests/test_x.py'; exit 1\n")
    r = finish(d)
    check("check vermelho: finish done sai 2", r.returncode == 2, r.stderr)
    check("...a recusa está em pt-BR e nomeia o comando",
          "quick check" in r.stderr and "tests/test_x.py" in r.stderr
          and "echo 'FALHA" in r.stderr, r.stderr)
    check("...e traz o fim da saída com o arquivo que falhou",
          "Traceback boom" in r.stderr, r.stderr)
    it = plan_item(d)
    check("...o item segue in_progress, sem evidence e ainda reservado",
          it["status"] == "in_progress" and "evidence" not in it
          and it.get("claimed_by"), it)
    log = it.get("finish_recusado") or []
    check("...a recusa ficou em finish_recusado", len(log) == 1
          and log[0].get("status_pedido") == "done"
          and "quick check" in log[0].get("motivo", ""), log)
    check("...sem head_commit", "head_commit" not in it)


def test_green_check_closes_and_runs_in_the_session_root(base):
    where = Path(base) / "green-cwd.txt"
    d = make_repo(base, "green", quick=f"pwd > {where}; exit 0\n")
    r = finish(d)
    check("check verde: finish done sai 0", r.returncode == 0, r.stderr)
    check("...o item vira done", plan_item(d)["status"] == "done")
    check("...o comando rodou na raiz da sessão",
          where.exists() and os.path.realpath(where.read_text().strip())
          == os.path.realpath(d), where.read_text() if where.exists() else "")


def test_blocked_and_pending_never_run_it(base):
    flag = Path(base) / "ran-blocked.txt"
    d = make_repo(base, "blk", quick=f"touch {flag}; exit 1\n")
    r = finish(d, "blocked", "--blocker", "falta credencial")
    check("blocked fecha sem rodar o check", r.returncode == 0
          and not flag.exists() and plan_item(d)["status"] == "blocked",
          r.stderr)
    d2 = make_repo(base, "pnd", quick=f"touch {flag}; exit 1\n")
    r = finish(d2, "pending")
    check("pending reabre sem rodar o check", r.returncode == 0
          and not flag.exists() and plan_item(d2)["status"] == "pending",
          r.stderr)


def test_no_file_changes_nothing(base):
    d = make_repo(base, "semarq")
    r = finish(d)
    check("sem .claude/quick-check o done fecha como antes", r.returncode == 0
          and plan_item(d)["status"] == "done", r.stderr)
    d2 = make_repo(base, "soscomentario", quick="# nada\n\n   \n")
    r = finish(d2)
    check("arquivo só com comentário e linhas em branco também", r.returncode == 0
          and plan_item(d2)["status"] == "done", r.stderr)


def test_cheap_refusals_come_first(base):
    flag = Path(base) / "ran-cheap.txt"
    d = make_repo(base, "barato", quick=f"touch {flag}; exit 0\n")
    (d / "sujo.py").write_text("y = 2\n")
    r = finish(d)
    check("árvore suja: recusa barata, o check nem roda", r.returncode == 2
          and not flag.exists() and "árvore limpa" in r.stderr, r.stderr)
    (d / "sujo.py").unlink()
    r = finish(d, session="outra")
    check("outra sessão: recusa de posse, o check nem roda", r.returncode == 2
          and not flag.exists(), r.stderr)
    r = subprocess.run([sys.executable, str(CEPA_PLAN), "finish", "fila", "A",
                        "--status", "done", "--evidence", " ", "--repo", "."],
                       capture_output=True, text=True, cwd=str(d),
                       env={**os.environ, "CLAUDE_SESSION_ID": "s1"})
    check("evidência vazia: recusa barata, o check nem roda",
          r.returncode == 2 and not flag.exists(), r.stderr)
    r = finish(d, "done", "--human-pending", " ")
    check("--human-pending vazio: recusa barata, o check nem roda",
          r.returncode == 2 and not flag.exists(), r.stderr)


def test_supervisor_skips_it(base):
    flag = Path(base) / "ran-sup.txt"
    d = make_repo(base, "sup", quick=f"touch {flag}; exit 1\n")
    r = finish(d, "done", "--supervisor")
    check("--supervisor fecha done sem rodar o check", r.returncode == 0
          and not flag.exists() and plan_item(d)["status"] == "done", r.stderr)


def test_ceiling_kills_the_whole_group(base):
    child = Path(base) / "grandchild-survived.txt"
    d = make_repo(base, "teto", quick=(
        f"(sleep 6; touch {child}) & sleep 60\n"))
    t0 = time.time()
    r = finish(d, env_extra={"CEPA_QUICK_CHECK_CEILING": "2"})
    took = time.time() - t0
    check("passou do teto: finish done sai 2", r.returncode == 2, r.stderr)
    check("...a recusa diz que passou do teto e que o grupo foi morto",
          "teto" in r.stderr and "grupo de processos" in r.stderr, r.stderr)
    check("...e não esperou o comando inteiro", took < 30, f"{took:.1f}s")
    time.sleep(7)
    check("...o neto do grupo de processos foi morto junto", not child.exists())
    it = plan_item(d)
    check("...o item segue in_progress com a recusa registrada",
          it["status"] == "in_progress" and len(it.get("finish_recusado") or []) == 1,
          it)


WRAPPER = REPO / "tests" / "_run_with_timeout.py"


def alive(marker):
    """True while a process whose command line has `marker` exists."""
    return subprocess.run(["pgrep", "-f", marker],
                          capture_output=True).returncode == 0


def wait_gone(marker, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        if not alive(marker):
            return True
        time.sleep(0.3)
    return not alive(marker)


def test_ceiling_leaves_no_process_behind_even_through_the_runner(base):
    marker = "sleep 4243"
    d = make_repo(base, "tetoc", quick=f"python3 {WRAPPER} 120 {marker}\n")
    r = finish(d, env_extra={"CEPA_QUICK_CHECK_CEILING": "2"})
    check("teto com filho via _run_with_timeout: finish sai 2",
          r.returncode == 2, r.stderr)
    check("...nenhum processo do check sobra (SIGTERM antes do SIGKILL)",
          wait_gone(marker), "sobrou um `sleep 4243`")
    os.system(f"pkill -f '{marker}' 2>/dev/null")
    check("...o item segue in_progress", plan_item(d)["status"] == "in_progress")


def test_sigterm_to_finish_kills_the_check(base):
    import signal
    marker = "sleep 4242"
    d = make_repo(base, "term", quick=f"python3 {WRAPPER} 120 {marker}\n")
    env = dict(os.environ)
    for v in ("CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_QUICK_CHECK_CEILING"):
        env.pop(v, None)
    env["CLAUDE_SESSION_ID"] = "s1"
    proc = subprocess.Popen(
        [sys.executable, str(CEPA_PLAN), "finish", "fila", "A", "--status",
         "done", "--evidence", "feito", "--repo", "."],
        cwd=str(d), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    end = time.time() + 15
    while time.time() < end and not alive(marker):
        time.sleep(0.2)
    check("o check subiu antes do sinal", alive(marker))
    proc.send_signal(signal.SIGTERM)
    try:
        rc = proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
        rc = None
    check("SIGTERM no finish: sai 128+15", rc == 143, rc)
    check("...nenhum processo do check sobra", wait_gone(marker),
          "sobrou um `sleep 4242`")
    os.system(f"pkill -f '{marker}' 2>/dev/null")
    check("...o item segue in_progress e sem evidence",
          plan_item(d)["status"] == "in_progress"
          and "evidence" not in plan_item(d), plan_item(d))


def test_concurrent_plan_write_survives(base):
    edit = ("import yaml,sys; p='.claude/queues/fila/queue.yaml'; "
            "t=open(p).read(); h=t[:t.index('items:')]; "
            "d=yaml.safe_load(t); "
            "[i.update(why='MUDOU DURANTE O CHECK') for i in d['items'] if i['id']=='B']; "
            "open(p,'w').write(h+yaml.dump(d,allow_unicode=True,sort_keys=False))")
    script = Path(base) / "edit_plan.py"
    script.write_text(edit.replace("; ", "\n") + "\n", encoding="utf-8")
    d = make_repo(base, "conc", quick=f"python3 {script}\n")
    r = finish(d)
    check("escrita concorrente: finish done sai 0", r.returncode == 0, r.stderr)
    check("...A fechou done", plan_item(d)["status"] == "done")
    check("...e o que a outra sessão gravou em B durante o check sobreviveu",
          plan_item(d, "B")["why"] == "MUDOU DURANTE O CHECK", plan_item(d, "B"))


def test_concurrent_write_also_survives_a_refusal(base):
    script = Path(base) / "edit_plan2.py"
    script.write_text(
        "import yaml\np='.claude/queues/fila/queue.yaml'\n"
        "t=open(p).read()\nh=t[:t.index('items:')]\nd=yaml.safe_load(t)\n"
        "for i in d['items']:\n    if i['id']=='B': i['why']='OUTRA SESSAO'\n"
        "open(p,'w').write(h+yaml.dump(d,allow_unicode=True,sort_keys=False))\n",
        encoding="utf-8")
    d = make_repo(base, "conc2", quick=f"python3 {script}; exit 1\n")
    r = finish(d)
    check("check vermelho com escrita concorrente: recusado", r.returncode == 2,
          r.stderr)
    check("...a escrita da outra sessão sobreviveu à gravação da recusa",
          plan_item(d, "B")["why"] == "OUTRA SESSAO", plan_item(d, "B"))


def test_the_check_does_not_see_the_agent_session(base):
    probe = ("env | grep -E '^(CEPA_RUN|CEPA_UNTIL_RUN|CLAUDECODE|CLAUDE_SESSION_ID|"
             "CLAUDE_CODE_SESSION_ID|CLAUDE_CODE_ENTRYPOINT|CLAUDE_PROJECT_DIR)=' "
             "&& exit 1; "
             "env | grep -q '^CLAUDE_CONFIG_DIR=' || exit 3; exit 0\n")
    d = make_repo(base, "env", quick=probe)
    r = finish(d, env_extra={"CEPA_RUN": "1", "CLAUDECODE": "1",
                             "CLAUDE_CODE_SESSION_ID": "zzz",
                             "CLAUDE_CODE_ENTRYPOINT": "cli",
                             "CLAUDE_PROJECT_DIR": str(d),
                             "CLAUDE_CONFIG_DIR": str(base)})
    check("o check não vê CEPA_RUN nem as variáveis da sessão e mantém a config",
          r.returncode == 0 and plan_item(d)["status"] == "done", r.stderr)


def test_a_check_that_dirties_the_tree_is_caught(base):
    d = make_repo(base, "suja", quick="echo lixo > resto.txt; exit 0\n")
    r = finish(d)
    check("check que suja a árvore: o gate de árvore limpa recusa",
          r.returncode == 2 and "árvore limpa" in r.stderr, r.stderr)
    check("...o item segue in_progress", plan_item(d)["status"] == "in_progress")


def test_a_check_that_traps_term_and_exits_0_past_the_ceiling_is_refused(base):
    d = make_repo(base, "tetozero", quick=(
        "trap 'exit 0' TERM; sleep 60 & wait\n"))
    r = finish(d, env_extra={"CEPA_QUICK_CHECK_CEILING": "2"})
    check("passou do teto e saiu 0 ao receber TERM: finish done sai 2 mesmo assim",
          r.returncode == 2 and "teto" in r.stderr, r.returncode)
    it = plan_item(d)
    check("...o item segue in_progress, sem evidence, com a recusa registrada",
          it["status"] == "in_progress" and "evidence" not in it
          and len(it.get("finish_recusado") or []) == 1, it)


def load_cepa_queue():
    loader = importlib.machinery.SourceFileLoader("cepa_queue_qc", str(CEPA_PLAN))
    spec = importlib.util.spec_from_loader("cepa_queue_qc", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def test_the_default_ceiling_is_540_and_bad_values_fall_back_to_it(base):
    mod = load_cepa_queue()
    before = os.environ.pop("CEPA_QUICK_CHECK_CEILING", None)
    try:
        check("a constante do teto padrão é 540", mod.QUICK_CHECK_CEILING == 540,
              mod.QUICK_CHECK_CEILING)
        check("sem a variável o teto é 540", mod._quick_check_ceiling() == 540,
              mod._quick_check_ceiling())
        for raw in ("abc", "0", "-5", "-0.5", "   ", ""):
            os.environ["CEPA_QUICK_CHECK_CEILING"] = raw
            check(f"CEPA_QUICK_CHECK_CEILING={raw!r} volta ao teto de 540",
                  mod._quick_check_ceiling() == 540, mod._quick_check_ceiling())
        os.environ["CEPA_QUICK_CHECK_CEILING"] = "2.5"
        check("um valor positivo vale", mod._quick_check_ceiling() == 2.5,
              mod._quick_check_ceiling())
    finally:
        os.environ.pop("CEPA_QUICK_CHECK_CEILING", None)
        if before is not None:
            os.environ["CEPA_QUICK_CHECK_CEILING"] = before


def test_the_refusal_caps_the_tail_at_25_lines_and_the_files_at_12(base):
    # 14 failing files first, then 30 filler lines: the tail (last 25) starts at
    # filler 06 and so never contains a failing line.
    script = Path(base) / "noisy.sh"
    script.write_text(
        "for i in $(seq 1 14); do printf '  - tests/arq%02d.py\\n' $i; done\n"
        "for i in $(seq 1 30); do printf 'ruido %02d\\n' $i; done\n"
        "exit 1\n", encoding="utf-8")
    d = make_repo(base, "caps", quick=f"sh {script}\n")
    r = finish(d)
    err = r.stderr
    check("saída longa: finish done sai 2", r.returncode == 2, err)
    check("...o 12o arquivo que falhou aparece", "tests/arq12.py" in err, err)
    check("...o 13o arquivo que falhou não aparece", "tests/arq13.py" not in err, err)
    check("...a 25a linha contada do fim (ruido 06) aparece", "ruido 06" in err, err)
    check("...a 26a (ruido 05) não aparece", "ruido 05" not in err, err)
    check("...a última linha aparece", "ruido 30" in err, err)


def test_end_to_end_the_real_repo_wide_test_refuses_an_undeclared_deposit(base):
    """The repo's own quick check (`tests/run-all.sh --quick`) through `finish`:
    code in common/ that writes an undeclared `.claude/<name>` turns the real
    tests/test_state_deposits.py red, `finish` refuses naming it, and once the
    writer is gone the same call closes the item. Only that test carries the
    marker in the scratch repo, so the run takes seconds."""
    def prep(d):
        (d / "tests").mkdir()
        for f in (REPO / "tests").iterdir():
            if f.is_file() and (f.name in ("run-all.sh", "test_state_deposits.py")
                                or not f.name.startswith(("test_", "e2e_", "real_"))):
                shutil.copy(f, d / "tests" / f.name)
        shutil.copytree(REPO / "common", d / "common",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (d / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
        (d / "common" / "hooks" / "_zz_writer.py").write_text(
            'P = ".claude/zz-undeclared-deposit"\n', encoding="utf-8")
    d = make_repo(base, "e2e", quick="tests/run-all.sh --quick\n", prep=prep)
    check("o quick check do scratch repo seleciona só o test_state_deposits",
          sum(1 for f in (d / "tests").glob("test_*.py")) == 1)
    r = finish(d)
    check("escritor sem catálogo em common/: finish done sai 2", r.returncode == 2,
          r.stderr[-600:])
    check("...a recusa nomeia tests/test_state_deposits.py",
          "tests/test_state_deposits.py" in r.stderr, r.stderr[-600:])
    check("...o item segue in_progress", plan_item(d)["status"] == "in_progress")
    git(d, "rm", "-q", "-f", "common/hooks/_zz_writer.py")
    git(d, "-c", "commit.gpgsign=false", "commit", "-q", "-m", "fix: no stray writer")
    r = finish(d)
    check("escritor removido: o mesmo finish done fecha (exit 0)",
          r.returncode == 0, r.stderr[-600:])
    check("...o item vira done", plan_item(d)["status"] == "done")


def main():
    with tempfile.TemporaryDirectory() as base:
        for fn in (test_red_check_does_not_close,
                   test_green_check_closes_and_runs_in_the_session_root,
                   test_blocked_and_pending_never_run_it,
                   test_no_file_changes_nothing,
                   test_cheap_refusals_come_first,
                   test_supervisor_skips_it,
                   test_ceiling_kills_the_whole_group,
                   test_ceiling_leaves_no_process_behind_even_through_the_runner,
                   test_sigterm_to_finish_kills_the_check,
                   test_concurrent_plan_write_survives,
                   test_concurrent_write_also_survives_a_refusal,
                   test_the_check_does_not_see_the_agent_session,
                   test_a_check_that_dirties_the_tree_is_caught,
                   test_a_check_that_traps_term_and_exits_0_past_the_ceiling_is_refused,
                   test_the_default_ceiling_is_540_and_bad_values_fall_back_to_it,
                   test_the_refusal_caps_the_tail_at_25_lines_and_the_files_at_12,
                   test_end_to_end_the_real_repo_wide_test_refuses_an_undeclared_deposit):
            print(fn.__name__)
            fn(base)
    print(f"\n{len(FAILURES)} falha(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
