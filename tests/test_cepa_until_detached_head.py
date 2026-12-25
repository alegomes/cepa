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
import os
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
import test_cepa_until_hook_reinstall as hr  # noqa: E402

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")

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
        check("...e que eles não entram no resumo nem na proposta",
              f"outside `{branch}`; they are not in the run's summary or in the "
              "landing proposal" in end["detalhe"], end["detalhe"])
        check("o 2º item não rodou", [v["id"] for v in branches_seen(root)] == ["a1"],
              str(branches_seen(root)))
        tip = git(root, "rev-parse", branch)
        check("o resumo conta os commits da BRANCH (2), não os do HEAD solto (3)",
              "(2 commit(s))" in p.stdout, p.stdout[-900:])
        acao = next(x for x in state(root)["acoes"] if x["id"] == "aterrissar")
        check("o sha da ação é o da branch", acao["sha"] == tip != outside,
              f"{acao['sha']} tip={tip} head={outside}")


def test_detached_behind_the_branch_has_nothing_outside_to_count():
    """HEAD detached at an ancestor of the branch: the run stops, and the detail
    does not speak of commits outside the branch, because there are none."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, HEADER + (
            "commit('a1')\n"
            "sh('checkout', '-q', '--detach', 'HEAD~1')\n"
            "marca(ident, status='done', evidence='ok')\n"))
        run_until(root, binv, plan_of(root), ["--for", "2h", "--verify", VERIFY])
        end = [e for e in ledger_of(root) if e["evento"] == "run_end"][0]
        check("para com branch-mudou sem falar de commit fora da branch",
              end["motivo"] == "branch-mudou"
              and "sit on that HEAD" not in end["detalhe"], str(end))


def test_run_whose_branch_was_deleted_falls_back_to_the_head():
    """The agent detached HEAD and deleted the run branch: there is no branch to
    read, so the proposal keeps the only commit known, the worktree's HEAD."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, HEADER + (
            "branch = subprocess.check_output(['git', 'symbolic-ref', '--short', "
            "'HEAD'], text=True).strip()\n"
            "commit('a1')\n"
            "sh('branch', branch + '-lado')\n"
            "sh('checkout', '-q', '--detach')\n"
            "sh('branch', '-D', branch)\n"
            "marca(ident, status='done', evidence='ok')\n"))
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY],
                         extra_env={"COLUMNS": "120"})
        start = start_of(root)
        check("a branch lateral é contada a partir da base do run",
              "1 kept apart, off the run branch" in ANSI.sub("", p.stdout),
              p.stdout[-1500:])
        ends = [e for e in ledger_of(root) if e["evento"] == "run_end"]
        check("o run fecha com branch-mudou, sem estourar",
              [e["motivo"] for e in ends] == ["branch-mudou"]
              and "Traceback" not in p.stdout + p.stderr,
              str(ends) + p.stdout[-800:] + p.stderr[-800:])
        acao = next((x for x in state(root)["acoes"] if x["id"] == "aterrissar"), {})
        check("a proposta guarda o sha do HEAD solto",
              acao.get("sha") == git(start["arvore"], "rev-parse", "HEAD"), str(acao))


def test_reattach_without_the_branch_does_nothing():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root, tree, tip, head = _descendant_head(tmp)
        git(root, "branch", "-D", "until/t")
        check("branch apagada: devolve None, sem estourar",
              mod.reattach_run_branch(tree, "until/t") is None)
        check("...e não recria a branch", not git(root, "branch", "--list", "until/t"))


# The 1st item commits `a1` on the branch (a decision points at it), puts one
# commit on a side branch `<branch>-lado` on top of it, then detaches at the
# base, makes two commits there and records a second decision on THAT commit.
DIVERGES_WITH_DECISIONS = HEADER + (
    "commit('a1')\n"
    "sha_branch = subprocess.check_output(['git', 'rev-parse', 'HEAD'], "
    "text=True).strip()\n"
    "branch = subprocess.check_output(['git', 'symbolic-ref', '--short', 'HEAD'], "
    "text=True).strip()\n"
    "sh('checkout', '-q', '--detach')\n"
    "commit('lado')\n"
    "sh('branch', branch + '-lado')\n"
    "sh('checkout', '-q', branch)\n"
    "sh('checkout', '-q', '--detach', 'HEAD~1')\n"
    "commit('fora1')\n"
    "commit('fora2')\n"
    "sha_fora = subprocess.check_output(['git', 'rev-parse', 'HEAD'], "
    "text=True).strip()\n"
    "marca(ident, status='done', evidence='ok', decisions=[\n"
    "    {'texto': 'escolha da branch', 'commit': sha_branch},\n"
    "    {'texto': 'escolha do HEAD solto', 'commit': sha_fora}])\n")


