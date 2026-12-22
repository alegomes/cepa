#!/usr/bin/env python3
"""PreToolUse hook (common) -- a command that runs code in a throwaway proof
worktree goes through `cepa-isolate`.

WHY THIS EXISTS
---------------
Twice on 2026-12-13 (fb-20261213-1, fb-20261213-2) a deliberately broken version
of a script, run by `build-hex:proof-reviewer` in its throwaway worktree
(`/tmp/proof-<KEY>`), executed `kill -- -1` and ended every process of the owner,
every open Claude session included. The worktree isolates FILES, not processes.
`common/bin/cepa-isolate` runs a command under macOS `sandbox-exec` so it cannot
signal anything outside itself, and the proof agents were told in prose to wrap
every command that executes code of the tree with it. Prose did not hold before,
so this denies the call and prints the corrected command.

SCOPE
-----
Any caller, in or out of a `cepa run`: the incidents also happened in interactive
sessions, so there is no `agent_type` exemption and no CEPA_RUN requirement.
A "throwaway proof worktree" is a path under a temp root (`/tmp`, `/private/tmp`,
`$TMPDIR`) whose first component below the root starts with `proof-` or
`ui-proof-`. A segment "acts in a proof tree" when its directory (the payload's
`cwd` moved by `cd` / `git -C`) is one, or when an argument of it is a path inside
one (`python3 /tmp/proof-K/tests/test_x.py`). Such a segment passes when its real
program (past `env`, `timeout`, `VAR=x`...) is `cepa-isolate` / `cepa isolate`, or
is on a short allowlist of programs that run no code of the card (git, ls, cat,
sed, rm...). Anything else is denied. Outside a proof tree nothing changes.
The command line is read with `_shellscan`, so a path inside quotes or a heredoc
(a commit message, an `echo`) is text, not a call.

The browser is exempt: a segment whose program is `playwright` (also
`node_modules/.bin/playwright`) or `npx [flags] playwright` passes without the
wrapper. Chromium starts its own macOS sandbox and dies inside `sandbox-exec`
(`sandbox initialization failed`), and the page code it runs cannot signal OS
processes (the KP-3 decision in `ui-proof-reviewer`). `ui-proof-reviewer` also
passes `extension_dir`, inside the throwaway tree, on that command line.

What it does not read: `$(...)`, backticks, `eval`, a tree reached through a
variable or a symlink, a `cd` undone by a later `|` or `&`. An internal error
allows the call, like the sibling hooks.

Exit codes: 0 allowed, 2 denied (stderr reaches the agent).
"""

import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _shellscan as S  # noqa: E402

PROOF_PREFIXES = ("proof-", "ui-proof-")

# An ALLOWLIST, not a denylist: an unknown program that runs the card's code must
# not slip by, while a missing entry here costs only one `cepa-isolate -- ` prefix.
SAFE_PROGRAMS = frozenset((
    "git", "ls", "cat", "head", "tail", "grep", "egrep", "fgrep", "rg", "sed",
    "awk", "cp", "mv", "rm", "mkdir", "rmdir", "touch", "ln", "chmod", "diff",
    "cmp", "comm", "wc", "echo", "printf", "test", "[", "true", "false", "pwd",
    "sort", "uniq", "cut", "tr", "paste", "stat", "file", "basename", "dirname",
    "realpath", "readlink", "shasum", "sha256sum", "md5", "md5sum", "patch",
    "tee", "jq", "du", "tree", "xxd", "od", "sleep", "find",
))
# The browser stays outside `cepa-isolate` (see the docstring): Chromium cannot run
# inside `sandbox-exec`, and the page code cannot signal OS processes.
BROWSER_PROGRAMS = ("playwright",)
FIND_EXEC = ("-exec", "-execdir", "-ok", "-okdir")
# Shell keywords that are not commands (`for`, `done`...), and the ones that
# precede a command whose condition runs code (`while ./t; do`).
KEYWORDS_SKIP = frozenset(("for", "case", "select", "in", "fi", "done", "esac",
                           "else", "then", "do", "}", ")"))
KEYWORDS_LEAD = ("if", "while", "until")
# Builtins `cepa-isolate` cannot exec: the corrected command wraps them in `sh -c`.
BUILTIN_PROGRAMS = frozenset(("source", ".", "exec"))
LEADING_ASSIGNMENTS = re.compile(
    r"""(?:[A-Za-z_][A-Za-z0-9_]*=(?:'[^']*'|"[^"]*"|[^\s'"])*\s+)*""")


def temp_roots():
    roots = ["/tmp", "/private/tmp"]
    tmpdir = os.environ.get("TMPDIR")
    if tmpdir:
        roots.append(os.path.normpath(tmpdir))
        roots.append(os.path.realpath(tmpdir))
    return [r for r in dict.fromkeys(roots) if r and r != "/"]


def is_proof_tree(path) -> bool:
    """True if `path` is a throwaway proof worktree or inside one."""
    if not isinstance(path, str) or not path.startswith("/"):
        return False
    path = os.path.normpath(path)
    for root in temp_roots():
        if path.startswith(root + "/"):
            first = path[len(root) + 1:].split("/")[0]
            if first.startswith(PROOF_PREFIXES):
                return True
    return False


def _argv(text):
    try:
        return shlex.split(text, posix=True)
    except ValueError:
        return text.split()


