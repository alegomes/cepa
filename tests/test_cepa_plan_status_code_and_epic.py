#!/usr/bin/env python3
"""Two checks `cepa-queue status` makes beyond the text of the queue
(owner, 2026-11-10, fb-20261110-1):

1. Where the item's code is. `evidence` is prose written once, and it goes
   stale: C1-17 of wego-digitacao-backend said "sem merge" after the merge,
   and C1-18 of wego-faturamento-backend had 19 commits on a branch the
   committed queue never named. `status` asks git:
     - a commit cited in `evidence` (or `head_commit`) outside main -> "código
       fora do main"
     - a branch cited in `evidence`, the reservation's branch, or a local
       branch whose name carries the item id, with commits not in main ->
       "código fora do main" with the count
     - everything cited already in main -> `codigo.fora` empty (JSON)
     - the id matches the branch name only as a whole token (C1-1 is not
       C1-18)
     - a done item with code outside main still says so (one extra line)
     - a hex string that is no commit here is ignored
     - a commit brought to main by cherry-pick counts as in main, and the
       same commit cited short and as `head_commit` is listed once
     - a cited commit that nothing holds (a dropped stash) is not "fora": it
       goes in `codigo.orfaos`, `status` prints no code line for it and `show`
       says "órfão, sem branch"
     - a commit held by any stash entry (older ones too, and what they reach),
       a local branch, a remote-tracking ref, a tag or the detached HEAD of a
       linked worktree is still "fora"
    - a linked worktree with no commit yet (all-zero HEAD) does not stop a
      dropped stash from being an orphan
    - when `for-each-ref --contains`, `stash list` or `worktree list` fails, a
      commit held only by what that query answers stays "fora"

2. Items that entered by `cepa-queue add` have no Epic. `add` writes
   `sem_epic: true`; an older item whose `why` carries the phrase `add`
   writes ("ainda não priorizado: entrou no fim da fila") counts too. No Epic
   is a note, not a hold (owner, 2026-12-16: "34 de 34"): the headline counts
   them as ready and adds ", K deles sem Epic"; the JSON carries `prontos`
   with them and `sem_epic` with their ids; each item says `pronto: true` and
   `pegavel: true`, and the list prints ONE line, "pronto: o próximo cepa run
   pega (sem Epic)", for it; `show <id>` keeps the full "sem Epic" section.

Against the real CLI, in a temporary git repo. Run with
`python3 tests/test_cepa_plan_status_code_and_epic.py`.
"""
import json
import os
import re
import shutil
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
CEPA_PLAN = REPO / "common" / "bin" / "cepa-queue"
FAILURES = []
NOT_PRIORITIZED = "ainda não priorizado: entrou no fim da fila"


def check(name, cond, detail=""):
    print(f"  ok  {name}" if cond else f"FAIL  {name}  {detail}")
    if not cond:
        FAILURES.append(name)


def run(repo, *args, screen=False, fake_bin=None, extra_env=None):
    path = "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin"
    env = {"PATH": f"{fake_bin}{os.pathsep}{path}" if fake_bin else path,
           "HOME": str(repo), **(extra_env or {})}
    env.update({"CEPA_COLOR": "sempre", "COLUMNS": "200"} if screen else {"NO_COLOR": "1"})
    return subprocess.run([sys.executable, str(CEPA_PLAN)] + list(args),
                          capture_output=True, text=True, cwd=str(repo), env=env)


def plain(text):
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def commit(root, name):
    (root / name).write_text(name, encoding="utf-8")
    git(root, "add", name)
    git(root, "commit", "-q", "-m", name)
    return git(root, "rev-parse", "HEAD")


def item(ident, status="pending", evidence=None, why="porque", **extra):
    return {"id": ident, "title": f"item {ident}", "why": why,
            "status": status, "blocked_by": [], "human_pending": None,
            "evidence": evidence, **extra}


def write_queue(root, items):
    d = root / ".claude" / "queues" / "q"
    d.mkdir(parents=True, exist_ok=True)
    plan = {"schema_version": 2, "mode": "single-track", "queue": "q",
            "source": "teste", "items": items}
    (d / "queue.yaml").write_text(yaml.safe_dump(plan, allow_unicode=True),
                                  encoding="utf-8")


