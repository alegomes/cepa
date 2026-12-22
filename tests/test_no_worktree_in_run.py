#!/usr/bin/env python3
"""Tests of `common/hooks/no-worktree-in-run.py`.

Why (BACKLOG "Agentes fecham item sem rodar os testes do repo inteiro e abrem
worktree própria em /tmp"): the orchestrator of an unattended `cepa run` opened
its own worktrees in /tmp to "prove red" although queue-run.md forbids it. The
run's worktree is the supervisor's; a second one is a tree nobody merges and
nobody removes. The hook denies `git worktree add` (also `git -C x worktree
add`) when CEPA_RUN is set, except for `proof-reviewer` and `ui-proof-reviewer`
(with or without the plugin prefix), whose job is exactly to build a throwaway
tree. Quoted text does not count, outside a run it never fires, and an internal
error fails open like its siblings.

Run with `python3 tests/test_no_worktree_in_run.py`.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "no-worktree-in-run.py"
PLUGIN = REPO / "common" / ".claude-plugin" / "plugin.json"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def run_hook(command, in_run=True, agent_type=None, tool="Bash", raw=None,
             old_name=False):
    env = dict(os.environ)
    env.pop("CEPA_RUN", None)
    env.pop("CEPA_UNTIL_RUN", None)
    if in_run:
        env["CEPA_UNTIL_RUN" if old_name else "CEPA_RUN"] = "1"
    payload = {"tool_name": tool, "tool_input": {"command": command}}
    if agent_type is not None:
        payload["agent_type"] = agent_type
    return subprocess.run([sys.executable, str(HOOK)],
                          input=raw if raw is not None else json.dumps(payload),
                          capture_output=True, text=True, env=env)


def denied(command, **kw):
    return run_hook(command, **kw).returncode == 2


def test_denies_inside_a_run():
    for cmd in ("git worktree add /tmp/proof HEAD",
                "git worktree add -b x /tmp/proof",
                "git -C /some/repo worktree add /tmp/p",
                "git -C /a -C b worktree add /tmp/p",
                "git -c core.x=1 worktree add /tmp/p",
                "cd /x && git worktree add /tmp/p",
                "echo ok; git worktree add /tmp/p",
                "FOO=1 git worktree add /tmp/p",
                "(git worktree add /tmp/p)",
                "git worktree add /tmp/p 2>&1 | tail -3",
                'bash -c "git worktree add /tmp/p"',
                "sh -c 'git -C /r worktree add /tmp/p HEAD'",
                'zsh -c "cd /x && git worktree add /tmp/p"',
                'bash -lc "git worktree add /tmp/p"',
                'bash -l -c "git worktree add /tmp/p"',
                'bash -ec "git worktree add /tmp/p"',
                '/bin/bash -c "bash -c \'git worktree add /tmp/p\'"',
                "env -i git worktree add /tmp/p",
                "env -u X FOO=1 git worktree add /tmp/p",
                "env -i bash -c 'git worktree add /tmp/p'",
                "command git worktree add /tmp/p",
                "timeout 10 git worktree add /tmp/p",
                "timeout -k 5 10s git worktree add /tmp/p"):
        check(f"nega `{cmd}`", denied(cmd))
    p = run_hook("git worktree add /tmp/p")
    check("a mensagem está em pt-BR e diz o que fazer no lugar",
          "ORDEM" in p.stderr and "proof-reviewer" in p.stderr
          and "supervisor" in p.stderr,
          p.stderr[:400])
    check("...e cita o trecho barrado", "git worktree add /tmp/p" in p.stderr,
          p.stderr[:300])
    check("o nome antigo da variável (CEPA_UNTIL_RUN) também vale",
          denied("git worktree add /tmp/p", old_name=True))


def test_denies_after_a_heredoc_or_here_string():
    """The line after a heredoc's delimiter, or after `<<<`, is a command."""
    add = "git worktree add /tmp/p"
    for label, cmd in (
            ("heredoc", f"cat <<EOF\nx\nEOF\n{add}"),
            ("<<- with a tab", f"cat <<-EOF\n\tx\n\tEOF\n{add}"),
            ("<<'EOF'", f"cat <<'EOF'\nx\nEOF\n{add}"),
            ("two heredocs on one line", f"cat <<A <<B\nx\nA\ny\nB\n{add}"),
            ("<<<", f"cat <<< x\n{add}"),
            ("<<< with a quoted word", f"cat <<< 'a b'\n{add}"),
            ('<<< with a double-quoted word', f'cat <<<"$X"\n{add}')):
        check(f"nega depois de {label}", denied(cmd))


