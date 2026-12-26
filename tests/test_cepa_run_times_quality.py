#!/usr/bin/env python3
"""CS-8 of docs/spec/tempos-do-run.md: the comparison of runs (`cepa run times`
with no target) shows the quality signals next to the time. Over a temporary git
repo with two landed runs, the first with a red build, a second attempt and a
stuck item, and a later `fix` commit that changes a line written by the first
run, each run shows its counts of red builds, new attempts and stuck items, the
first counts 1 later fix and the second 0, and each says how many days ago it
ended. A `fix` made inside the run itself does not count.

Run with `python3 tests/test_cepa_run_times_quality.py`.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, CEPA_UNTIL  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "common" / "bin"))
import _run_fixes  # noqa: E402
import _run_times  # noqa: E402


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(root, msg, path, text):
    (Path(root) / path).write_text(text, encoding="utf-8")
    git(root, "add", path)
    git(root, "commit", "-q", "-m", msg)
    return git(root, "rev-parse", "HEAD")


def stamp(days_ago, hour):
    at = (datetime.now() - timedelta(days=days_ago)).replace(
        hour=hour, minute=0, second=0, microsecond=0)
    return at.isoformat(timespec="seconds")


def write_ledger(root, name, events):
    path = Path(root) / ".claude" / "queues" / "q" / "until" / f"{name}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return path


def landed_repo(tmp, keep_branch=False):
    """Two runs landed with `merge --no-ff`: R1 (5 days ago) writes a.txt and
    fixes its own line inside the run; R2 (2 days ago) writes b.txt. Then, on
    main: a later `fix` changes a line of R1, a non-fix commit changes a line of
    R2, and a `fix` that only ADDS lines lands next to R2's lines."""
    root = Path(tmp) / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    (root / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    git(root, "add", ".gitignore")
    git(root, "commit", "-q", "-m", "init")
    base1 = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "-b", "until/r1")
    commit(root, "r1: add a", "a.txt", "one\ntwo\nthree\n")
    commit(root, "fix: r1 fixes its own line", "a.txt", "one\nTWO\nthree\n")
    git(root, "checkout", "-q", "main")
    git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r1")
    if not keep_branch:
        git(root, "branch", "-q", "-D", "until/r1")
    base2 = git(root, "rev-parse", "HEAD")
    git(root, "checkout", "-q", "-b", "until/r2")
    commit(root, "r2: add b", "b.txt", "alpha\nbeta\n")
    git(root, "checkout", "-q", "main")
    git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r2")
    git(root, "tag", "landed/q/r2", "HEAD")
    git(root, "branch", "-q", "-D", "until/r2")
    commit(root, "fix: wrong word in a", "a.txt", "one\nTWO\nTHREE\n")
    commit(root, "rename beta", "b.txt", "alpha\nBETA\n")
    commit(root, "fix: add gamma", "b.txt", "alpha\nBETA\ngamma\n")
    r1 = [
        dict(quando=stamp(5, 9), evento="run_start", base=base1, branch="until/r1"),
        dict(quando=stamp(5, 9), evento="item_start", id="x", fila="q", tentativa=1),
        dict(quando=stamp(5, 10), evento="item_end", id="x", status="done", segundos=600),
        dict(quando=stamp(5, 10), evento="verify", id="x", verde=False, segundos=60),
        dict(quando=stamp(5, 10), evento="item_start", id="x", fila="q", tentativa=2),
        dict(quando=stamp(5, 11), evento="item_end", id="x", status="done", segundos=600),
        dict(quando=stamp(5, 11), evento="verify", id="x", verde=True, segundos=60),
        dict(quando=stamp(5, 11), evento="item_start", id="y", fila="q", tentativa=1),
        dict(quando=stamp(5, 12), evento="item_end", id="y", status="blocked", segundos=300),
        dict(quando=stamp(5, 12), evento="run_end", entregues=1),
    ]
    r2 = [
        dict(quando=stamp(2, 9), evento="run_start", base=base2, branch="until/r2"),
        dict(quando=stamp(2, 9), evento="item_start", id="z", fila="q", tentativa=1),
        dict(quando=stamp(2, 10), evento="item_end", id="z", status="done", segundos=600),
        dict(quando=stamp(2, 10), evento="verify", id="z", verde=True, segundos=60),
        dict(quando=stamp(2, 10), evento="run_end", entregues=1),
    ]
    write_ledger(root, "r1", r1)
    write_ledger(root, "r2", r2)
    return root


