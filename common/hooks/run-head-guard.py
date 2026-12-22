#!/usr/bin/env python3
"""PreToolUse hook (common) -- inside a `cepa run`, nobody moves HEAD of the
run's worktree off its `until/<run>` branch.

WHY THIS EXISTS
---------------
In a real run a proof agent ran `git checkout b3ea758e -- 2>/dev/null` in the
run's worktree. A `git checkout <commit>` with nothing after `--` is not a file
restore: it detaches HEAD. The next two commits landed on the detached HEAD,
outside `until/<run>`; the run stopped with `branch-mudou`, the summary counted
commits that were not the branch's, and `cepa run land` refused with the wrong
explanation. The supervisor now reattaches the branch when it can, but the
cheapest fix is to not let the agent detach it in the first place.

SCOPE
-----
Only with CEPA_RUN set (`_cepaenv` also reads the old CEPA_UNTIL_RUN). It applies
to EVERY agent, `proof-reviewer` and `ui-proof-reviewer` included: they build a
throwaway tree for proofs precisely so they never need to move this one.

A command is denied when it would move HEAD and the directory it acts in (the
payload's `cwd`, moved by `cd X` and `git -C X`; see `_walk` for `cd -`,
subshells and a `cd` that may fail) is a worktree whose current branch starts with
`until/`. A detached throwaway tree (`/tmp/proof-X`) is therefore free, and so is
going back to the branch from a detached HEAD. A directory that does not exist or
is not git allows.

Moves HEAD: `git checkout <commit-ish>` with no path (also `<ref> --` with
nothing after the `--`, `-b`, `-B`, `--orphan`, `--detach`, `-`, and a name that
only exists as a remote branch, which git would create), and `git switch ...`.
A single argument with a `$` cannot be resolved here and is denied.
Allowed: `git checkout [<ref>] -- <path>`, `git checkout <ref> <path>`,
`git checkout <path>`, `-p`, checkout/switch to the branch already checked out,
`git checkout HEAD`. Redirections (`2>/dev/null`) are not paths. Wrappers
(`env`, `command`, `VAR=x`) and `bash -c "..."` are read like the sibling
`no-worktree-in-run.py` does, through the helpers of `_shellscan`; the `-C` of a
wrapped git (`timeout 5 git -C X`) counts too. Quoted text and heredocs are
text. Any internal error allows the call.

Before reading, the command (and the string of a `bash -c`) is preprocessed
(`_preprocess`): a backslash followed by a newline is joined, and a `#` comment (a `#`
that starts a word, outside quotes and heredocs) is cut, so `git checkout <sha> -- # x` and
`git checkout <sha> -- \\<newline>2>/dev/null` are read as bash reads them.
The body of a heredoc is dropped and a here-string (`<<<`) becomes `<`: of a
heredoc only the line that announces it is a command. A `<<\\E` that no line
closes drops nothing.
`timeout [opts] DURATION` is a wrapper like `env`, and `git -C "$PWD"` is the
directory it already is.

NOT READ: `eval`, `xargs`, backticks and `$(...)`, plumbing that moves HEAD
(`git symbolic-ref`, `git update-ref`), `git rebase`, `git bisect`, `pushd`,
`nice`, `time -p`, a tree named by `--git-dir`, `GIT_DIR=` or `env -C`, long
options cut short (`--det`), and that a `cd` before `|` or `&` is undone. For
those the supervisor's reattachment of the branch is the net.

Exit codes: 0 allowed, 2 denied (stderr reaches the agent).
"""

import json
import os
import re
import shlex
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _cepaenv as E  # noqa: E402
import _shellscan as S  # noqa: E402

_REDIRECT = re.compile(r"^(\d*|&)(>>?|<<?<?)(&?\d*-?)(.*)$")
_SWITCH_VALUE_LONG = {"--conflict", "--create", "--force-create", "--orphan"}