def setup(tmp):
    root = Path(tmp) / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main", ".")
    git(root, "config", "user.email", "t@t")
    git(root, "config", "user.name", "t")
    on_main = commit(root, "a.txt")
    git(root, "checkout", "-q", "-b", "feat/x")
    off_cited = commit(root, "b.txt")
    git(root, "checkout", "-q", "-b", "until/run-travado-C1-18", "main")
    commit(root, "c.txt")
    commit(root, "d.txt")
    git(root, "checkout", "-q", "-b", "session/C1-1x", "main")
    commit(root, "e.txt")
    git(root, "checkout", "-q", "-b", "side", "main")
    picked = commit(root, "f.txt")
    git(root, "checkout", "-q", "main")
    commit(root, "g.txt")   # main moves, so the cherry-pick gets another hash
    git(root, "cherry-pick", picked)
    git(root, "branch", "-q", "-D", "side")
    return root, on_main, off_cited, picked


def side_commit(root, branch, name, orphan=False):
    """One commit on a new branch off main (or with no parent), back on main."""
    git(root, "checkout", "-q", *(["--orphan", branch] if orphan else ["-b", branch, "main"]))
    sha = commit(root, name)
    git(root, "checkout", "-q", "-f", "main")
    return sha


def code_checks():
    print("código citado contra o main")
    with tempfile.TemporaryDirectory() as tmp:
        root, on_main, off_cited, picked = setup(tmp)
        check("o cherry-pick do teste gerou outro hash",
              git(root, "log", "--format=%H", "main").find(picked) < 0)
        side_commit(root, "wip/reserva", "h.txt")
        side_commit(root, "feat/y", "i.txt")
        only_head = side_commit(root, "solta", "j.txt")
        side_commit(root, "fix/c9-minusculo", "k.txt")
        full = side_commit(root, "longa", "l.txt")
        glued = side_commit(root, "colada", "m.txt")
        orphan = side_commit(root, "orfa", "n.txt", orphan=True)
        # two commits on a branch, only the second cherry-picked into main
        git(root, "checkout", "-q", "-b", "duas", "main")
        commit(root, "o.txt")
        second = commit(root, "p.txt")
        git(root, "checkout", "-q", "main")
        git(root, "cherry-pick", second)
        write_queue(root, [
            item("C1-17", "done", f"código em {on_main[:7]}; sem merge e sem push"),
            item("C2", "pending", "trabalho na branch feat/x, ainda sem merge"),
            item("C1-18", "pending", "evidência antiga, não cita branch"),
            item("C4", "done", f"código em {off_cited[:7]}"),
            item("C5", "pending", "nada citado; deadbeef1 não é commit daqui"),
            item("C1-1", "pending", None),
            item("C7", "done", f"código {picked[:7]}, trazido por cherry-pick"),
            item("C8", "in_progress", None,
                 claimed_by={"session_id": "s", "branch": "wip/reserva",
                             "started_at": "2026-11-10T00:00:00Z"}),
            item("C19", "pending", None, owner_summary="está na branch feat/y"),
            item("C10", "done", f"commit {only_head[:7]}", head_commit=only_head),
            item("C10b", "done", None, head_commit=only_head),
            item("C11", "pending", f"branch feat/x, commit {off_cited[:7]}"),
            item("C12", "pending", None, human_pending="espera o dono"),
            item("C13", "dropped", "branch feat/x"),
            item("C9", "pending", None),
            item("C14", "pending", f"commit {full}"),
            item("C15", "pending", f"zz{glued[:7]} e {glued[:7]}zz não são hash solto"),
            item("C16", "pending", f"commit {orphan[:7]} sem pai"),
            item("C17", "done", f"commit {second[:7]}, só ele foi ao main"),
        ])
        r = run(root, "status", "q", "--json")
        check("status --json sai 0", r.returncode == 0, r.stderr)
        data = json.loads(r.stdout) if r.returncode == 0 else {"items": []}
        by = {i["id"]: i for i in data["items"]}
        c17 = (by.get("C1-17") or {}).get("codigo") or {}
        check("commit citado já no main: nada fora",
              c17.get("fora") == [] and c17.get("no_main"), c17)
        c2 = (by.get("C2") or {}).get("codigo") or {}
        check("branch citada com commit fora do main",
              any("feat/x" in f and "+1" in f for f in c2.get("fora") or []), c2)
        c18 = (by.get("C1-18") or {}).get("codigo") or {}
        check("branch com o id no nome, não citada, aparece com a contagem",
              any("until/run-travado-C1-18" in f and "+2" in f
                  for f in c18.get("fora") or []), c18)
        c4 = (by.get("C4") or {}).get("codigo") or {}
        check("commit citado fora do main (item done)",
              any(off_cited[:7] in f for f in c4.get("fora") or []), c4)
        check("hex que não é commit é ignorado",
              (by.get("C5") or {}).get("codigo") is None, by.get("C5"))
        c11 = (by.get("C1-1") or {}).get("codigo") or {}
        check("id casa o nome da branch só como palavra inteira",
              not any("C1-18" in f for f in c11.get("fora") or [])
              and not any("C1-1x" in f for f in c11.get("fora") or []), c11)

        c7 = (by.get("C7") or {}).get("codigo") or {}
        check("commit trazido ao main por cherry-pick conta como no main",
              c7.get("fora") == [] and c7.get("no_main") == [picked[:7]], c7)
        fora = lambda i: ((by.get(i) or {}).get("codigo") or {}).get("fora")
        check("branch da reserva entra", fora("C8") == ["wip/reserva (+1 commit)"], fora("C8"))
        check("owner_summary é lido", fora("C19") == ["feat/y (+1 commit)"], fora("C19"))
        check("head_commit sozinho é lido", fora("C10b") == [only_head[:12]], fora("C10b"))
        check("o mesmo commit citado curto e em head_commit sai uma vez",
              fora("C10") == [only_head[:7]], fora("C10"))
        check("commit já dentro de branch listada não se repete",
              fora("C11") == ["feat/x (+1 commit)"], fora("C11"))
        check("item descartado não é checado", (by.get("C13") or {}).get("codigo") is None,
              by.get("C13"))
        check("id casa o nome da branch sem diferenciar maiúscula",
              fora("C9") == ["fix/c9-minusculo (+1 commit)"], fora("C9"))
        check("hash de 40 caracteres é lido", fora("C14") == [full[:12]], fora("C14"))
        check("hex colado em letras não é hash", (by.get("C15") or {}).get("codigo") is None,
              by.get("C15"))
        c17 = (by.get("C17") or {}).get("codigo") or {}
        check("só o commit citado conta, não o anterior da branch",
              c17.get("fora") == [] and c17.get("no_main") == [second[:7]], c17)
        check("commit sem pai fora do main ainda é contado", fora("C16") == [orphan[:7]],
              fora("C16"))

        r = run(root, "status", "q")
        out = r.stdout
        check("texto mostra 'código fora do main' no pendente",
              "código fora do main: feat/x (+1 commit)" in out, out)
        check("texto mostra o item done com código fora do main",
              f"código fora do main: {off_cited[:7]}" in out, out)
        check("texto não acusa o C1-17, que está no main",
              "C1-17 — item C1-17\n       código" not in out, out)
        check("plural com mais de um commit",
              "until/run-travado-C1-18 (+2 commits)" in out, out)
        check("pendente com rota humana faz o resumo dizer que os outros esperam",
              "os outros esperam você ou outro item" in out, out)
        show = run(root, "show", "q", "C2").stdout
        check("show mostra o código fora do main",
              "código fora do main: feat/x (+1 commit)" in show, show)
        show = run(root, "status", "q", "C1-17").stdout
        check("status <id> mostra o código no main",
              f"no main: {on_main[:7]}" in show, show)
        screen = plain(run(root, "status", "q", screen=True).stdout)
        check("tela mostra o código fora do main no pendente",
              "código: fora do main: feat/x (+1 commit)" in screen, screen)
        check("tela mostra o código fora do main no item done",
              f"↳ código fora do main: {off_cited[:7]}" in screen, screen)


