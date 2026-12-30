#!/usr/bin/env python3
"""PreToolUse hook (common) — a waiver file is the OWNER's, no agent writes it.

WHY THIS EXISTS
---------------
A waiver (`<repo>/.claude/waivers/*.yaml`) is the owner's recorded decision to
accept a proof gap: `motivo`, `escopo`, `razao`, `autor`, `criado_em`,
`revisit_trigger`. `build-hex/hooks/proof-verdict-guard.py` (`load_waivers`)
accepts ANY yaml in that folder whose required fields are filled. It cannot
tell who wrote the file, so an agent that `Write`s
`.claude/waivers/x.yaml` by hand, with `autor: alegomes`, forges the owner's
decision and the proof gate lets the verdict through. The hook that checks the
waiver had no way to check its author; the only place left to close the hole is
the write.

The legitimate writers never put the literal path on a tool call:

  - `board-flow/bin/waivers.py` (`write`, `propose`, `convert`, `decline`) is
    called through its Python API and uses its own `DIR` constant;
  - `cepa queue answer` (`common/bin/cepa-queue`, `cmd_answer`) is the owner's
    terminal command, running outside Claude where no hook fires;
  - the interactive `/board-flow:decide` records through `waivers.write`.

So this guard blocks the literal path, for EVERY agent, the main session
included (unlike `enforcement-guard`, which gates prefixed subagents only: here
the main session is exactly the one that can forge the owner's name).

WHAT IT BLOCKS
--------------
  - Edit / Write / MultiEdit / NotebookEdit whose target has a
    `.claude/waivers` path segment (symlinks resolved too);
  - Bash whose write targets resolve there: redirection, heredoc to file,
    `tee`, `sed -i`, `cp`/`mv`/`install`, `dd`, `truncate`, `touch`, `rsync`,
    `git mv`... (the shared `_shellscan` engine, imported, not copied);
  - Bash running an inline interpreter (`python`/`python3`/`perl`/`ruby`/`node`
    with `-c`/`-e`/`-E`, or fed by a heredoc) whose text contains
    `.claude/waivers`: a forged file via `open(...)` is not visible to the
    write-target extraction, and its own text is the only evidence.

Read-only commands (`cat`, `ls`, `grep`, `git diff`...) that mention the path
stay allowed.

A write through a folder link (`atalho -> .claude/waivers`, then `atalho/x.yaml`)
is denied too, for file tools and for shell write targets: the target is
resolved with `os.path.realpath`, whatever words the command line holds.

KNOWN LIMITS (a guardrail, not a sandbox): an inline interpreter that reaches
the folder through a link (`python -c "open('atalho/x.yaml','w')"`) is not seen,
because its check reads only the literal path; a path assembled at run time
(a name built from string pieces), a script file written elsewhere and
then run, and `rm` are not seen. The look inside `bash -c '...'` stops at 3
nested levels: a write wrapped deeper than that is not seen. The common hand-forgery, the one that
happened, is.

Exit codes:
  0 — allowed (not a waiver path, or could not read the payload, or the Bash
      scan raised an internal error: fail open, one line on stderr)
  2 — blocked
"""

import json
import os
import re
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _shellscan as S  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _telemetry as T  # noqa: E402

_GATED_FILE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_LITERAL = ".claude/waivers"
_INTERPRETERS = {"python", "perl", "ruby", "node"}  # python* is folded to "python"
# `-c` (python), `-e`/`-E` (perl, ruby, node), also combined (`-ne`, `-pe`).
_INLINE_FLAG_RE = re.compile(r"^-[A-Za-z]*[ceE]$")


def in_waivers(path: str) -> bool:
    """True when `path` has a `.claude` segment immediately followed by `waivers`."""
    parts = [p for p in path.replace(os.sep, "/").split("/") if p]
    return any(a == ".claude" and b == "waivers" for a, b in zip(parts, parts[1:]))


def _hits(path: str, base: str) -> bool:
    path = os.path.expandvars(os.path.expanduser(path))
    full = os.path.normpath(os.path.join(base, path))
    if in_waivers(full) or in_waivers(path):
        return True
    try:
        return in_waivers(os.path.realpath(full))
    except OSError:
        return False


def _is_inline_interpreter(seg: str) -> bool:
    """Is this one command segment an interpreter running inline code?"""
    try:
        argv = shlex.split(seg, posix=True)
    except ValueError:
        argv = seg.split()
    if not argv:
        return False
    i = S.skip_wrappers(argv)
    if i >= len(argv):
        return False
    prog = os.path.basename(argv[i])
    if prog.startswith("python"):
        prog = "python"
    if prog not in _INTERPRETERS:
        return False
    rest = argv[i + 1:]
    if any(_INLINE_FLAG_RE.match(t) for t in rest):
        return True
    # fed by a heredoc: the `<<` operator is outside quotes in the raw segment
    mask = S._quoted_mask(seg)
    return any(seg[k:k + 2] == "<<" and seg[k:k + 3] != "<<<" and not mask[k]
               for k in range(len(seg) - 1))


