#!/usr/bin/env python3
"""cepa run -- a run worktree whose HEAD left the run branch.

Incident (BACKLOG "O `proof-reviewer` tira a worktree do run da branch"): a proof
agent ran `git checkout <commit> --` in the run's worktree, HEAD got detached, the
next commits stayed outside `until/<run>`, the run stopped with `branch-mudou`,
the summary counted the detached HEAD's commits as the branch's, the land action
recorded the detached HEAD's sha, and `land` refused saying something came in after
the run when the branch was BEHIND the proposal.

Pinned here:
  - detached HEAD that descends from the run branch: the supervisor reattaches
    the branch to it (ledger event `branch_religada`), the next item runs on the
    branch and `land --yes` is accepted;
  - detached HEAD that does not descend (or another named branch): the run stops
    with `branch-mudou`, the detail says how many commits sit outside the branch,
    and the summary count and the action's sha are the BRANCH's;
  - `close_empty_branch` does not delete a branch with commits because the
    worktree's HEAD sits at the base;
  - `land` tells AHEAD, BEHIND and DIVERGED apart; BEHIND prints the command that
    advances the branch, and running it literally makes `land` pass.
"""

import json
import re
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import VERIFY, git, plan_of  # noqa: E402
from test_cepa_until_land import land, night, state  # noqa: E402

HEADER = ("import subprocess\n"
          "ident = primeiro_pendente()\n"
          "def sh(*a):\n"
          "    subprocess.run(['git', *a], check=True)\n"
          "def commit(name):\n"
          "    open(name + '.txt', 'w').write('x')\n"
          "    sh('add', '-A')\n"
          "    sh('-c', 'user.email=t@t', '-c', 'user.name=t', 'commit', '-qm', name)\n"
          "with open(os.environ['FAKE_CHAMADAS'] + '.cwd', 'a') as f:\n"
          "    f.write(json.dumps({'id': ident, 'branch': subprocess.run(\n"
          "        ['git', 'symbolic-ref', '-q', '--short', 'HEAD'],\n"
          "        capture_output=True, text=True).stdout.strip()}) + '\\n')\n")

# The 1st item detaches HEAD (the incident) and makes two commits there.
DETACHES = HEADER + (
    "if ident == 'a1':\n"
    "    sh('checkout', '-q', '--detach')\n"
    "    commit('a1')\n"
    "    commit('a1b')\n"
    "else:\n"
    "    commit(ident)\n"
    "marca(ident, status='done', evidence='ok')\n")

# The 1st item makes two commits on the branch, then detaches at the base and
# makes three there: HEAD does not descend from the branch.
DIVERGES = HEADER + (
    "commit('a1')\n"
    "commit('a1b')\n"
    "sh('checkout', '-q', '--detach', 'HEAD~2')\n"
    "commit('fora1')\n"
    "commit('fora2')\n"
    "commit('fora3')\n"
    "marca(ident, status='done', evidence='ok')\n")


def branches_seen(root):
    f = Path(root).parent / "chamadas.jsonl.cwd"
    return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []


def start_of(root):
    return [e for e in ledger_of(root) if e["evento"] == "run_start"][0]


def test_detached_head_descending_from_the_branch_is_reattached():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, DETACHES)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY])
        ev = ledger_of(root)
        start = start_of(root)
        branch, tree = start["branch"], start["arvore"]
        end = [e for e in ev if e["evento"] == "run_end"][0]
        check("o run não para por branch-mudou", end["motivo"] != "branch-mudou",
              str(end))
        re_ = [e for e in ev if e["evento"] == "branch_religada"]
        check("o registro tem branch_religada com de/para/commits",
              len(re_) == 1 and re_[0].get("commits") == 2
              and re_[0].get("de") and re_[0].get("para")
              and re_[0]["de"] != re_[0]["para"], str(re_))
        check("o resumo diz em inglês que religou a branch",
              "reattached" in p.stdout, p.stdout[-800:])
        check("a branch da noite avançou para os 3 commits",
              git(root, "rev-list", "--count", f"{start['base']}..{branch}") == "3",
              p.stdout[-600:])
        check("a worktree volta à branch", git(tree, "symbolic-ref", "-q",
                                               "--short", "HEAD") == branch)
        seen = {v["id"]: v["branch"] for v in branches_seen(root)}
        check("o 2º item rodou e começou na branch",
              seen.get("a2") == branch, str(seen))
        a2 = [e for e in ev if e["evento"] == "item_end" and e["id"] == "a2"]
        check("...e foi entregue", a2 and a2[0]["status"] == "done", str(a2))
        acao = next(x for x in state(root)["acoes"] if x["id"] == "aterrissar")
        check("a ação propõe o sha da branch",
              acao["sha"] == git(root, "rev-parse", branch), str(acao))
        run_id = branch.split("/", 1)[1]
        pl = land(root, run_id, "--yes")
        check("`land --yes` é aceito", pl.returncode == 0, pl.stdout + pl.stderr)
        check("...e os commits do item que destacou estão na main",
              {"a1", "a1b", "a2"} <= set(git(root, "log", "--format=%s").splitlines()),
              git(root, "log", "--format=%s"))