def stash(root, text):
    """Stash a staged change of a.txt and return the entry's commit."""
    (root / "a.txt").write_text(text, encoding="utf-8")
    git(root, "add", "a.txt")
    git(root, "stash", "push", "-q")
    return git(root, "rev-parse", "stash@{0}")


def held_only_by(root, ref, name):
    """A commit off main whose only holder is `ref`."""
    sha = side_commit(root, "tmp/" + name, name)
    git(root, "update-ref", ref, sha)
    git(root, "branch", "-q", "-D", "tmp/" + name)
    return sha


def orphan_checks():
    print("commit que nada segura")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        root.mkdir()
        git(root, "init", "-q", "-b", "main", ".")
        git(root, "config", "user.email", "t@t")
        git(root, "config", "user.name", "t")
        on_main = commit(root, "a.txt")
        dropped = stash(root, "apagado")
        git(root, "stash", "drop", "-q")
        # a commit that only an older stash reaches: it is the stash's base
        git(root, "checkout", "-q", "--detach")
        under_stash = commit(root, "base.txt")
        stash(root, "em cima da base")
        git(root, "checkout", "-q", "main")
        older = stash(root, "antigo")
        stash(root, "novo")
        check("o stash antigo do teste é o stash@{1}",
              git(root, "rev-parse", "stash@{1}") == older)
        local = side_commit(root, "fica/local", "l.txt")
        remote = held_only_by(root, "refs/remotes/origin/fica", "r.txt")
        tagged = held_only_by(root, "refs/tags/fica", "t.txt")
        wt = Path(tmp) / "wt"
        git(root, "worktree", "add", "-q", "--detach", str(wt), "main")
        in_wt = commit(wt, "w.txt")
        write_queue(root, [
            item("O1", evidence=f"commit {dropped[:7]}"),
            item("O2", "done", f"commit {dropped[:7]}"),
            item("O3", evidence=f"commit {dropped[:7]}, depois {on_main[:7]}"),
            item("O4", evidence=f"commits {dropped[:7]} e {local[:7]}"),
            item("S1", evidence=f"commit {older[:7]}"),
            item("S2", evidence=f"commit {under_stash[:7]}"),
            item("L", evidence=f"commit {local[:7]}"),
            item("R", evidence=f"commit {remote[:7]}"),
            item("T", evidence=f"commit {tagged[:7]}"),
            item("W", evidence=f"commit {in_wt[:7]}"),
        ])
        r = run(root, "status", "q", "--json")
        check("status --json sai 0", r.returncode == 0, r.stderr)
        data = json.loads(r.stdout) if r.returncode == 0 else {"items": []}
        by = {i["id"]: i.get("codigo") or {} for i in data["items"]}
        for ident in ("O1", "O2"):
            c = by.get(ident) or {}
            check(f"{ident}: stash apagado não é código fora do main",
                  c.get("fora") == [] and c.get("orfaos") == [dropped[:7]], c)
        for ident, sha, label in (
                ("S1", older, "stash antigo"), ("S2", under_stash, "base de um stash"),
                ("L", local, "branch local"), ("R", remote, "ref remota"),
                ("T", tagged, "tag"), ("W", in_wt, "HEAD solto de worktree")):
            c = by.get(ident) or {}
            check(f"commit seguro por {label} segue fora do main",
                  c.get("fora") == [sha[:7]] and c.get("orfaos") == [], c)

        out = run(root, "status", "q").stdout
        lines = [x for x in out.splitlines() if "código fora do" in x]
        check("status não traz o órfão na linha de código fora do main",
              lines and not any(dropped[:7] in x for x in lines), out)
        screen = plain(run(root, "status", "q", screen=True).stdout)
        check("tela não traz o órfão", "código" in screen and dropped[:7] not in screen,
              screen)
        show = run(root, "show", "q", "O1").stdout
        check("show diz órfão, sem branch",
              f"código:\n  órfão, sem branch: {dropped[:7]}\n" in show
              and "no main:" not in show, show)
        show = run(root, "show", "q", "O3").stdout
        check("show junta o que está no main e o órfão",
              f"- no main: {on_main[:7]}\n  - órfão, sem branch: {dropped[:7]}\n"
              in show, show)
        show = run(root, "show", "q", "O4").stdout
        check("show junta o que está fora do main e o órfão",
              f"- código fora do main: {local[:7]}\n  - órfão, sem branch: "
              f"{dropped[:7]}\n" in show, show)

        failed_query_checks(tmp, root, [
            ("for-each-ref --contains", "T", tagged),
            ("stash list", "S1", older),
            ("worktree list", "W", in_wt),
        ])

        unborn_worktree(root, Path(tmp) / "unborn")
        trees = git(root, "worktree", "list", "--porcelain")
        check("o worktree sem commit do teste tem HEAD zerado",
              f"HEAD {'0' * 40}" in trees, trees)
        r = run(root, "status", "q", "--json")
        data = json.loads(r.stdout) if r.returncode == 0 else {"items": []}
        c = next((i.get("codigo") or {} for i in data["items"] if i["id"] == "O1"), {})
        check("com worktree sem commit, o stash apagado segue órfão",
              c.get("fora") == [] and c.get("orfaos") == [dropped[:7]], c or r.stderr)


