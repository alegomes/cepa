#!/usr/bin/env python3
"""PreToolUse hook (common) -- inside a `cepa run`, an agent does not open its own
git worktree.

WHY THIS EXISTS
---------------
The run's worktree belongs to the supervisor: it creates it, builds in it, merges
it and removes it. `common/commands/queue-run.md` already forbids the orchestrator
from opening another one, and the orchestrator opened worktrees in /tmp anyway,
to "prove red" (run the new test against the old code). A second tree is a copy
nobody merges and nobody removes, and the result proves a state the supervisor
never builds. Prose did not hold, so this denies the call.

Two ways to prove red without a tree of your own: order the work (write the test,
see it fail, then write the fix, in the same tree), or leave it to
`proof-reviewer`, whose job is to build a throwaway tree and run the test against
the code before the fix. Those two agents (`proof-reviewer`, `ui-proof-reviewer`,
with or without the plugin prefix) are exempt, identified by the payload's
`agent_type`.

SCOPE
-----
Only with CEPA_RUN set (`_cepaenv` also reads the old CEPA_UNTIL_RUN). Outside a
run an interactive session opens worktrees as it pleases and this never fires.
The command line is read with `_shellscan`, so a `git worktree add` inside quotes
or a heredoc (a commit message, an `echo`, a `grep` pattern) is text, not a call.
`git -C x worktree add` and `git -c k=v worktree add` count, and so do the same
call behind `env -i`, `env X=1`, `command` and the like, and inside the string of
a shell run with `-c` (`bash -c "git worktree add ..."`, also `sh`, `zsh`, `dash`,
`ksh`, and flag clusters such as `-lc`): that string is code, not text, so it is
read again as a command line (quoted text under a plain `echo` still is not).
Any internal error
allows the call, like the sibling hooks.

Exit codes: 0 allowed, 2 denied (stderr reaches the agent).
"""

import json
import os
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _cepaenv as E  # noqa: E402
import _shellscan as S  # noqa: E402

EXEMPT_AGENTS = ("proof-reviewer", "ui-proof-reviewer")

# Words that sit in front of the command without changing what runs.
_WRAPPERS = {"env", "command", "time", "nohup", "exec", "sudo"}
# `git` options that take the next token as their value.
_GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                   "--exec-path", "--super-prefix", "--config-env"}


def is_exempt(agent_type) -> bool:
    """`proof-reviewer` / `ui-proof-reviewer`, with or without `<plugin>:`."""
    if not isinstance(agent_type, str):
        return False
    return agent_type.split(":")[-1].strip() in EXEMPT_AGENTS


_SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# `env` options that take the next token as their value.
_ENV_VALUE_OPTS = {"-u", "--unset", "-C", "--chdir", "-S", "--split-string"}


def _is_assignment(tok: str) -> bool:
    name, eq, _ = tok.partition("=")
    return bool(eq) and name.replace("_", "a").isalnum() and not name[0].isdigit()


def _shell_dash_c(argv, i):
    """The `-c` string of a shell invocation whose program is `argv[i]`, or None."""
    j = i + 1
    while j < len(argv) and argv[j].startswith("-") and argv[j] != "--":
        flag = argv[j]
        if not flag.startswith("--") and "c" in flag[1:]:
            return argv[j + 1] if j + 1 < len(argv) else None
        j += 1
    return None


def _is_worktree_add(segment: str) -> bool:
    segment = S._strip_group_prefix(segment).strip()
    if not segment:
        return False
    try:
        argv = shlex.split(segment, posix=True)
    except ValueError:
        return False
    i = 0
    while i < len(argv) and (_is_assignment(argv[i]) or argv[i] in _WRAPPERS):
        wrapper = argv[i]
        i += 1
        if wrapper == "env":
            while i < len(argv) and argv[i].startswith("-"):
                i += 2 if argv[i] in _ENV_VALUE_OPTS else 1
    if i >= len(argv):
        return False
    program = os.path.basename(argv[i])
    if program in _SHELLS:
        inner = _shell_dash_c(argv, i)
        return bool(inner) and find_worktree_add(inner) is not None
    if program != "git":
        return False
    i += 1
    while i < len(argv) and argv[i].startswith("-"):
        i += 2 if argv[i] in _GIT_VALUE_OPTS else 1
    return argv[i:i + 2] == ["worktree", "add"]


def find_worktree_add(command: str):
    """The segment that opens a worktree, or None."""
    for segment in S._split_segments(command):
        if _is_worktree_add(segment):
            return S._strip_group_prefix(segment).strip()
    return None


def main():
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
            sys.exit(0)
        if not E.is_set("CEPA_RUN"):
            sys.exit(0)
        if is_exempt(payload.get("agent_type")):
            sys.exit(0)
        command = (payload.get("tool_input") or {}).get("command", "")
        found = find_worktree_add(command) if isinstance(command, str) else None
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail open: a bug here must not lock the run

    if not found:
        sys.exit(0)

    print(
        f"[no-worktree-in-run] BLOQUEADO: `git worktree add` dentro de um run.\n"
        f"  Trecho: {found}\n\n"
        "  A worktree do run é do supervisor: ele cria, builda, faz o merge e\n"
        "  remove. Uma segunda, aberta por você (em /tmp, por exemplo), é uma\n"
        "  cópia que ninguém integra nem apaga, e o que ela prova não é o que o\n"
        "  supervisor vai buildar. O `queue-run.md` já proíbe isso.\n\n"
        "  Se o motivo é provar que o teste fica vermelho sem o conserto:\n"
        "    1. Prove por ORDEM, na árvore do run: escreva o teste, rode, veja\n"
        "       falhar, e só então escreva o conserto. A saída vermelha vai na\n"
        "       evidência do item.\n"
        "    2. Ou deixe para o `proof-reviewer`: ele monta a árvore descartável\n"
        "       dele, roda o teste contra o código de antes do conserto e dá o\n"
        "       veredito. Ele é o único que pode abrir worktree aqui.",
        file=sys.stderr,
    )
    sys.exit(2)


if __name__ == "__main__":
    main()