def _token_in_proof_tree(tok, directory) -> bool:
    cands = [tok]
    if "=" in tok:
        cands.append(tok.rsplit("=", 1)[1])  # --file=/tmp/proof-K/pom.xml
    for c in cands:
        c = os.path.expanduser(S._unquote(c))
        if not c:
            continue
        if not c.startswith("/"):
            if "/" not in c:
                continue
            c = os.path.join(directory, c)
        if is_proof_tree(c):
            return True
    return False


def _analysis(seg):
    """(text, offset) of the part of `seg` that is the command, or None."""
    text = seg.rstrip(") }")
    text = text if text else ""
    offset = 0
    m = re.match(r"(?:%s)\s+" % "|".join(KEYWORDS_LEAD), text)
    if m:
        offset = m.end()
        text = text[offset:]
    text = text.strip()
    return (text, offset) if text else None


def _is_playwright(argv, i) -> bool:
    if os.path.basename(argv[i]) in BROWSER_PROGRAMS:
        return True
    if os.path.basename(argv[i]) != "npx":
        return False
    j = i + 1
    while j < len(argv) and argv[j].startswith("-"):
        j += 1
    return j < len(argv) and os.path.basename(argv[j]) in BROWSER_PROGRAMS


def offending_segments(command, cwd):
    """[(start, text)] of each segment that runs code in a proof tree unwrapped."""
    out, pos = [], 0
    # the line as `segment_dirs` sees it (quotes in comments blanked), same length
    seen = command
    for seg, (a, b) in zip(S._split_segments(command), S._segment_spans(command)):
        seen = seen[:a] + seg + seen[b:]
    for seg, directory, _explicit in S.segment_dirs(command, cwd):
        got = _analysis(seg)
        if got is None:
            continue
        text, offset = got
        at = seen.find(seg.rstrip(") }"), pos)
        if at >= 0:
            pos = at + len(seg.rstrip(") }"))
        argv = _argv(text)
        i = S.skip_wrappers(argv)
        if i >= len(argv):
            continue
        prog_tok = argv[i]
        program = os.path.basename(prog_tok)
        if (program in KEYWORDS_SKIP or re.fullmatch(r"\d*", prog_tok)
                or prog_tok[0] in "<>&"):
            continue  # `done`, or the debris of `2>&1` split at the `&`
        acts = is_proof_tree(directory) or any(
            _token_in_proof_tree(t, directory) for t in argv)
        if not acts:
            continue
        if program == "cepa-isolate" or (
                program == "cepa" and argv[i + 1:i + 2] == ["isolate"]):
            continue
        if _is_playwright(argv, i):
            continue
        if program in SAFE_PROGRAMS and not (
                program == "find" and any(t in FIND_EXEC for t in argv)):
            continue
        start = (at + offset) if at >= 0 else -1
        if start >= 0:
            text = command[start:start + len(text)]  # as written
        out.append((start, text, program in BUILTIN_PROGRAMS))
    return out


def corrected_command(command, offenders):
    """The original line with each offending segment run through the isolator.

    The wrapper goes AFTER leading `VAR=x` assignments (`CI=1 cepa-isolate -- ./t`),
    because `cepa-isolate -- CI=1 ./t` would try to exec `CI=1`. A segment whose
    program is a builtin (`source`, `.`, `exec`) becomes `cepa-isolate -- sh -c '...'`.
    """
    result, last = [], 0
    for start, text, builtin in offenders:
        if start < 0 or start < last:
            continue
        if command[start:start + len(text)] != text:
            builtin = False
        if builtin:
            # `. ./t.sh 2>&1` reaches here as `. ./t.sh 2>` (split at the `&`):
            # the dangling redirection stays outside the quotes, where it belongs.
            inner = re.sub(r"\s*\d*[<>]+$", "", text)
            result.append(command[last:start])
            result.append("cepa-isolate -- sh -c " + shlex.quote(inner))
            last = start + len(inner)
            continue
        skip = LEADING_ASSIGNMENTS.match(text).end()
        result.append(command[last:start + skip])
        result.append("cepa-isolate -- ")
        last = start + skip
    result.append(command[last:])
    return "".join(result)


def main():
    try:
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        if not isinstance(payload, dict) or payload.get("tool_name") != "Bash":
            sys.exit(0)
        command = (payload.get("tool_input") or {}).get("command", "")
        if not isinstance(command, str):
            sys.exit(0)
        cwd = payload.get("cwd") or os.getcwd()
        offenders = offending_segments(command, cwd)
        fixed = corrected_command(command, offenders) if offenders else ""
    except SystemExit:
        raise
    except Exception:
        sys.exit(0)  # fail open: a bug here must not lock the session

    if not offenders:
        sys.exit(0)

    named = "\n".join(f"    {re.sub(r'\s*[0-9]*[<>&]+$', '', t)}" for _s, t, _b in offenders)
    print(
        "[proof-isolate-guard] BLOCKED: a command that runs code in a throwaway "
        "proof worktree\n"
        "  is not wrapped in `cepa isolate`.\n"
        f"  Segment(s):\n{named}\n\n"
        "  Why: the throwaway worktree isolates files, not processes. On\n"
        "  2026-12-13, twice, a deliberately broken version ran `kill -- -1` there\n"
        "  and killed the owner's processes. `cepa isolate` runs the command\n"
        "  unable to signal anything outside itself.\n\n"
        "  Corrected command (run this instead):\n"
        f"    {fixed}\n\n"
        "  `git` itself needs no prefix. If `cepa isolate` refuses (exit 126 or\n"
        "  127), the level is skipped and the verdict is NEEDS-HUMAN; never run\n"
        "  the command unprotected.",
        file=sys.stderr,
    )
    sys.exit(2)


if __name__ == "__main__":
    main()
