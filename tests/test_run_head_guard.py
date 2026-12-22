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


def short(rev):
    """At least 7 chars and one letter: all digits glued to `>` is an fd."""
    letter = next(i for i, c in enumerate(rev, 1) if c.isalpha())
    return rev[:max(7, letter)]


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
    git(clone, "tag", "main2")
    git(clone, "worktree", "add", "-q", "-b", "until/x", str(run_tree))
    (run_tree / "g.txt").write_text("g\n")
    git(run_tree, "add", "-A")
    git(run_tree, "commit", "-q", "-m", "c3")
    # a second remote without `feature`: the remote-only branch is in ONE of two
    other = tmp / "other"
    other.mkdir()
    git(other, "init", "-q", "-b", "main")
    git(clone, "remote", "add", "other", str(other))
    proof = tmp / "proof-1"
    git(clone, "worktree", "add", "-q", "--detach", str(proof), base)
    plain = tmp / "plain"
    plain.mkdir()
    return {"clone": clone, "run": run_tree, "proof": proof, "base": base,
            "plain": plain, "missing": tmp / "nope"}


def run_hook(command, cwd, in_run=True, agent_type=None, raw=None, extra_env=None,
             proc_cwd=None):
    env = dict(os.environ)
    env.pop("CEPA_RUN", None)
    env.pop("CEPA_UNTIL_RUN", None)
    if in_run:
        env["CEPA_RUN"] = "1"
    env.update(extra_env or {})
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "cwd": str(cwd)}
    if agent_type is not None:
        payload["agent_type"] = agent_type
    return subprocess.run([sys.executable, str(HOOK)],
                          input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, env=env, cwd=proc_cwd,
                          timeout=60)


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


def test_proof_gaps_verdicts(w):
    """Each form of checkout/switch the guard reads, with the one option that
    decides it (proof gaps G1-G15)."""
    run, base = w["run"], w["base"]
    for cmd in ("git checkout --orphan=foo",
                "git checkout --track=direct origin/foo",
                f"git checkout --conflict diff3 {base}",
                "git checkout until/x x --",
                "git switch --detach",
                "git switch -d",
                "git switch -C until/x",
                "git switch -- main",
                f"/usr/bin/git checkout {base} --",
                f"git checkout {base} -- 2> /dev/null",
                f"git checkout {base} -- >/dev/null",
                f"git checkout {base} -- >> /dev/null",
                f"git checkout {base} -- &>/dev/null",
                f"git checkout {base} -- </dev/null",
                "git checkout 2>/dev/null main",
                "git checkout >1 main",
                "git checkout main>/dev/null",
                "git checkout main</dev/null",
                "git checkout main<<<x",
                f"git checkout {short(base)}>/dev/null",
                f"git checkout {base} -->/dev/null",
                "git checkout main2>/dev/null",
                f">/dev/null; git checkout {base} --",
                # the digits are the redirect's when a word starts there
                *(f"{before}2>/dev/null git checkout feature"
                  for before in ("", " ", "ls;", "ls&", "ls&&", "ls|", "ls\n",
                                 "ls &&\t")),
                "(2>/dev/null git checkout feature)",
                "case x in x)2>/dev/null git checkout feature;; esac",
                "git checkout; git checkout main",
                "git --no-pager checkout feature"):
        check(f"nega `{cmd}`", denied(cmd, run))
    for cmd in ("git checkout @ --",
                "git checkout @",
                "git switch -q until/x",
                "git switch --quiet until/x",
                "git switch -- until/x",
                "git switch --discard-changes until/x",
                "git switch",
                "git switch --help",
                "git checkout HEAD:f.txt",
                "git checkout --pathspec-from-file list.txt main",
                "git checkout main --pathspec-from-file=list.txt",
                "git checkout f.txt>/dev/null",
                "git checkout 'a>b'",
                "echo checkout main",
                "echo switch main"):
        check(f"deixa passar `{cmd}`", not denied(cmd, run))
    check("GIT_DIR do ambiente não troca a worktree que o hook lê",
          denied(f"git checkout {base}", run,
                 extra_env={"GIT_DIR": str(w["clone"] / ".git")}))