def _preprocess(command):
    """Joins `\\<newline>`, cuts `#` comments outside quotes, drops heredocs.

    Done on the text, once, with its own scan: `_quoted_mask` would read the
    apostrophe of `# don't` as an open quote. A `#` is a comment only where a
    word starts (`file#1.txt` and `$#` are not). Of a heredoc only the line that
    announces it stays, without the `<<EOF`: the body and the delimiter are data
    (with `<<\\E` only if the delimiter line exists).
    """
    out, i, n, quote, pending = [], 0, len(command), None, []
    arith_end = 0
    while i < n:
        c = command[i]
        if quote == "'":
            out.append(c)
            quote = None if c == "'" else quote
            i += 1
            continue
        if c == "\\" and command[i + 1:i + 2] == "\n":
            i += 2
            continue
        if c == "\\":
            out.append(command[i:i + 2])
            i += 2
            continue
        if quote == '"':
            out.append(c)
            quote = None if c == '"' else quote
            i += 1
            continue
        if c == "\n" and pending:
            out.append(c)
            i += 1
            for delim, strip_tabs, escaped in pending:
                start = i
                while i < n:
                    end = command.find("\n", i)
                    end = n if end == -1 else end
                    line = command[i:end]
                    i = end + 1
                    if (line.lstrip("\t") if strip_tabs else line) == delim:
                        break
                else:
                    if escaped:  # `<<\E` never closed: not a heredoc
                        i = start
            pending = []
            continue
        if command[i:i + 3] == "<<<":
            out.append(" <")
            i += 3
            continue
        if command[i:i + 2] == "((":
            arith_end = max(arith_end, S._arith_end(command, i))
        if command[i:i + 2] == "<<" and i >= arith_end:  # else a shift
            m = re.match(r"<<(-?)[ \t]*(\\?)(['\"]?)([\w.-]+)\3", command[i:])  # `<<\EOF`
            if m:
                pending.append((m.group(4), bool(m.group(1)), bool(m.group(2))))
                i += m.end()
                continue
        if c in "<>":
            # `main>/dev/null` is the word `main` and a redirect; in `2>x` the
            # digits belong to the redirect only when they are the whole word.
            k = i
            while k and command[k - 1].isdigit():
                k -= 1
            if k and command[k - 1] not in " \t\n;&|()<>":
                out.append(" ")
        if c in "'\"":
            quote = c
        elif c == "#" and (i == 0 or command[i - 1] in " \t\n;&|()"):
            while i < n and command[i] != "\n":
                i += 1
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _git(directory, *args):
    env = {k: v for k, v in os.environ.items() if k != "GIT_DIR"}
    return subprocess.run(["git", "-C", directory, *args], capture_output=True,
                          text=True, timeout=5, env=env)


def run_branch(directory):
    """The `until/...` branch checked out in `directory`, or None."""
    if not os.path.isdir(directory):
        return None
    r = _git(directory, "symbolic-ref", "-q", "--short", "HEAD")
    if r.returncode != 0:
        return None
    name = r.stdout.strip()
    return name if name.startswith("until/") else None


def _strip_redirects(argv):
    out, skip = [], False
    for tok in argv:
        if skip:
            skip = False
            continue
        m = _REDIRECT.match(tok)
        if m and (m.group(1) == "&" or m.group(1).isdigit() or tok[0] in "<>"):
            # `2>/dev/null`, `>f`, `2>&1`: target attached. `2>`, `>`: next token.
            if not m.group(3) and not m.group(4):
                skip = True
            continue
        out.append(tok)
    return out


def _is_ref(directory, name):
    return _git(directory, "rev-parse", "--verify", "--quiet",
                f"{name}^{{commit}}").returncode == 0


def _is_remote_only_branch(directory, name):
    remotes = _git(directory, "remote").stdout.split()
    return any(_git(directory, "show-ref", "--verify", "--quiet",
                    f"refs/remotes/{r}/{name}").returncode == 0 for r in remotes)