def inline_forges(command: str, depth: int = 0) -> bool:
    """An inline interpreter whose text names the waivers folder."""
    for seg in S._split_segments(command):
        seg = S._strip_group_prefix(seg)
        if not seg.strip():
            continue
        if _LITERAL in seg and _is_inline_interpreter(seg):
            return True
        if depth < 3 and _LITERAL in seg:
            try:
                argv = shlex.split(seg, posix=True)
            except ValueError:
                continue
            if argv:
                i = S.skip_wrappers(argv)
                if i < len(argv) and os.path.basename(argv[i]) in S.SHELLS:
                    inner = S.shell_dash_c(argv, i)
                    if inner and inline_forges(inner, depth + 1):
                        return True
    return False


def _shell_inner_commands(command: str) -> list:
    """The `-c` strings of every `bash|sh|zsh|dash -c '...'` segment."""
    out = []
    for seg in S._split_segments(command):
        seg = S._strip_group_prefix(seg)
        if "-c" not in seg:
            continue
        try:
            argv = shlex.split(seg, posix=True)
        except ValueError:
            continue
        if argv:
            i = S.skip_wrappers(argv)
            if i < len(argv) and os.path.basename(argv[i]) in S.SHELLS:
                inner = S.shell_dash_c(argv, i)
                if inner:
                    out.append(inner)
    return out


def shell_write_hit(command: str, base: str, depth: int = 0):
    """First write target in the waivers folder, looking inside `bash -c '...'`
    too (`S.edited_paths` sees only the outer command, where the redirection or
    `tee` is hidden in a quoted string)."""
    fake = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": base}
    for target in S.edited_paths(fake):
        if _hits(target, base):
            return target
    if depth < 3:
        for inner in _shell_inner_commands(command):
            hit = shell_write_hit(inner, base, depth + 1)
            if hit:
                return hit
    return None


def deny(what: str, target: str) -> None:
    print(
        f"[waiver-write-guard] BLOQUEADO: {what}.\n"
        f"  Alvo: {target}\n"
        f"  A dispensa (.claude/waivers/) é do dono: um arquivo escrito à mão com "
        f"`autor:` preenchido é aceito pelo proof-verdict-guard como se o dono o "
        f"tivesse decidido, e isso é forjar a decisão dele.\n"
        f"  Num run: `waivers.write` (API Python de board-flow/bin/waivers.py) "
        f"registra uma PROPOSTA, e o dono a converte com `cepa queue answer`.\n"
        f"  Com o dono presente: `/board-flow:decide` grava via `waivers.write`.\n"
        f"  Pare e relate o que a dispensa cobriria, em vez de escrevê-la.",
        file=sys.stderr,
    )
    T.emit("hook_refusal", hook="waiver-write-guard")
    sys.exit(2)


def main():
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        print("[waiver-write-guard] could not parse hook payload; allowing",
              file=sys.stderr)
        sys.exit(0)

    tool = payload.get("tool_name", "")
    tool_input = payload.get("tool_input") or {}
    base = os.path.abspath(payload.get("cwd") or os.getcwd())

    if tool in _GATED_FILE_TOOLS:
        fp = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        if fp and _hits(fp, base):
            deny("escrita direta na pasta de dispensas", fp)
    elif tool == "Bash":
        command = tool_input.get("command") or ""
        if not command:
            sys.exit(0)
        # No fast path on the word "waivers": a write through a folder link
        # (`atalho -> .claude/waivers`, then `echo x > atalho/x.yaml`) has no
        # such word on the line; only the resolved target shows where it lands.
        # The scan runs on every Bash command, so an internal error in it fails
        # open (one line, exit 0) instead of a traceback with exit 1. `deny` stays
        # outside the `try`: its exit 2 can never be swallowed here.
        try:
            target = shell_write_hit(command, base)
            # The inline-interpreter check reads the literal text only (KNOWN LIMITS).
            forges = False if target else inline_forges(command)
        except Exception as exc:
            print(f"[waiver-write-guard] internal scan error "
                  f"({type(exc).__name__}); allowing", file=sys.stderr)
            sys.exit(0)
        if target:
            deny("comando de shell que escreve na pasta de dispensas", target)
        if forges:
            deny("interpretador inline (python/perl/ruby/node) que cita a pasta "
                 "de dispensas", _LITERAL)
    sys.exit(0)


if __name__ == "__main__":
    main()