def test_proof_gaps_separators_and_cd(w):
    """What follows `--` through a separator, and where a `cd` leads (G16-G27)."""
    run, base, plain, miss = w["run"], w["base"], w["plain"], w["missing"]
    for cmd in (f"git checkout {base} -- | cat",
                f"git checkout {base} -- & echo hi",
                f"git checkout {base} --\necho hi",
                f"echo $(date); git checkout {base} --",
                f"true || cd {plain}; git checkout feature",
                "cd ../run-tree && git checkout feature",
                "cd -P . && git checkout feature",
                "cd `pwd` && git checkout feature",
                "(cd /tmp) && git checkout feature",
                f"cd {miss}; ls && git checkout feature",
                "cd /tmp && (cd /) && cd - && git checkout feature",
                f"cd {miss}; cd {plain} && cd - && git checkout feature",
                "if true; then git checkout feature; fi",
                "{ git checkout feature; }"):
        check(f"nega `{cmd!r}`", denied(cmd, run))
    home = {"HOME": str(run)}
    check("de fora, `cd` relativo para o run nega",
          denied("cd ../run-tree && git checkout feature", plain))
    for sep in (";", "\n", " ||", " &&"):
        check(f"de fora, `cd <run>{sep!r} git checkout` nega",
              denied(f"cd {run}{sep} git checkout feature", plain))
    for opt in ("--", "-L", "-P"):
        check(f"de fora, `cd {opt} <run>` nega",
              denied(f"cd {opt} {run} && git checkout feature", plain))
    check("de fora, `cd <run> && bash -c` começa no run",
          denied(f"cd {run} && bash -c 'git checkout feature'", plain))
    check("de fora, `cd` sem argumento vai para o HOME",
          denied("cd && git checkout feature", plain, extra_env=home))
    check("de fora, `cd ~/x` expande o HOME",
          denied("cd ~/../run-tree && git checkout feature", plain, extra_env=home))
    for cmd in ("cd /tmp && cd / && cd - && git checkout feature",
                f"cd {plain}; git checkout feature",
                f"ls; cd {plain}; git checkout feature",
                f"cd {miss} && ls && git checkout feature",
                f"cd {miss} && cd {plain} && cd - && git checkout feature",
                f"cd {miss}; cd ../plain; git checkout feature",
                f"cd {miss} && (git checkout feature)"):
        check(f"deixa passar `{cmd[:70]}`", not denied(cmd, run))
    check("de fora, `cd <run> && cd -;` volta para fora",
          not denied(f"cd {run} && cd -; git checkout feature", plain))


def test_proof_gaps_preprocessing(w):
    """Comments, quotes and heredocs before the checkout (G28-G31). The
    apostrophe of `# don't` is the probe: a comment that is not cut opens a
    quote and hides the command."""
    run, base = w["run"], w["base"]
    tail = f"git checkout {base} -- # don't"
    for cmd in (f"echo a#b; git checkout {base} --",
                "ls;# don't\ngit checkout feature",
                "ls &# don't\ngit checkout feature",
                "ls |# don't\ngit checkout feature",
                "(# don't\ngit checkout feature)",
                "(ls)# don't\ngit checkout feature",
                "ls\t# don't\ngit checkout feature",
                "ls\n# don't\ngit checkout feature",
                f"echo 'a'; {tail}",
                f'echo "a"; {tail}',
                f"echo \\' ; {tail}",
                "echo ' # x'; git checkout feature",
                "git checkout \\-b x",
                "cat <<END-OF.FILE\nx\nEND-OF.FILE\ngit checkout feature",
                "cat <<EOF\nx\nEOF\necho a\ngit checkout feature",
                f"git checkout {base} -- <<EOF\nx\nEOF",
                f"git checkout {base} -- <<< x",
                'echo "# x"; git checkout feature',
                'echo "a\\" # b"; git checkout feature',
                "cat <<EOF\nx\nEOF\ngit checkout feature",
                f"cat <<'EOF'\nit's\nEOF\n{tail}",
                f'cat <<"EOF"\nit\'s\nEOF\n{tail}',
                f"cat <<-EOF\n\tit's\n\tEOF\n{tail}",
                f"cat << EOF\nit's\nEOF\n{tail}",
                f"cat <<A <<B\nit's\nA\nit's\nB\n{tail}",
                f"cat <<EOF && git checkout {base} --\nx\nEOF",
                f"cat <<<EOF\n{tail}",
                "cat <<<EOF\ngit checkout feature"):
        check(f"nega `{cmd!r}`", denied(cmd, run))
    for cmd in ("cat <<EOF\ngit checkout feature",
                "cat <<EOF\n\tEOF\ngit checkout feature\nEOF",
                "cat <<A <<B\nA\ngit checkout feature\nB"):
        check(f"deixa passar (e não trava) `{cmd!r}`", not denied(cmd, run))


def test_backslash_heredoc_is_a_heredoc(w):
    """`<<\\EOF` is a quoted delimiter: the line after the body is a command."""
    run = w["run"]
    for head in ("cat <<-\\EOF\n\tx\n\tEOF", "cat <<\\EOF\nx \\\nEOF",
                 "cat <<\\EOF\n<<Z\nEOF", "# <<Z", "# don't"):
        cmd = f"{head}\ngit checkout feature"
        check(f"nega `{cmd!r}`", denied(cmd, run))
    for head in ("cat <<\\EOF", "cat <<-\\EOF"):
        cmd = f"{head}\ngit checkout feature\nEOF"
        check(f"deixa passar `{cmd!r}`", not denied(cmd, run))