# `git -C <root> <sub> ...`: fails the one query named in CEPA_TEST_FAIL
# (subcommand, then words its arguments must have), else runs the real git.
FAKE_GIT = """#!{python}
import os, sys
args = sys.argv[1:]
rest = list(args)
while rest[:1] == ["-C"]:
    rest = rest[2:]
sub, *words = os.environ["CEPA_TEST_FAIL"].split()
seen = [a.split("=")[0] for a in rest[1:]]
if rest[:1] == [sub] and all(w in seen for w in words):
    open(os.environ["CEPA_TEST_FIRED"], "w").close()
    sys.exit(128)
os.execv({git!r}, ["git", *args])
"""


def failed_query_checks(tmp, root, cases):
    """`cases`: (query to fail, item whose commit only that query shows held, sha)."""
    fake_bin = Path(tmp) / "fake-bin"
    fake_bin.mkdir()
    fake = fake_bin / "git"
    fake.write_text(FAKE_GIT.format(python=sys.executable, git=shutil.which("git")),
                    encoding="utf-8")
    fake.chmod(0o755)
    for n, (query, ident, sha) in enumerate(cases):
        fired = Path(tmp) / f"fired-{n}"
        r = run(root, "status", "q", "--json", fake_bin=fake_bin,
                extra_env={"CEPA_TEST_FAIL": query, "CEPA_TEST_FIRED": str(fired)})
        check(f"o git falso derrubou `{query}`", fired.exists(), r.stderr)
        data = json.loads(r.stdout) if r.returncode == 0 else {"items": []}
        c = next((i.get("codigo") or {} for i in data["items"] if i["id"] == ident), {})
        check(f"`{query}` falhando: o commit segue fora do main, não vira órfão",
              c.get("fora") == [sha[:7]] and c.get("orfaos") == [], c or r.stderr)