def run_times(root, *extra):
    cfg = Path(root).parent / "claude-config"
    cfg.mkdir(exist_ok=True)
    env = dict(os.environ, CLAUDE_CONFIG_DIR=str(cfg))
    return subprocess.run([sys.executable, str(CEPA_UNTIL), "times",
                           "--repo", str(root), *extra], cwd=str(root),
                          capture_output=True, text=True, timeout=120, env=env)


def block_of(out, target):
    """The run's line and the quality line right under it."""
    lines = out.splitlines()
    for i, line in enumerate(lines):
        if line.strip().startswith(target):
            return line + "\n" + (lines[i + 1] if i + 1 < len(lines) else "")
    return ""


def test_each_run_shows_its_quality_next_to_its_time():
    with tempfile.TemporaryDirectory() as tmp:
        root = landed_repo(tmp)
        p = run_times(root)
        out = p.stdout
        check("sai 0", p.returncode == 0, out + p.stderr)
        r1, r2 = block_of(out, "q/r1"), block_of(out, "q/r2")
        check("r1: 1 build vermelho, 1 nova tentativa, 1 travado",
              "red builds 1" in r1 and "new attempts 1" in r1
              and "stuck 1" in r1, r1)
        check("r1: 1 conserto posterior, como pista (hint)",
              "later fixes (hint) 1" in r1, r1)
        check("r1 terminou há 5 dias", "ended 5 days ago" in r1, r1)
        check("r2: zero em tudo",
              "red builds 0" in r2 and "new attempts 0" in r2
              and "stuck 0" in r2 and "later fixes (hint) 0" in r2, r2)
        check("r2 terminou há 2 dias", "ended 2 days ago" in r2, r2)


def test_json_carries_the_same_signals():
    with tempfile.TemporaryDirectory() as tmp:
        root = landed_repo(tmp)
        data = json.loads(run_times(root, "--json").stdout)
        rows = {r["target"]: r for r in data["runs"]}
        q1, q2 = rows["q/r1"], rows["q/r2"]
        check("json r1", (q1["red_builds"], q1["new_attempts"], q1["stuck"],
                          q1["later_fixes"], q1["ended_days_ago"]) == (1, 1, 1, 1, 5),
              str(q1))
        check("json r2", (q2["red_builds"], q2["new_attempts"], q2["stuck"],
                          q2["later_fixes"], q2["ended_days_ago"]) == (0, 0, 0, 0, 2),
              str(q2))


def test_the_run_branch_still_there_links_the_run_the_same_way():
    with tempfile.TemporaryDirectory() as tmp:
        root = landed_repo(tmp, keep_branch=True)
        data = json.loads(run_times(root, "--json").stdout)
        rows = {r["target"]: r for r in data["runs"]}
        check("com a branch do run viva, r1 ainda conta 1 conserto",
              rows["q/r1"]["later_fixes"] == 1, str(rows["q/r1"]))


def test_a_fix_that_only_deletes_a_line_of_the_run_counts():
    with tempfile.TemporaryDirectory() as tmp:
        root = landed_repo(tmp)
        commit(root, "fix: drop alpha", "b.txt", "BETA\ngamma\n")
        rows = {r["target"]: r for r in
                json.loads(run_times(root, "--json").stdout)["runs"]}
        check("apagar uma linha de r2 conta 1 conserto para r2",
              rows["q/r2"]["later_fixes"] == 1, str(rows["q/r2"]))
        check("r1 continua com 1", rows["q/r1"]["later_fixes"] == 1,
              str(rows["q/r1"]))
        line = block_of(run_times(root).stdout, "q/r2")
        check("a tela mostra o conserto de r2", "later fixes (hint) 1" in line,
              line)