def test_unclosed_backslash_heredoc_is_not_a_heredoc(w):
    """A `<<\\E` that no line closes drops nothing."""
    run = w["run"]
    for head in ("echo ${a:-<<\\E}", "cat <<\\E+", "cat <<\\E+\nx\nE+",
                 "cat <<\\A <<B\nx\nB"):
        cmd = f"{head}\ngit checkout feature"
        check(f"nega `{cmd!r}`", denied(cmd, run))
    for cmd in ("cat <<\\A <<B\ngit checkout feature\nB",
                "cat <<B <<\\A\ngit checkout feature\nB\nls",
                "cat <<E\ngit checkout feature"):
        check(f"deixa passar `{cmd!r}`", not denied(cmd, run))


def test_arithmetic_shift_is_not_a_heredoc(w):
    """`<<` inside `((...))` is a shift: the next line is still a command."""
    run = w["run"]
    for head in ("echo $((1<<2))", "((n<<=1))", "((x = y << z))",
                 "echo $(( ((1)) << 2 ))"):
        cmd = f"{head}\ngit checkout feature"
        check(f"nega `{cmd!r}`", denied(cmd, run))
    for head in ("echo $((1<<2))", "((cat) )"):
        cmd = f"{head}\ncat <<EOF\ngit checkout feature\nEOF"
        check(f"heredoc depois continua heredoc `{cmd!r}`", not denied(cmd, run))
    # a body left unread would open a quote and keep the comment after it
    cmd = "echo $((1<<2))\ncat <<EOF\nit's\nEOF\ngit checkout feature -- # don't"
    check(f"nega `{cmd!r}`", denied(cmd, run))


def test_proof_gaps_wrappers_and_shells(w):
    """Wrappers in front of git, `-C` behind them, `bash -c` (G32-G35)."""
    run, base, plain, proof = w["run"], w["base"], w["plain"], w["proof"]
    for cmd in ("timeout -s KILL 5 git checkout feature",
                "timeout --signal KILL 5 git checkout feature",
                "timeout --kill-after 5 10 git checkout feature",
                "time git checkout feature",
                "nohup git checkout feature",
                "exec git checkout feature",
                "sudo git checkout feature",
                "git -C ${PWD} checkout feature",
                "bash --norc -c 'git checkout feature'",
                "/bin/bash -c 'git checkout feature'",
                "bash -c; git checkout feature",
                f'bash -c "git checkout {base} -- # x"',
                "bash -c 'cat <<EOF\nx\nEOF\ngit checkout feature'"):
        check(f"nega `{cmd!r}`", denied(cmd, run))
    check("`bash -- -c ...` roda um arquivo, não a string",
          not denied("bash -- -c 'git checkout feature'", run))
    home = {"HOME": str(run)}
    for cmd in (f"/usr/bin/git -C {run} checkout feature",
                f"git -c advice.detachedHead=false -C {run} checkout feature",
                f"git -C{run} checkout feature",
                "git -C ~/../run-tree checkout feature",
                "git -C~/../run-tree checkout feature"):
        check(f"de fora nega `{cmd[:60]}`", denied(cmd, plain, extra_env=home))
    for wrap in ("env X=1", "timeout 5", "FOO=1", "command"):
        check(f"de fora, `{wrap} git -C <run> checkout` nega",
              denied(f"{wrap} git -C {run} checkout feature", plain))
        check(f"`{wrap} git -C <descartável> checkout` passa",
              not denied(f"{wrap} git -C {proof} checkout feature", run))


def test_the_message_names_directory_reason_and_branch(w):
    """G36: what the agent reads, and the payload without `cwd`."""
    run = w["run"]
    p = run_hook("git -C ../run-tree checkout feature", w["plain"])
    check("a mensagem traz o diretório do `-C`, o motivo e a branch",
          f"Diretório: {run}" in p.stderr
          and "Motivo: `feature` só existe como branch remota" in p.stderr
          and "`until/x`" in p.stderr, p.stderr[:500])
    raw = json.dumps({"tool_name": "Bash",
                      "tool_input": {"command": "git checkout feature"}})
    check("payload sem `cwd` usa o diretório do processo",
          run_hook("", run, raw=raw, proc_cwd=str(run)).returncode == 2)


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
                                          "tool_input": {"command":
                                                         "git checkout --detach"}}))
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
                   test_proof_gaps_verdicts, test_proof_gaps_separators_and_cd,
                   test_proof_gaps_preprocessing,
                   test_backslash_heredoc_is_a_heredoc,
                   test_unclosed_backslash_heredoc_is_not_a_heredoc,
                   test_arithmetic_shift_is_not_a_heredoc,
                   test_proof_gaps_wrappers_and_shells,
                   test_the_message_names_directory_reason_and_branch,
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