def unborn_worktree(root, path):
    """A linked worktree with no commit: `worktree list` gives it a zero HEAD."""
    r = subprocess.run(["git", "-C", str(root), "worktree", "add", "-q", "--orphan",
                        "-b", "unborn", str(path)], capture_output=True, text=True)
    if r.returncode != 0:   # git < 2.42 has no --orphan
        git(root, "worktree", "add", "-q", "--detach", str(path), "main")
        git(path, "symbolic-ref", "HEAD", "refs/heads/unborn")


def fallback_checks():
    print("qual ref é o main")
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        root.mkdir()
        git(root, "init", "-q", "-b", "master", ".")
        git(root, "config", "user.email", "t@t")
        git(root, "config", "user.name", "t")
        commit(root, "a.txt")
        git(root, "checkout", "-q", "-b", "feat/x")
        commit(root, "b.txt")
        git(root, "checkout", "-q", "master")
        write_queue(root, [item("M1", "pending", "branch feat/x")])
        data = json.loads(run(root, "status", "q", "--json").stdout)
        c = data["items"][0]["codigo"] or {}
        check("sem main, usa master", c.get("ref") == "master"
              and c.get("fora") == ["feat/x (+1 commit)"], c)

        clone = Path(tmp) / "clone"
        subprocess.run(["git", "clone", "-q", str(root), str(clone)], check=True)
        git(clone, "checkout", "-q", "--detach")
        git(clone, "branch", "-q", "-D", "master")
        git(clone, "branch", "-q", "feat/x", "origin/feat/x")
        write_queue(clone, [item("M1", "pending", "branch feat/x")])
        data = json.loads(run(clone, "status", "q", "--json").stdout)
        c = data["items"][0]["codigo"] or {}
        check("sem main nem master local, usa origin/HEAD",
              c.get("ref") == "origin/HEAD" and c.get("fora") == ["feat/x (+1 commit)"], c)


