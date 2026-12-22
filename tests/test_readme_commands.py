#!/usr/bin/env python3
# repo-wide check
"""Every command README.md teaches is one the `cepa` launcher accepts.

No third-party deps — run with `python3 tests/test_readme_commands.py`.

The README kept teaching a command the launcher had already refused. Proofs:

  - every `cepa <word>` cited in inline code or in a shell block is asked to the
    real launcher as `cepa help <word>` (a stub claude binary, so no session can
    open); `cepa <flag>` is not a subcommand and is not asked;
  - the word after `cepa run` is a subcommand that `cepa help run` lists, or the
    placeholder queue `my-queue`;
  - no `cepa-<sub>` naming a script of common/bin appears anywhere, shims
    included, except as part of a file name (docs/cepa-until.md);
  - the two refused aliases may be cited only in a sentence that says they are
    refused, and the launcher really refuses them;
  - every plugin of the marketplace is named;
  - the checker itself, on synthetic text.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"
BIN = REPO / "common" / "bin"
CEPA = BIN / "cepa"
MARKETPLACE = REPO / ".claude-plugin" / "marketplace.json"

SUBS = sorted((p.name[len("cepa-"):] for p in BIN.glob("cepa-*")), key=len, reverse=True)
# Followed by a file extension it is a file name, not a command.
HYPHENATED = re.compile(r"(?<![\w.-])cepa-(?:%s)(?![\w-]|\.\w)" % "|".join(map(re.escape, SUBS)))
# `cepa <word>`, also by path (~/cepa/common/bin/cepa <word>).
CITED = re.compile(r"(?<![\w.@-])cepa[ \t]+([^\s`]+)(?=(?:[ \t]+([^\s`]+))?)")
FENCE = re.compile(r"^[ \t]*```[ \t]*(\w*)[^\n]*\n(.*?)^[ \t]*```", re.M | re.S)
INLINE = re.compile(r"`([^`]+)`")
SHELL = ("sh", "bash", "shell", "zsh", "console")
REFUSED = ("intencao", "modos")
QUEUES = ("my-queue",)  # placeholder queue names README may use after `cepa run`

FAILURES = []
ANSWERS = {}


def check(name, ok, detail=""):
    print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print("       " + detail.replace("\n", "\n       "))


def line_of(text, pos):
    return text.count("\n", 0, pos) + 1


def blank(match):
    """Same length and same line breaks, no content."""
    return re.sub(r"[^\n]", " ", match.group())


def code_spans(text):
    """(offset, code) of every shell block and inline code span."""
    for m in FENCE.finditer(text):
        if m.group(1) in SHELL:
            yield m.start(2), m.group(2)
    prose = FENCE.sub(blank, text)
    for m in INLINE.finditer(prose):
        yield m.start(1), m.group(1)


def citations(text):
    """(offset, word, next word or "") of every `cepa <word>` cited as a command."""
    for start, code in code_spans(text):
        for m in CITED.finditer(code):
            word = m.group(1).rstrip(".,;:)")
            if word and not word.startswith(("-", "#", "<")):
                yield start + m.start(), word, (m.group(2) or "").rstrip(".,;:)")


def sentence_at(text, pos):
    begin = max([0] + [m.end() for m in re.finditer(r"[.!?]\s+|\n\s*\n", text[:pos])])
    end = re.compile(r"[.!?](?=\s|$)|\n\s*\n").search(text, pos)
    return text[begin:end.end() if end else len(text)]


def run_cepa(args, root):
    """(exit code, output) of the real launcher, unable to open a session."""
    if args not in ANSWERS:
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("HERDR", "CEPA_", "CLAUDE"))}
        env.update(HOME=str(root), CEPA_PREFLIGHT="off",
                   CEPA_WT_CLAUDE_BIN=str(root / "claude-stub"),
                   CEPA_TELEMETRY_DIR=str(root / "telemetry"),
                   CEPA_FEEDBACK_DIR=str(root / "feedback"),
                   PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.run([str(CEPA), *args], cwd=root, env=env, capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL)
        ANSWERS[args] = p.returncode, (p.stdout + p.stderr).strip()
    return ANSWERS[args]


def run_subcommands(root):
    """The names under "subcommands:" in `cepa help run`."""
    out = run_cepa(("help", "run"), root)[1]
    block = out.partition("\nsubcommands:\n")[2].partition("\n\n")[0]
    return tuple(re.findall(r"^  ([a-z][\w-]*)", block, re.M))


def offences(text, root):
    """(how many commands were cited, ["line N: command: why"])."""
    found, total = [], 0
    for m in HYPHENATED.finditer(text):
        found.append(f"line {line_of(text, m.start())}: {m.group()}: written with a hyphen")
    for pos, word, second in citations(text):
        total += 1
        where = f"line {line_of(text, pos)}: cepa {word}"
        if word in REFUSED:
            if "refused" not in sentence_at(text, pos):
                found.append(f"{where}: refused alias, and the sentence does not say so")
            continue
        code, out = run_cepa(("help",) if word == "help" else ("help", word), root)
        if code != 0:
            found.append(f"{where}: the launcher refuses it (exit {code}): {out.splitlines()[0] if out else ''}")
        elif word == "run" and second and not second.startswith(("-", "#", "<", "[")):
            if second not in QUEUES + run_subcommands(root):
                found.append(f"{where} {second}: neither a subcommand of `cepa run` nor a placeholder queue")
    return total, found


def test_checker(root):
    bad = {
        "inline `cepa until`": "Run `cepa until my-queue` now.\n",
        "shell block `cepa until`": "```sh\n~/cepa/common/bin/cepa until x\n```\n",
        "inline `cepa-until`": "Run `cepa-until x` now.\n",
        "`cepa-until` by path": "```sh\n~/cepa/common/bin/cepa-until x\n```\n",
        "`cepa-until` in prose": "Then cepa-until waits.\n",
        "`cepa bogus`": "Run `cepa bogus` now.\n",
        "`cepa run decidx`": "Run `cepa run decidx <queue>/<run>` now.\n",
        "indented shell block": "1. Do:\n\n   ```sh\n   cepa until x\n   ```\n",
        "refused alias taught": "Run `cepa intencao` now. Others are refused.\n",
    }
    for name, text in bad.items():
        _, found = offences(text, root)
        check(f"checker catches {name}", len(found) == 1, f"got {found}")
    good = ("`cepa run my-queue`, `cepa --mode discovery`, [docs/cepa-until.md](docs/cepa-until.md),\n"
            "`cepa help`. The alias `cepa modos` is refused.\n\n"
            "```sh\ngit clone x ~/cepa\n~/cepa/common/bin/cepa run my-queue   # a comment\n```\n")
    total, found = offences(good, root)
    check("checker accepts valid text", total == 4 and not found, f"{total} cited, {found}")


def test_refused_aliases(root):
    for word, new in (("intencao", "intent"), ("modos", "modes")):
        code, out = run_cepa((word,), root)
        check(f"launcher refuses `cepa {word}`", code != 0 and f"cepa {new}" in out,
              f"exit {code}: {out}")


def test_readme(root):
    text = README.read_text()
    total, found = offences(text, root)
    check(f"README cites at least one command ({total} found)", total > 0)
    check("every command README cites is accepted", not found, "\n".join(found))
    names = [p["name"] for p in json.loads(MARKETPLACE.read_text())["plugins"]]
    missing = [n for n in names if f"`{n}`" not in text]
    check(f"README names every plugin of the marketplace ({len(names)})",
          names and not missing, f"not named: {missing}")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp).resolve()
        stub = root / "claude-stub"
        stub.write_text(f'#!/bin/sh\ntouch "{root}/session-opened"\nexit 1\n')
        stub.chmod(0o755)
        test_checker(root)
        test_refused_aliases(root)
        test_readme(root)
        check("no session was opened", not (root / "session-opened").exists())
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