def test_a_run_git_cannot_link_shows_the_fixes_as_missing():
    with tempfile.TemporaryDirectory() as tmp:
        root = landed_repo(tmp)
        write_ledger(root, "r0", [
            dict(quando=stamp(9, 9), evento="run_start"),
            dict(quando=stamp(9, 10), evento="run_end", entregues=0)])
        p = run_times(root)
        r0 = block_of(p.stdout, "q/r0")
        check("run sem base nem branch: consertos ausentes (—), nunca 0",
              "later fixes (hint) —" in r0, r0)
        data = json.loads(run_times(root, "--json").stdout)
        rows = {r["target"]: r for r in data["runs"]}
        check("json: later_fixes null", rows["q/r0"]["later_fixes"] is None,
              str(rows["q/r0"]))


def plain_repo(tmp):
    root = Path(tmp) / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(root)], check=True)
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    (root / ".gitignore").write_text(".claude/\n", encoding="utf-8")
    git(root, "add", ".gitignore")
    git(root, "commit", "-q", "-m", "init")
    return root


def ledger_of(base, branch, days, end_days=None):
    end_days = days if end_days is None else end_days
    return [dict(quando=stamp(days, 9), evento="run_start", base=base, branch=branch),
            dict(quando=stamp(end_days, 10), evento="run_end", entregues=0)]


def fixes_of(root):
    p = run_times(root, "--json")
    check("--json sai 0", p.returncode == 0, p.stdout + p.stderr)
    return {r["target"]: r["later_fixes"] for r in json.loads(p.stdout)["runs"]}


def test_a_landing_tag_on_the_merge_links_only_the_run_side():
    """The tag of a `--no-ff` landing is the merge: the run is its second parent,
    so a commit made on main during the run is not the run's."""
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: add a", "a.txt", "one\n")
        git(root, "checkout", "-q", "main")
        commit(root, "other work on main", "c.txt", "main line\n")
        git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r")
        git(root, "tag", "landed/q/r", "HEAD")
        git(root, "branch", "-q", "-D", "until/r")
        commit(root, "fix: main line", "c.txt", "MAIN LINE\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("um fix numa linha que o main escreveu durante o run não conta",
              fixes_of(root) == {"q/r": 0}, str(fixes_of(root)))


def test_a_landing_tag_on_a_plain_commit_is_the_tip_itself():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: add a", "a.txt", "one\n")
        git(root, "checkout", "-q", "main")
        git(root, "merge", "-q", "--ff-only", "until/r")
        git(root, "tag", "landed/q/r", "HEAD")
        git(root, "branch", "-q", "-D", "until/r")
        commit(root, "fix: one", "a.txt", "ONE\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("tag num commit comum (pouso fast-forward): o próprio commit é a ponta",
              fixes_of(root) == {"q/r": 1}, str(fixes_of(root)))


def test_a_merge_subject_naming_the_destination_links_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: add a", "a.txt", "one\n")
        git(root, "checkout", "-q", "main")
        commit(root, "other work on main", "c.txt", "x\n")
        git(root, "merge", "-q", "--no-ff", "-m", "Merge branch 'until/r' into trunk",
            "until/r")
        git(root, "branch", "-q", "-D", "until/r")
        commit(root, "fix: one", "a.txt", "ONE\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("merge `Merge branch '<branch>' into <destino>` também liga o run",
              fixes_of(root) == {"q/r": 1}, str(fixes_of(root)))


def test_a_base_git_does_not_know_shows_missing():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: add a", "a.txt", "one\n")
        git(root, "checkout", "-q", "main")
        write_ledger(root, "r", ledger_of("0" * 40, "until/r", 2))
        check("base desconhecida do git: — (null), nunca 0",
              fixes_of(root) == {"q/r": None}, str(fixes_of(root)))


def test_a_fix_over_several_lines_counts_a_run_line_that_is_not_the_first():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        commit(root, "before the run", "d.txt", "old\n")
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: second line", "d.txt", "old\nnew\n")
        git(root, "checkout", "-q", "main")
        git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r")
        commit(root, "fix: both lines", "d.txt", "OLD\nNEW\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("o fix muda 2 linhas e só a segunda é do run: conta 1",
              fixes_of(root) == {"q/r": 1}, str(fixes_of(root)))