def epic_checks():
    print("item sem Epic")
    with tempfile.TemporaryDirectory() as tmp:
        root, _, _, _ = setup(tmp)
        write_queue(root, [
            item("E1"),
            item("OLD", why=f"decisão do dono ({NOT_PRIORITIZED})"),
            item("FLAG", why="motivo escrito à mão", sem_epic=True),
            item("FEITO", "done", why=f"x ({NOT_PRIORITIZED})"),
        ])
        git(root, "add", "-A")
        git(root, "commit", "-q", "-m", "fila")
        r = run(root, "add", "q", "NEW", "--title", "novo", "--no-commit")
        check("add sai 0", r.returncode == 0, r.stderr)
        plan = yaml.safe_load((root / ".claude/queues/q/queue.yaml")
                              .read_text(encoding="utf-8"))
        new = next((i for i in plan["items"] if i["id"] == "NEW"), {})
        check("add grava sem_epic: true", new.get("sem_epic") is True, new)

        r = run(root, "status", "q", "--json")
        data = json.loads(r.stdout) if r.returncode == 0 else {}
        check("prontos conta os sem Epic (a run pega os quatro)",
              data.get("prontos") == 4, data.get("prontos"))
        check("sem_epic lista os pendentes: pelo flag, pela frase do add, e não o done",
              sorted(data.get("sem_epic") or []) == ["FLAG", "NEW", "OLD"],
              data.get("sem_epic"))
        by = {i["id"]: i for i in data.get("items", [])}
        check("item marca sem_epic no JSON",
              by.get("NEW", {}).get("sem_epic") is True
              and by.get("E1", {}).get("sem_epic") is False, by)
        check("item sem Epic sai como pronto e pegável",
              by.get("NEW", {}).get("pronto") is True
              and by.get("NEW", {}).get("pegavel") is True
              and by.get("E1", {}).get("pronto") is True, by)

        out = run(root, "status", "q").stdout
        check("uma linha de prontos: conta os quatro e quantos são sem Epic",
              "  4 de 4 pendentes prontos, 3 deles sem Epic\n" in out
              and "à parte" not in out, out)
        check("a lista não repete o aviso de sem Epic por item",
              "entrou por cepa" not in out, out)
        check("a lista diz 'pronto' uma vez por item, com (sem Epic) nos três",
              out.count("pronto: o próximo cepa run pega\n") == 1
              and out.count("pronto: o próximo cepa run pega (sem Epic)") == 3
              and "pegável" not in out, out)
        screen = plain(run(root, "status", "q", screen=True).stdout)
        check("tela: uma linha 'pronto' por item, sem o aviso sem Epic repetido",
              screen.count("↳ pronto: o próximo cepa run pega") == 4
              and screen.count("(sem Epic)") == 3
              and "↳ sem Epic" not in screen and "↳ pegável" not in screen, screen)
        show = run(root, "show", "q", "NEW").stdout
        detail = run(root, "status", "q", "NEW").stdout
        check("status <id> traz a linha sem Epic",
              "sem Epic:\n  entrou por cepa queue add, as decisões de domínio" in detail, detail)
        check("show do item sem Epic diz pronto (sem Epic) e traz a seção",
              "pronto: o próximo cepa run pega (sem Epic)" in show
              and "sem Epic:\n  entrou por cepa queue add" in show, show)


code_checks()
orphan_checks()
fallback_checks()
epic_checks()
print(f"\n{len(FAILURES)} falha(s)" if FAILURES else "\ntudo verde")
sys.exit(1 if FAILURES else 0)