ADD = "git worktree add /tmp/p"


def test_denies_after_a_comment_arithmetic_or_backslash_heredoc():
    """A comment, a shift and `<<\\EOF` do not swallow the next line."""
    for before in ("echo $((1<<2))", "((n<<=1))", "echo $(((1+2)<<3))",
                   "((a=(1<<2), b<<=1))", "# <<Z", "# don't", "ls # <<Z",
                   "ls\t# <<Z", "ls\n# <<Z", "ls;# <<Z", "ls&# <<Z", "ls|# <<Z",
                   "(# <<Z\n)", "# x \\",
                   "cat <<\\EOF\nx\nEOF", "cat <<-\\EOF\n\tx\n\tEOF",
                   # `#` that is not a comment: the quote after it still counts
                   "echo $# 'a\nb'", "echo ${#x} 'a\nb'", "echo a#'b\nc'",
                   "echo a\\ #'b\nc'"):
        check(f"nega depois de {before!r}", denied(f"{before}\n{ADD}"))
    for label, cmd in (
            ("comentário com apóstrofo na própria linha", f"{ADD} # don't"),
            ("...com aspa dupla", f'{ADD} # 6" x'),
            ("...com barra no fim", f"{ADD} # x \\"),
            ("dois comentários com apóstrofo", f"{ADD} # don't\n# can't"),
            ("texto de comentário segue visível", f"echo x # ; {ADD}")):
        check(f"nega: {label}", denied(cmd))


def test_denies_after_a_hash_that_is_not_a_comment():
    """A `#` after `$(...)`, `<(...)` or inside `${...}` is part of the word, so
    the quote after it still counts."""
    for before in ("echo $(date)#'a\nb'", "echo $((1+1))#'a\nb'",
                   'echo $(id -u)#"a\nb"', "cat <(true)#'a\nb'",
                   "cat >(cat)#'a\nb'", "a=(x)#'a\nb'", "echo $( (a))#'a\nb'",
                   "echo $(case a in a) echo;; esac)#'a\nb'",
                   "echo ${x:- #'a\nb'}", "echo ${x// #/'a\nb'}",
                   "{ a; }; echo ${x:- #'a\nb'}",
                   "echo ${a:-${b} #'a\nb'}"):
        check(f"nega depois de {before!r}", denied(f"{before}\n{ADD}"))
    # ...and where it is a comment, the `<<Z` in it opens nothing
    for before in ("echo ${x} # <<Z", "echo $${ # <<Z", "echo $(date) # <<Z"):
        check(f"nega depois de {before!r}", denied(f"{before}\n{ADD}"))


# A `<<\E` that no line closes is not taken as a heredoc.
UNCLOSED_BACKSLASH = ("echo $(<<\\E )", "echo ${a:-<<\\E}",
                      "case x in x)#<<\\E", "f()#<<\\E", "cat <<\\E+",
                      "cat <<\\E+\nx\nE+", "[[ a =~ (a)#'\nb' ]]",
                      "cat <<\\A <<B\nx\nB")


def test_denies_after_a_backslash_that_opens_no_heredoc():
    for before in UNCLOSED_BACKSLASH:
        check(f"nega depois de {before!r}", denied(f"{before}\n{ADD}"))


def test_allows_bodies_around_comments_and_arithmetic():
    for label, cmd in (
            ("corpo de <<\\EOF", f"cat <<\\EOF\n{ADD}\nEOF"),
            ("corpo de heredoc anunciado antes de um comentário",
             f"cat <<E # don't\n{ADD}\nE"),
            ("heredoc depois de uma conta", f"((n<<=1)); cat <<E\n{ADD}\nE"),
            ("`((` que são dois subshells", f"((cat <<E); (true))\n{ADD}\nE\n"),
            ("`$((` nunca fechado", f"echo $((\ncat <<E\n{ADD}\nE"),
            ("`<<\\A` sem fim antes de um heredoc", f"cat <<\\A <<B\n{ADD}\nB"),
            ("`<<\\A` sem fim depois de um heredoc", f"cat <<B <<\\A\n{ADD}\nB\nls")):
        check(f"deixa passar: {label}", not denied(cmd))