def _checkout_verdict(args, directory, branch):
    """None to allow, or a short reason (why this checkout moves HEAD)."""
    positional, after_dd, saw_dd, creates, files = [], [], False, False, False
    i = 0
    while i < len(args):
        a = args[i]
        i += 1
        if saw_dd:
            after_dd.append(a)
        elif a == "--":
            saw_dd = True
        elif a.startswith("--"):
            if (a in ("--orphan", "--detach") or a.startswith("--orphan=")
                    or a == "--track" or a.startswith("--track=")):
                creates = True
            elif a == "--patch" or a.startswith("--pathspec-from-file"):
                files = True
            elif a == "--conflict":
                i += 1
        elif a.startswith("-") and a != "-":
            letters = a[1:]
            if "b" in letters or "B" in letters or "d" in letters or "t" in letters:
                creates = True
            elif "p" in letters:
                files = True
        else:
            positional.append(a)
    if creates:
        return "cria branch ou destaca o HEAD"
    if files:
        return None
    if saw_dd:
        if after_dd or not positional:
            return None
        if len(positional) == 1 and positional[0] in (branch, "HEAD", "@"):
            return None
        return "`--` sem caminho depois dele não restaura arquivo: troca o HEAD"
    if len(positional) != 1:
        return None
    ref = positional[0]
    if "$" in ref:
        return "o argumento tem `$` e não dá para saber se é ref ou arquivo"
    if ref in (branch, "HEAD", "@"):
        return None
    if ref == "-":
        return "`-` volta para a branch anterior"
    if _is_ref(directory, ref):
        return f"`{ref}` é um commit/ref: troca o HEAD"
    if _is_remote_only_branch(directory, ref):
        return f"`{ref}` só existe como branch remota: o git criaria uma local"
    return None


def _switch_verdict(args, directory, branch):
    positional, i = [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            positional.extend(args[i:])
            break
        if a in _SWITCH_VALUE_LONG or (a.startswith("-") and not a.startswith("--")
                                       and a != "-" and ("c" in a[1:] or "C" in a[1:])):
            return "cria branch ou destaca o HEAD"
        if a.startswith("--detach") or a == "-d":
            return "cria branch ou destaca o HEAD"
        if a.startswith("-") and a != "-":
            continue
        positional.append(a)
    if not positional:
        return None
    if len(positional) == 1 and positional[0] == branch:
        return None
    if any("$" in p for p in positional):
        return "o argumento tem `$` e não dá para saber para onde vai"
    return "`git switch` troca o HEAD"


def head_move(segment, argv, directory, branch):
    """`(segment, reason)` if this one segment moves HEAD, else None. `argv` is
    the segment already split, starting at the real program."""
    argv = _strip_redirects(argv)
    if not argv or os.path.basename(argv[0]) != "git":
        return None
    i = 1
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] in S.GIT_VALUE_OPTS else 1
    if i >= len(argv) or argv[i] not in ("checkout", "switch"):
        return None
    verdict = (_checkout_verdict if argv[i] == "checkout" else _switch_verdict)(
        argv[i + 1:], directory, branch)
    return (segment, verdict) if verdict else None


def _events(command):
    """`("open",)`, `("close",)` and `("seg", text, sep)` in order; `sep` is the
    operator that precedes the segment (`&&`, `||`, `;`, `|`, `&`, `\\n` or "").
    Parentheses outside quotes are subshells: a `cd` inside one does not outlive it."""
    mask = S._quoted_mask(command)
    out, start, sep, i, n, subst = [], 0, "", 0, len(command), 0

    def flush():
        text = command[start:i].strip()
        if text:
            out.append(("seg", text, sep))

    while i < n:
        if mask[i]:
            i += 1
            continue
        if subst or (command[i] == "(" and command[i - 1:i] == "$"):
            # `$( ... )` stays inside the segment text (not read, not a subshell)
            subst += (command[i] == "(") - (command[i] == ")")
            i += 1
            continue
        two = command[i:i + 2]
        if two in ("&&", "||"):
            flush(); sep = two; i += 2; start = i; continue
        c = command[i]
        if c in ";|&\n":
            flush(); sep = "\n" if c == "\n" else c; i += 1; start = i; continue
        if c in "()":
            # `sep` stays: the first command of `cd X && (cmd)` follows the `&&`
            flush(); out.append(("open",) if c == "(" else ("close",))
            i += 1; start = i; continue
        i += 1
    flush()
    return out


def _cd_args(seg):
    """The target of a `cd` segment (`~` expanded; None = HOME), or False if the
    segment is not a cd."""
    try:
        argv = _strip_redirects(shlex.split(seg, posix=True))
    except ValueError:
        return False
    if not argv or argv[0] != "cd":
        return False
    rest = [a for a in argv[1:] if a == "-" or not a.startswith("-")]
    return os.path.expanduser(rest[0]) if rest else os.path.expanduser("~")