def test_detached_head_that_does_not_descend_stops_with_branch_changed():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, DIVERGES)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY])
        ev = ledger_of(root)
        start = start_of(root)
        branch, tree = start["branch"], start["arvore"]
        end = [e for e in ev if e["evento"] == "run_end"][0]
        outside = git(tree, "rev-parse", "HEAD")
        check("para com branch-mudou", end["motivo"] == "branch-mudou", str(end))
        check("não religa a branch", not [e for e in ev
                                          if e["evento"] == "branch_religada"])
        check("o detalhe diz quantos commits estão fora da branch e o sha",
              "3 commit" in end["detalhe"] and outside[:10] in end["detalhe"],
              end["detalhe"])
        check("o 2º item não rodou", [v["id"] for v in branches_seen(root)] == ["a1"],
              str(branches_seen(root)))
        tip = git(root, "rev-parse", branch)
        check("o resumo conta os commits da BRANCH (2), não os do HEAD solto (3)",
              "(2 commit(s))" in p.stdout, p.stdout[-900:])
        acao = next(x for x in state(root)["acoes"] if x["id"] == "aterrissar")
        check("o sha da ação é o da branch", acao["sha"] == tip != outside,
              f"{acao['sha']} tip={tip} head={outside}")


def _module():
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    from test_cepa_until import CEPA_UNTIL
    loader = SourceFileLoader("cepa_run_mod", str(CEPA_UNTIL))
    mod = module_from_spec(spec_from_loader("cepa_run_mod", loader))
    loader.exec_module(mod)
    return mod


def _tree_with_branch(tmp):
    root = build_repo(tmp, [item("a1")])
    base = git(root, "rev-parse", "HEAD")
    tree = Path(tmp) / "wt"
    git(root, "worktree", "add", "-q", "-b", "until/t", str(tree))
    return root, tree, base


def test_close_empty_branch_keeps_a_branch_with_commits():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root, tree, base = _tree_with_branch(tmp)
        (tree / "x.txt").write_text("x")
        git(tree, "add", "-A")
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x")
        git(tree, "checkout", "-q", "--detach", base)  # HEAD at the base
        closed = mod.close_empty_branch(root, tree, "until/t", base)
        check("HEAD no base mas branch com commit: não fecha", closed is False)
        check("...a branch continua", bool(git(root, "branch", "--list", "until/t")))
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root, tree, base = _tree_with_branch(tmp)
        check("branch de fato vazia continua fechando",
              mod.close_empty_branch(root, tree, "until/t", base) is True)
        check("...e some", not git(root, "branch", "--list", "until/t"))


def _night_state(tmp):
    root = build_repo(tmp, [item("a1")])
    run_id, branch, tree = night(root)
    sha = git(root, "rev-parse", branch)
    base = start_of(root)["base"]
    return root, run_id, branch, tree, sha, base


def test_land_with_the_branch_behind_says_so_and_prints_the_command():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, branch, tree, sha, base = _night_state(tmp)
        git(tree, "checkout", "-q", "--detach")
        git(root, "update-ref", f"refs/heads/{branch}", base)
        before = git(root, "rev-parse", "HEAD")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("recusa (saída 3)", p.returncode == 3, out)
        check("diz que a branch está ATRÁS e quantos commits faltam",
              "behind" in out and "1 commit" in out, out)
        check("...e que nada entrou depois do run",
              "nothing came in after the run" in out.lower(), out)
        check("...e não diz que mudou depois da proposta",
              "changed since" not in out, out)
        cmds = [l.strip() for l in out.splitlines() if "checkout -B" in l]
        check("imprime `git -C <tree> checkout -B <branch> <sha>`",
              cmds == [f"git -C {shlex.quote(tree)} checkout -B "
                       f"{shlex.quote(branch)} {sha}"], out)
        if len(cmds) != 1:
            return
        r = subprocess.run(shlex.split(cmds[0]), capture_output=True, text=True)
        check("o comando impresso, literal, roda", r.returncode == 0,
              r.stdout + r.stderr)
        check("...e deixa a branch na proposta", git(root, "rev-parse", branch) == sha)
        p2 = land(root, run_id, "--yes")
        check("depois dele o land passa", p2.returncode == 0,
              p2.stdout + p2.stderr)
        check("...e a main não tinha mexido antes",
              before != git(root, "rev-parse", "HEAD"))


def test_land_behind_without_the_worktree_prints_branch_f():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, branch, tree, sha, base = _night_state(tmp)
        git(root, "worktree", "remove", "--force", tree)
        git(root, "update-ref", f"refs/heads/{branch}", base)
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        cmds = [l.strip() for l in out.splitlines() if "branch -f" in l]
        check("recusa e imprime `git -C <repo> branch -f <branch> <sha>`",
              p.returncode == 3 and cmds == [
                  f"git -C {shlex.quote(str(root.resolve()))} branch -f "
                  f"{shlex.quote(branch)} {sha}"], out)
        if not cmds:
            return
        r = subprocess.run(shlex.split(cmds[0]), capture_output=True, text=True)
        check("o comando impresso roda", r.returncode == 0, r.stderr)
        # The worktree is gone, so the land that follows still has to find the branch.
        p2 = land(root, run_id, "--yes")
        check("depois dele o land passa", p2.returncode == 0, p2.stdout + p2.stderr)


def test_land_ahead_and_diverged_have_their_own_texts():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, branch, tree, sha, base = _night_state(tmp)
        (Path(tree) / "tarde.txt").write_text("x")
        git(tree, "add", "tarde.txt")
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "tarde")
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("branch À FRENTE: recusa (3) com o texto de sempre",
              p.returncode == 3 and "changed since" in out and "ahead" in out, out)
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, branch, tree, sha, base = _night_state(tmp)
        git(tree, "checkout", "-q", "--detach", base)
        (Path(tree) / "outro.txt").write_text("x")
        git(tree, "add", "outro.txt")
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "outro")
        git(root, "update-ref", f"refs/heads/{branch}", git(tree, "rev-parse", "HEAD"))
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("branch DIVERGIDA: recusa (3) e diz que divergiu",
              p.returncode == 3 and "diverged" in out
              and "behind" not in out and "changed since" not in out, out)


def main():
    print("cepa run -- HEAD fora da branch do run\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"falha(s): {len(FAILURES)}: {', '.join(FAILURES)}")
        return 1
    print("tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