def test_allows_everything_else():
    for cmd in ("git worktree list",
                "git worktree remove /tmp/p",
                "git worktree prune",
                "git status",
                "git add -A && git commit -m 'git worktree add /tmp/x'",
                'echo "git worktree add /tmp/x"',
                "grep -n 'git worktree add' docs/x.md",
                "cat <<'EOF'\ngit worktree add /tmp/x\nEOF",
                "cat <<EOF\ngit worktree add /tmp/x\nEOF\necho ok",
                "cat <<A <<B\ngit worktree add /tmp/x\nA\ngit worktree add /tmp/y\nB\nls",
                "cat <<EOF\nx\ngit worktree add /tmp/x",
                "cat <<EOF\ngit worktree add /tmp/x\n",
                "cat <<A <<B\nx\nA\ngit worktree add /tmp/y",
                "cat <<< 'git worktree add /tmp/x'\nls",
                "git log --oneline -3",
                "ls worktree add",
                'bash -c "echo \'git worktree add\'"',
                "sh -c 'git worktree list'",
                "bash script.sh git worktree add",
                "env -i git status",
                "timeout 10 git status"):
        check(f"deixa passar `{cmd[:50]}`", not denied(cmd))


def test_outside_a_run_it_never_fires():
    check("fora de um run `git worktree add` passa",
          not denied("git worktree add /tmp/p", in_run=False))


def test_proof_reviewers_are_allowed():
    for agent in ("proof-reviewer", "common:proof-reviewer",
                  "ui-proof-reviewer", "common:ui-proof-reviewer",
                  "build-hex:proof-reviewer"):
        check(f"agent_type {agent} pode",
              not denied("git worktree add /tmp/p", agent_type=agent))
    for agent in ("pair-dev", "common:pair-dev", "engineering-lead",
                  "proof-reviewer-x", "my-proof-reviewer", "", None):
        check(f"agent_type {agent!r} não pode",
              denied("git worktree add /tmp/p", agent_type=agent))


def test_fail_open():
    check("payload que não é JSON passa", run_hook("", raw="{nao json").returncode == 0)
    check("payload vazio passa", run_hook("", raw="").returncode == 0)
    check("tool que não é Bash passa", not denied("git worktree add /tmp/p",
                                                  tool="Edit"))
    p = run_hook("", raw=json.dumps({"tool_name": "Bash", "tool_input": None}))
    check("tool_input nulo passa", p.returncode == 0, p.stderr)
    p = run_hook("", raw=json.dumps({"tool_name": "Bash",
                                     "tool_input": {"command": ["git"]}}))
    check("comando que não é texto passa (erro interno, falha aberta)",
          p.returncode == 0, p.stderr)


def test_registered_next_to_no_background_build():
    plugin = json.loads(PLUGIN.read_text(encoding="utf-8"))
    names = [h["command"] for m in plugin["hooks"]["PreToolUse"]
             if m.get("matcher") == "Bash" for h in m["hooks"]]
    check("registrado no PreToolUse Bash do common",
          any("no-worktree-in-run.py" in c for c in names), names)


def main():
    for fn in (test_denies_inside_a_run,
               test_denies_after_a_heredoc_or_here_string,
               test_denies_after_a_comment_arithmetic_or_backslash_heredoc,
               test_denies_after_a_hash_that_is_not_a_comment,
               test_denies_after_a_backslash_that_opens_no_heredoc,
               test_allows_bodies_around_comments_and_arithmetic,
               test_allows_everything_else,
               test_outside_a_run_it_never_fires,
               test_proof_reviewers_are_allowed, test_fail_open,
               test_registered_next_to_no_background_build):
        print(fn.__name__)
        fn()
    print(f"\n{len(FAILURES)} falha(s)")
    sys.exit(1 if FAILURES else 0)


if __name__ == "__main__":
    main()