def test_a_fix_over_lines_of_two_run_commits_counts_once():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: first", "a.txt", "one\n")
        commit(root, "r: second", "a.txt", "one\ntwo\n")
        git(root, "checkout", "-q", "main")
        git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r")
        commit(root, "fix: both", "a.txt", "ONE\nTWO\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("um fix sobre linhas de dois commits do run conta 1, não 2",
              fixes_of(root) == {"q/r": 1}, str(fixes_of(root)))


def test_a_fix_that_also_adds_a_new_file_still_counts():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        base = git(root, "rev-parse", "HEAD")
        git(root, "checkout", "-q", "-b", "until/r")
        commit(root, "r: add a", "a.txt", "one\n")
        git(root, "checkout", "-q", "main")
        git(root, "merge", "-q", "--no-ff", "--no-edit", "until/r")
        (root / "new.txt").write_text("brand new\n", encoding="utf-8")
        git(root, "add", "new.txt")
        commit(root, "fix: one, plus a new file", "a.txt", "ONE\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("fix que também cria arquivo novo: conta 1 e não quebra",
              fixes_of(root) == {"q/r": 1}, str(fixes_of(root)))


def test_a_run_without_commits_has_zero_later_fixes():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        commit(root, "before", "a.txt", "one\n")
        base = git(root, "rev-parse", "HEAD")
        git(root, "branch", "until/r")
        commit(root, "fix: one", "a.txt", "ONE\n")
        write_ledger(root, "r", ledger_of(base, "until/r", 2))
        check("run ligado ao git mas sem commits: 0, não —",
              fixes_of(root) == {"q/r": 0}, str(fixes_of(root)))

def test_the_age_and_the_counts_are_worded_per_run():
    with tempfile.TemporaryDirectory() as tmp:
        root = plain_repo(tmp)
        write_ledger(root, "a-today", [
            dict(quando=stamp(0, 0), evento="run_start"),
            dict(quando=stamp(0, 0), evento="item_start", id="i", fila="q"),
            dict(quando=stamp(0, 0), evento="verify", id="i", verde=False),
            dict(quando=stamp(0, 0), evento="verify", id="i", verde=False),
            dict(quando=stamp(0, 0), evento="item_start", id="i", fila="q",
                 tentativa=2),
            dict(quando=stamp(0, 0), evento="item_start", id="j", fila="q"),
            dict(quando=stamp(0, 0), evento="item_end", id="j", status="blocked"),
            dict(quando=stamp(0, 0), evento="run_end")])
        write_ledger(root, "b-yday", [
            dict(quando=stamp(1, 9), evento="run_start"),
            dict(quando=stamp(1, 10), evento="run_end")])
        write_ledger(root, "c-span", [
            dict(quando=stamp(6, 9), evento="run_start"),
            dict(quando=stamp(4, 10), evento="run_end")])
        write_ledger(root, "d-open", [
            dict(quando=stamp(3, 9), evento="run_start"),
            dict(quando=stamp(3, 10), evento="item_start", id="i", fila="q")])
        write_ledger(root, "e-nodate", [dict(evento="run_start"),
                                        dict(evento="run_end")])
        out = run_times(root).stdout
        a, b, c, d, e = (block_of(out, f"q/{n}") for n in
                         ("a-today", "b-yday", "c-span", "d-open", "e-nodate"))
        check("2 builds vermelhos e 1 nova tentativa, cada um no seu lugar",
              "red builds 2" in a and "new attempts 1" in a, a)
        check("1 travado, número próprio (nem o dos vermelhos nem o das tentativas)",
              "stuck 1" in a, a)
        check("terminou hoje: ended today", "ended today" in a, a)
        check("ontem: ended 1 day ago", "ended 1 day ago" in b, b)
        check("começou há 6 dias, terminou há 4: conta do fim",
              "ended 4 days ago" in c, c)
        check("não terminado: last event 3 days ago",
              "last event 3 days ago" in d, d)
        check("sem horário nenhum (fica not finished): last event —",
              "last event —" in e, e)