def test_end_of_run_with_head_off_the_branch_reads_the_branch():
    """HEAD detached and diverged (`branch-mudou`): the decision filter and the
    side-branch count read the BRANCH tip, not the worktree's HEAD."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, DIVERGES_WITH_DECISIONS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY],
                         extra_env={"COLUMNS": "120"})
        end = [e for e in ledger_of(root) if e["evento"] == "run_end"][0]
        check("o cenário para com branch-mudou", end["motivo"] == "branch-mudou",
              str(end))
        out = ANSI.sub("", p.stdout)
        check("a decisão cujo commit está na branch é mantida",
              "decided escolha da branch" in out, out[-1500:])
        check("a decisão cujo commit só está no HEAD solto é descartada",
              "escolha do HEAD solto" not in out, out[-1500:])
        check("a contagem da branch lateral parte da ponta da BRANCH (1, não 2)",
              "1 kept apart, off the run branch" in out, out[-1500:])


LATE_DETACHED = hr.LATE.replace(
    "if ident == 'a1':\n    marca(",
    "if ident == 'a2':\n"
    "    subprocess.run(['git', 'checkout', '-q', '--detach', 'HEAD~1'], check=True)\n"
    "    open('fora.txt', 'w').write('x')\n"
    "    subprocess.run(['git', 'add', '-A'], check=True)\n"
    "    subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t',\n"
    "                    'commit', '-qm', 'fora'], check=True)\n"
    "if ident == 'a1':\n    marca(")


def test_hooks_warning_at_the_end_reads_the_branch_not_the_detached_head():
    """a1 changes a hook and the supervisor reinstalls; a2 commits a `bin/` file on
    the branch and detaches HEAD at a1's commit with a commit of its own. The
    end warning lists what the BRANCH changed, and the file that came in after
    the last reinstall is the one `late` finds on the branch."""
    assert LATE_DETACHED != hr.LATE
    with tempfile.TemporaryDirectory() as tmp:
        root, p, env = hr.cepa_run(
            tmp, [item("a1"), item("a2")], "", claude=LATE_DETACHED,
            args=("--verify", hr.VERIFY, "--attempts-per-item", "3",
                  "--max-failures", "1"))
        end = [e for e in ledger_of(root) if e["evento"] == "run_end"][0]
        check("o cenário para com branch-mudou", end["motivo"] == "branch-mudou",
              str(end))
        check("o a1 reinstalou", [e["id"] for e in hr.of_kind(
            root, "hooks_reinstalados")] == ["a1"])
        stays = {f["id"]: f["texto"]
                 for f in hr.state_of(root).get("fica_com_voce", [])}
        t = stays.get("reinstalar-plugin", "")
        check("o aviso lista os dois arquivos que a BRANCH mudou (run_hooks)",
              "changes 2 plugin hook(s)/bin (meuplug/bin/ferramenta, "
              "meuplug/hooks/trava.py)" in t, t)
        check("...e o que chegou depois do último reinstall é o da branch (late)",
              "NOT yet installed, because they came in after the last reinstall: "
              "meuplug/bin/ferramenta" in t
              and "Already installed during the run: meuplug/hooks/trava.py" in t, t)


def test_changed_hooks_takes_the_explicit_tip():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root = hr.with_plugin(build_repo(tmp, [item("a1")]))
        base = git(root, "rev-parse", "HEAD")
        tree = Path(tmp) / "wt"
        git(root, "worktree", "add", "-q", "-b", "until/t", str(tree))
        (tree / "meuplug" / "hooks" / "trava.py").write_text("v2\n")
        git(tree, "add", "-A")
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "h")
        git(tree, "checkout", "-q", "--detach", base)
        check("com a ponta da branch, vê o hook que a branch mudou",
              mod.changed_hooks(tree, base, "refs/heads/until/t")
              == ["meuplug/hooks/trava.py"])
        check("sem ponta, lê o HEAD solto (que está no base): nada mudou",
              mod.changed_hooks(tree, base) == [])


def test_changed_hooks_survives_a_name_that_is_not_utf8():
    # With `-z` git hands the name over raw: a Latin-1 byte must not take the
    # supervisor down. The commit is built in the index: macOS refuses such a
    # name on disk.
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root = hr.with_plugin(build_repo(tmp, [item("a1")]))
        base = git(root, "rev-parse", "HEAD").strip()
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "idx"),
               "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
               "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"}

        def raw(*args, data=b""):
            return subprocess.run(["git", *args], cwd=str(root), env=env,
                                  input=data, capture_output=True,
                                  check=True).stdout.strip()
        blob = raw("hash-object", "-w", "--stdin", data=b"v2\n")
        raw("read-tree", base)
        raw("update-index", "--index-info",
            data=b"100644 " + blob + b"\tmeuplug/hooks/a\xe7.py\n")
        tip = raw("commit-tree", raw("write-tree").decode(), "-p", base,
                  "-m", "h").decode()
        try:
            got = mod.changed_hooks(root, base, tip)
        except UnicodeDecodeError as e:
            got = e
        check("o hook de nome Latin-1 entra na lista, sem exceção",
              isinstance(got, list) and len(got) == 1
              and got[0].startswith("meuplug/hooks/a")
              and got[0].endswith(".py"), repr(got))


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


def _descendant_head(tmp):
    """A run worktree whose HEAD is detached two commits over the branch tip."""
    root, tree, base = _tree_with_branch(tmp)
    for name, detach in (("x", False), ("y", True)):
        if detach:
            git(tree, "checkout", "-q", "--detach")
        (tree / (name + ".txt")).write_text(name)
        git(tree, "add", "-A")
        git(tree, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", name)
    return root, tree, git(root, "rev-parse", "until/t"), git(tree, "rev-parse", "HEAD")


def test_reattach_gives_up_without_changing_anything_when_git_refuses():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root, tree, tip, head = _descendant_head(tmp)
        check("(cenário) a branch está atrás do HEAD solto", tip != head)
        lock = Path(root) / ".git" / "refs" / "heads" / "until" / "t.lock"
        lock.write_text("")
        r = mod.reattach_run_branch(tree, "until/t")
        check("update-ref recusado: devolve None", r is None, str(r))
        check("...a branch continua onde estava",
              git(root, "rev-parse", "until/t") == tip)
        check("...e o HEAD continua solto no mesmo commit",
              git(tree, "rev-parse", "HEAD") == head
              and subprocess.run(["git", "-C", str(tree), "symbolic-ref", "-q",
                                  "HEAD"], capture_output=True).returncode != 0)
        lock.unlink()
        r = mod.reattach_run_branch(tree, "until/t")
        check("(controle) sem o bloqueio ele religa",
              r is not None and r["de"] == tip and r["para"] == head, str(r))


def test_reattach_puts_the_branch_back_when_symbolic_ref_refuses():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        root, tree, tip, head = _descendant_head(tmp)
        gitdir = Path(git(tree, "rev-parse", "--absolute-git-dir"))
        lock = gitdir / "HEAD.lock"
        lock.write_text("")
        r = mod.reattach_run_branch(tree, "until/t")
        check("symbolic-ref recusado: devolve None", r is None, str(r))
        check("...e a branch voltou para onde estava (desfez o update-ref)",
              git(root, "rev-parse", "until/t") == tip,
              f"{git(root, 'rev-parse', 'until/t')} tip={tip} head={head}")
        check("...com o HEAD solto intacto", git(tree, "rev-parse", "HEAD") == head)
        lock.unlink()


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
        check("...e diz quantos commits a mais (1)",
              "ahead of the proposal by 1 commit(s)" in out, out)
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
        check("...e que não dá para avançar",
              "Nothing here can be fast-forwarded" in out, out)


def test_land_with_a_sha_absent_from_the_repository_says_so():
    with tempfile.TemporaryDirectory() as tmp:
        root, run_id, branch, tree, sha, base = _night_state(tmp)
        path = sorted((root / ".claude" / "programs" / "fila" / "until").glob("*.estado.json"))[-1]
        st = json.loads(path.read_text())
        for x in st["acoes"]:
            if x.get("id") == "aterrissar":
                x["sha"] = "0123456789abcdef0123456789abcdef01234567"
        path.write_text(json.dumps(st))
        p = land(root, run_id, "--yes")
        out = p.stdout + p.stderr
        check("sha fora do repositório: recusa (3) dizendo isso",
              p.returncode == 3 and "not in the repository" in out
              and "it was pruned or the state file is wrong" in out
              and "diverged" not in out, out)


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
