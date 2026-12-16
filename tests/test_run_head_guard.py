#!/usr/bin/env python3
"""Tests of `common/hooks/run-head-guard.py`.

Why (BACKLOG "O `proof-reviewer` tira a worktree do run da branch"): a proof
agent ran `git checkout b3ea758e -- 2>/dev/null` in the run's worktree. With
nothing after `--` that is not a file restore, it detaches HEAD; the next commits
stayed outside `until/<run>` and the run stopped with `branch-mudou`. The hook
denies any command that moves HEAD when its effective directory is a worktree on
an `until/` branch, for every agent (proof reviewers included), and lets pass
what keeps HEAD where it is (`git checkout <ref> -- <file>`), the throwaway
detached trees, and going back to the branch.

The repos are real temp git repos and the hook runs as a subprocess.
Run with `python3 tests/test_run_head_guard.py`.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "run-head-guard.py"
PLUGIN = REPO / "common" / ".claude-plugin" / "plugin.json"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def git(cwd, *args):
    return subprocess.run(
        ["git", "-C", str(cwd), "-c", "user.email=t@t", "-c", "user.name=t",
         "-c", "commit.gpgsign=false", *args],
        capture_output=True, text=True, check=True).stdout.strip()


def make_world(tmp):
    """A repo with `main` (2 commits, a file), a run worktree on `until/x` (one
    more commit), a detached throwaway tree and a remote-only branch."""
    tmp = Path(tmp)
    origin = tmp / "origin"
    origin.mkdir()
    git(origin, "init", "-q", "-b", "main")
    (origin / "f.txt").write_text("one\n")
    git(origin, "add", "-A")
    git(origin, "commit", "-q", "-m", "c1")
    git(origin, "branch", "feature")
    clone = tmp / "clone"
    subprocess.run(["git", "clone", "-q", str(origin), str(clone)], check=True)
    (clone / "f.txt").write_text("two\n")
    git(clone, "commit", "-qam", "c2")
    base = git(clone, "rev-parse", "HEAD")
    run_tree = tmp / "run-tree"
    git(clone, "worktree", "add", "-q", "-b", "until/x", str(run_tree))
    (run_tree / "g.txt").write_text("g\n")
    git(run_tree, "add", "-A")
    git(run_tree, "commit", "-q", "-m", "c3")
    proof = tmp / "proof-1"
    git(clone, "worktree", "add", "-q", "--detach", str(proof), base)
    plain = tmp / "plain"
    plain.mkdir()
    return {"clone": clone, "run": run_tree, "proof": proof, "base": base,
            "plain": plain, "missing": tmp / "nope"}


def run_hook(command, cwd, in_run=True, agent_type=None, raw=None):
    env = dict(os.environ)
    env.pop("CEPA_RUN", None)
    env.pop("CEPA_UNTIL_RUN", None)
    if in_run:
        env["CEPA_RUN"] = "1"
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "cwd": str(cwd)}
    if agent_type is not None:
        payload["agent_type"] = agent_type
    return subprocess.run([sys.executable, str(HOOK)],
                          input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, env=env)


def denied(command, cwd, **kw):
    return run_hook(command, cwd, **kw).returncode == 2


def test_denies_what_moves_head(w):
    run, base = w["run"], w["base"]
    for cmd in (f"git checkout {base} -- 2>/dev/null",
                "git checkout b3ea758e -- 2>/dev/null",
                f"git checkout {base}",
                f"git checkout {base} --",
                "git checkout main",
                "git checkout -b other",
                "git checkout -B other main",
                "git checkout --orphan other",
                "git checkout --detach",
                "git checkout -d",
                "git checkout -d until/x",
                f"git checkout -d {base}",
                f"git checkout --detach {base}",
                "git checkout -",
                "git checkout feature",
                "git switch main",
                "git switch -c other",
                "git switch --detach main",
                "git switch -",
                f"git checkout {base} 2>&1 | tail -1",
                f"git -C {run} checkout {base} --",
                f"env GIT_PAGER=cat git checkout {base} --",
                f"command git checkout {base}",
                f"FOO=1 git checkout {base}",
                f'bash -c "git checkout {base} --"',
                f"sh -c 'cd {run} && git checkout {base}'",
                "git checkout $REF",
                "git checkout $(git rev-parse HEAD~1) --",
                f"echo ok; git checkout {base} --"):
        check(f"nega `{cmd}`", denied(cmd, run))
    check("o incidente literal seguido de cd na árvore descartável nega",
          denied(f"git checkout {base} -- 2>/dev/null; cd {w['proof']} && "
                 f"git checkout main", run))
    check("de fora, `git -C <run> checkout <ref>` nega",
          denied(f"git -C {run} checkout {base}", w["plain"]))
    check("de fora, `cd <run> && git checkout <ref> --` nega",
          denied(f"cd {run} && git checkout {base} --", w["plain"]))
    check("`bash -c \"cd <run> && ...\"` de fora também nega",
          denied(f'bash -c "cd {run} && git checkout {base} --"', w["plain"]))
    p = run_hook(f"git checkout {base} -- 2>/dev/null", run)
    check("a mensagem está em pt-BR, diz o que foi barrado e as duas saídas",
          "BLOQUEADO" in p.stderr and "FORA" in p.stderr
          and "git checkout <ref> -- <arquivo>" in p.stderr
          and "git -C /tmp/proof-" in p.stderr
          and f"git checkout {base} --" in p.stderr, p.stderr[:600])
    p = run_hook("git checkout $REF", run)
    check("com `$` a mensagem manda escrever `git checkout <ref> -- <arquivo>`",
          "$" in p.stderr and "git checkout <ref> -- <arquivo>" in p.stderr,
          p.stderr[:400])


def test_allows_what_keeps_head(w):
    run, base = w["run"], w["base"]
    for cmd in (f"git checkout {base} -- f.txt",
                f"git checkout {base} -- f.txt g.txt 2>/dev/null",
                "git checkout -- f.txt",
                "git checkout -- .",
                f"git checkout {base} f.txt",
                "git checkout f.txt",
                "git checkout g.txt 2>&1",
                "git checkout -p",
                f"git checkout -p {base}",
                f"git checkout --patch {base}",
                "git checkout --",
                "git checkout -p f.txt",
                f"git checkout -p {base} -- f.txt",
                "git checkout until/x",
                "git switch until/x",
                "git checkout HEAD",
                "git checkout HEAD -- f.txt",
                "git status",
                "git log --oneline -3",
                f"git commit -m 'git checkout {base} --'",
                f'echo "git checkout {base} --"',
                f"grep -n 'git checkout main' docs/x.md",
                f"cat <<'EOF'\ngit checkout {base} --\nEOF",
                f"cat <<'EOF' > notes.txt\ngit switch main\nEOF",
                f'bash -c "git checkout {base} -- f.txt"',
                f"bash -c \"echo 'git checkout {base} --'\"",
                "git branch -f other main",
                "git checkout $(git rev-parse HEAD~1) -- f.txt"):
        check(f"deixa passar `{cmd[:60]}`", not denied(cmd, run))


def test_directory_decides(w):
    base = w["base"]
    for cmd in (f"git checkout {base}",
                f"git checkout {base} --",
                "git checkout main",
                "git checkout -b other"):
        check(f"árvore descartável (HEAD solto) passa `{cmd}`",
              not denied(cmd, w["proof"]))
    check("de dentro da árvore descartável, `git checkout main` volta à branch",
          not denied("git checkout main", w["proof"]))
    check("o clone principal (branch main) passa",
          not denied(f"git checkout {base}", w["clone"]))
    check("`cd <descartável> && git checkout <ref>` passa",
          not denied(f"cd {w['proof']} && git checkout {base}", w["run"]))
    check("`git -C <descartável> checkout <ref>` passa",
          not denied(f"git -C {w['proof']} checkout {base}", w["run"]))
    check("`git -C /tmp/proof-... checkout` que não existe passa",
          not denied(f"git -C {w['missing']} checkout {base}", w["run"]))
    check("diretório que não existe passa",
          not denied(f"git checkout {base}", w["missing"]))
    check("diretório que não é git passa",
          not denied(f"git checkout {base}", w["plain"]))
    check("`cd` para fora do run e depois checkout passa",
          not denied(f"cd {w['plain']} && git checkout {base}", w["run"]))
    check("subdiretório da worktree do run vale como a worktree",
          denied(f"git checkout {base}", _subdir(w["run"])))


def test_review_gaps(w):
    run, proof, miss = w["run"], w["proof"], w["missing"]
    for cmd in ("cd /tmp && cd - && git checkout feature",
                "cd - && git checkout feature",
                "cd /tmp/nonexist; git checkout feature",
                "cd /tmp/nonexist || git checkout feature",
                "cd $WHERE && git checkout feature",
                "(git checkout feature)",
                "(cd /tmp && ls); git checkout feature",
                "(cd /tmp); git checkout feature",
                "cd /tmp/nonexist && ls; git checkout feature",
                "git checkout --track origin/foo",
                "git checkout -t origin/foo"):
        check(f"nega `{cmd}`", denied(cmd, run))
    for cmd in (f"(cd {proof} && git checkout feature)",
                f"cd {proof} && git checkout feature",
                f"git -C {proof} checkout feature",
                f"cd {miss} && git checkout feature",
                f"git worktree add --detach {miss} HEAD && cd {miss} && "
                "git checkout feature",
                "git checkout HEAD --",
                "git checkout until/x --"):
        check(f"deixa passar `{cmd[:70]}`", not denied(cmd, run))


def test_l4_comments_continuations_timeout_and_dash_c(w):
    """Proof l4: forms of the incident the hook used to let through."""
    run, base, plain = w["run"], w["base"], w["plain"]
    for cmd in (f"git checkout {base} -- # comment",
                f"git checkout {base} -- # don't care",
                "git checkout feature # it's",
                f"# it's a note (really); ok\ngit checkout {base} --",
                f"# don't\ngit checkout feature",
                f"git checkout {base} -- \\\n2>/dev/null",
                f"git checkout {base} \\\n--",
                f"timeout 10 git checkout {base} --",
                "timeout -k 5 10s git checkout feature",
                "timeout --foreground 10 git checkout feature",
                'git -C "$PWD" checkout feature',
                "git -C . checkout feature"):
        check(f"l4 nega `{cmd!r}`", denied(cmd, run))
    check("l4 nega `git -C $PWD` de dentro do run (sem aspas)",
          denied("git -C $PWD checkout feature", run))
    for cmd in (f"git checkout {base} -- 'file#1.txt'",
                f"git checkout {base} -- file#1.txt",
                'git commit -m "# git checkout feature"',
                "# git checkout feature",
                "echo ok # git checkout feature",
                "cat <<'EOF'\n# git checkout feature\nEOF",
                "cat <<'EOF'\nfoo \\\ngit checkout feature\nEOF",
                f"git checkout {base} -- \\\na.txt",
                f"git -C {w['proof']} checkout feature"):
        check(f"l4 deixa passar `{cmd!r}`", not denied(cmd, run))


def _subdir(tree):
    d = tree / "sub"
    d.mkdir(exist_ok=True)
    return d


def test_every_agent_and_only_in_a_run(w):
    run, base = w["run"], w["base"]
    for agent in ("proof-reviewer", "common:proof-reviewer",
                  "ui-proof-reviewer", "common:ui-proof-reviewer",
                  "pair-dev", None):
        check(f"agent_type {agent!r} também é barrado",
              denied(f"git checkout {base} --", run, agent_type=agent))
    check("fora de um run nada é barrado",
          not denied(f"git checkout {base} --", run, in_run=False))
    p = subprocess.run([sys.executable, str(HOOK)], capture_output=True, text=True,
                       input=json.dumps({"tool_name": "Bash", "cwd": str(run),
                                         "tool_input": {"command":
                                                        f"git checkout {base}"}}),
                       env={**{k: v for k, v in os.environ.items()
                               if k not in ("CEPA_RUN", "CEPA_UNTIL_RUN")},
                            "CEPA_UNTIL_RUN": "1"})
    check("o nome antigo da variável (CEPA_UNTIL_RUN) também vale",
          p.returncode == 2, p.stderr[:200])


def test_fail_open(w):
    run = w["run"]
    check("payload que não é JSON passa",
          run_hook("", run, raw="{nao json").returncode == 0)
    check("payload vazio passa", run_hook("", run, raw="").returncode == 0)
    p = run_hook("", run, raw=json.dumps({"tool_name": "Edit", "cwd": str(run),
                                          "tool_input": {"command": "git checkout x"}}))
    check("tool que não é Bash passa", p.returncode == 0)
    p = run_hook("", run, raw=json.dumps({"tool_name": "Bash", "cwd": str(run),
                                          "tool_input": {"command": ["git"]}}))
    check("comando que não é texto passa", p.returncode == 0, p.stderr)
    p = run_hook("", run, raw=json.dumps({"tool_name": "Bash",
                                          "tool_input": None}))
    check("tool_input nulo passa", p.returncode == 0, p.stderr)
    check("aspas desbalanceadas passam", not denied("git checkout 'abc --", run))


def test_registered_next_to_no_worktree_in_run():
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    names = [h["command"] for m in plugin["hooks"]["PreToolUse"]
             if m.get("matcher") == "Bash" for h in m["hooks"]]
    check("registrado no PreToolUse Bash do common",
          any("run-head-guard.py" in c for c in names), names)
    check("fica logo depois do no-worktree-in-run",
          any("no-worktree-in-run.py" in a and "run-head-guard.py" in b
              for a, b in zip(names, names[1:])), names)


def main():
    with tempfile.TemporaryDirectory() as tmp:
        w = make_world(tmp)
        for fn in (test_denies_what_moves_head, test_allows_what_keeps_head,
                   test_directory_decides, test_review_gaps,
                   test_l4_comments_continuations_timeout_and_dash_c,
                   test_every_agent_and_only_in_a_run,
                   test_fail_open):
            print(fn.__name__)
            fn(w)
    print("test_registered_next_to_no_worktree_in_run")
    test_registered_next_to_no_worktree_in_run()
    print(f"\n{len(FAILURES)} falha(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