def test_signals_from_events():
    ev = [
        {"evento": "item_start", "id": "a", "fila": "q", "tentativa": 1},
        {"evento": "item_end", "id": "a", "status": "done"},
        {"evento": "verify", "id": "a", "verde": False},
        {"evento": "volta_vermelha", "id": "a", "status": "blocked"},
        {"evento": "item_start", "id": "b", "fila": "q"},
        {"evento": "item_end", "id": "b", "status": "blocked"},
        {"evento": "item_start", "id": "b", "fila": "q", "tentativa": 2},
        {"evento": "item_end", "id": "b", "status": "done"},
        {"evento": "item_start", "id": "c", "fila": "q", "tentativa": 3},
        {"evento": "esgotado", "id": "c", "bloqueado": True},
        {"evento": "verify", "id": "b", "par": "c", "verde": False},
        {"evento": "verify", "id": "b", "verde": True},
    ]
    ev += [
        {"evento": "verify", "id": "b"},
        {"evento": "item_start", "id": "d", "fila": "q1"},
        {"evento": "item_end", "id": "d", "status": "blocked"},
        {"evento": "item_start", "id": "d", "fila": "q2"},
        {"evento": "item_end", "id": "d", "status": "done"},
        {"evento": "item_start", "id": "e", "fila": "q"},
        {"evento": "esgotado", "id": "e"},
        {"evento": "item_start", "id": "f", "fila": "q"},
        {"evento": "item_end", "id": "f", "status": "pending"},
        {"evento": "item_start", "id": "g", "fila": "q"},
        {"evento": "item_end", "id": "g", "status": "failed"},
    ]
    s = _run_times.quality(ev)
    check("2 builds vermelhos (um por evento verify)", s["red_builds"] == 2, str(s))
    check("2 novas tentativas (b na 2ª, c na 3ª)", s["new_attempts"] == 2, str(s))
    check("travados: a (volta vermelha), c (esgotado) e d da fila q1; b fechou "
          "done, d de q2 é outro item, e (esgotado sem bloqueado), f e g não",
          s["stuck"] == 3, str(s))


def test_a_build_that_judged_nothing_is_not_a_red_build():
    cut = _run_times.UNFINISHED
    shut = f"{_run_times.NO_WORKTREE} at 0123456789: fatal: no"
    cases = [
        ("cortado pela janela", cut),
        ("árvore que não abriu", shut),
        ("lote tirado por corte",
         f"the full build of the batch, run on a5, {cut}"),
        ("lote tirado sem árvore",
         f"the build of the batch's last commit 0123456789 {shut}"),
    ]
    for label, motivo in cases:
        s = _run_times.quality([{"evento": "verify", "id": "a",
                                 "verde": False, "motivo": motivo}])
        check(f"{label}: não conta como build vermelho",
              s["red_builds"] == 0, f"{motivo} {s}")
    s = _run_times.quality(
        [{"evento": "verify", "verde": False, "motivo": "exited 1"},
         {"evento": "verify", "verde": False, "motivo": None}])
    check("vermelho de verdade continua contando", s["red_builds"] == 2, str(s))


def test_fix_subjects():
    yes = ["fix: x", "Fix the typo", "fix(cepa-run): y", "FIX x", "fix",
           "fix!: breaking", "fix-up the panel"]
    no = ["fixture: x", "fixup! x", "prefix: fix x", "tests: fix x", "fixes x"]
    check("assuntos que contam como fix",
          all(_run_fixes.is_fix(s) for s in yes), str(yes))
    check("assuntos que não contam",
          not any(_run_fixes.is_fix(s) for s in no), str(no))


def test_days_ago():
    now = datetime(2026, 12, 18, 9, 0)
    check("mesmo dia: 0", _run_times.days_ago("2026-12-18T08:00:00", now) == 0)
    check("ontem à noite: 1",
          _run_times.days_ago("2026-12-17T23:00:00", now) == 1)
    check("sem horário: None", _run_times.days_ago(None, now) is None)
    tz = os.environ.get("TZ")
    os.environ["TZ"] = "America/Sao_Paulo"
    time.tzset()
    try:
        check("carimbo com fuso vira hora local antes da conta",
              _run_times.days_ago("2026-12-18T01:00:00+00:00", now) == 1)
    finally:
        if tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = tz
        time.tzset()


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