def _walk(command, cwd):
    """Yield `(segment, [directories it may run in])`.

    Tracks `cd` (including `cd -`), subshells, and whether a `cd` may have
    failed: after `cd X ;` / `||` the next command may still run in the
    directory before it, so both are candidates (`&&` only the new one).
    """
    cwd = os.path.abspath(cwd)
    chain, loose, old = {cwd}, {cwd}, {cwd}
    stack = []
    for ev in _events(command):
        if ev[0] == "open":
            stack.append((chain, loose, old))
            continue
        if ev[0] == "close":
            if stack:
                chain, loose, old = stack.pop()
            continue
        _, seg, sep = ev
        seg = S._strip_group_prefix(seg).strip()
        if not seg:
            continue
        base = chain if sep == "&&" else loose
        target = _cd_args(seg)
        if target is False:
            yield seg, sorted(base)
            chain = base
            continue
        if target == "-":
            new, stay = old, set()
        else:
            new = {os.path.normpath(os.path.join(d, target)) for d in base}
            # where the `cd` fails, the shell stays
            stay = {d for d in base if not os.path.isdir(os.path.join(d, target))}
        old = base
        # `cd X && ...` runs only in X, but a `$VAR` target is not resolved here,
        # so the old dir counts too; any other follower may run where it was.
        chain = new | base if "$" in target or "`" in target else new
        loose = new | (base if sep == "||" else stay)


def find_head_move(command, cwd):
    """`(segment, reason, directory, branch)` of the first segment that moves the
    HEAD of a run branch's worktree, or None. Recurses into `bash -c "..."` (the
    string is code), starting in the same directory."""
    for segment, dirs in _walk(_preprocess(command), cwd):
        try:
            argv = shlex.split(segment)
        except ValueError:
            continue
        # past `env`, `timeout 5`...: `_git_dash_c` wants `git` as the first word
        argv = argv[S.skip_wrappers(argv):]
        shell = bool(argv) and os.path.basename(argv[0]) in S.SHELLS
        git_part = shlex.join(argv)
        for base in dirs:
            directory = base
            for c in S._git_dash_c(git_part):
                c = c.replace("${PWD}", directory).replace("$PWD", directory)
                directory = os.path.normpath(os.path.join(directory, c))
            if shell:
                inner = S.shell_dash_c(argv, 0)
                hit = find_head_move(inner, directory) if inner else None
                if hit:
                    return hit
                continue
            branch = run_branch(directory)
            if not branch:
                continue
            hit = head_move(segment, argv, directory, branch)
            if hit:
                return hit + (directory, branch)
    return None


def main():
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
            sys.exit(0)
        if not E.is_set("CEPA_RUN"):
            sys.exit(0)
        command = (payload.get("tool_input") or {}).get("command", "")
        if not isinstance(command, str):
            sys.exit(0)
        cwd = payload.get("cwd") or os.getcwd()
        found = find_head_move(command, cwd)
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail open: a bug here must not lock the run

    if not found:
        sys.exit(0)
    segment, reason, directory, branch = found
    branch = branch or "until/<run>"

    print(
        "[run-head-guard] BLOQUEADO: este comando tiraria a worktree do run da "
        f"branch `{branch}`.\n"
        f"  Trecho: {segment}\n"
        f"  Diretório: {directory}\n"
        f"  Motivo: {reason}\n\n"
        "  O que acontece se passar: o HEAD fica solto, e os commits feitos depois\n"
        f"  ficam FORA de `{branch}`. O run para com `branch-mudou`, o resumo conta\n"
        "  commits que não são da branch e o `land` recusa.\n\n"
        "  Duas saídas:\n"
        "    1. Para restaurar arquivos, escreva sempre o caminho:\n"
        "       `git checkout <ref> -- <arquivo>`\n"
        "       (e, se o ref vem de uma variável, resolva antes e escreva o literal).\n"
        "    2. Para olhar ou rodar o código de outro commit, trabalhe na árvore\n"
        "       descartável, pelo caminho literal:\n"
        "       `git -C /tmp/proof-... checkout <ref>`",
        file=sys.stderr,
    )
    sys.exit(2)


if __name__ == "__main__":
    main()
