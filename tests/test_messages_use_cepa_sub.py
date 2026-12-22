#!/usr/bin/env python3
# repo-wide check
"""Every command cepa prints is written `cepa <sub>`, never `cepa-<sub>`.

No third-party deps — run with `python3 tests/test_messages_use_cepa_sub.py`.

The launcher `common/bin/cepa` is the one command the owner has to remember
(fb-20261126-2), and the next-step sentences said `cepa-run decide`. Three
proofs, plus one for the scanner itself:

  - every string in the Python of each plugin's bin/ and hooks/ (docstrings
    aside), every line of the launcher and of bin/install.sh (comments aside),
    the code of the compass panel (comments aside), the plugin descriptions and
    the command descriptions of the `/` menu are scanned for `cepa-<subcommand>`, including the old names plan / until /
    until-digest and a name completed at run time (`cepa-{}`, `"cepa-" + x`);
  - the real `--help` of every subcommand, nested ones too, run through the
    launcher;
  - a few real next-step and error outputs.

What is allowed to keep the hyphen is machine-read (a file name, an agent id, a
tag another program matches), listed in ALLOW with the reason. An entry that
matches nothing fails.
"""

import ast
import json
import os
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
BIN = REPO / "common" / "bin"
CEPA = BIN / "cepa"
OLD_NAMES = {"plan", "until", "until-digest"}  # transition shims, not commands
SUBS = sorted({p.name[len("cepa-"):] for p in BIN.glob("cepa-*")} | OLD_NAMES,
              key=len, reverse=True)
# Not preceded by a path, a dot or a hyphen (an ellipsis or a `\n` escape does
# not count), not followed by more name or by a file extension. After `cepa-`, a
# placeholder, a variable, a concatenation or the end of the string completes
# the name, and so does a generic `<subcommand>` or `*`.
HYPHENATED = re.compile(
    r"""(?:(?<![\w./-])|(?<=\.\.\.)|(?<=\\[ntr]))cepa-"""
    r"""(?:(?:%s)(?![\w-])(?!\.\w)|\{\w*\}|%%(?:\(\w+\))?[sr]|\$"""
    r"""|<[^<>\s]+>|\*|(?=["'`]\s*[+$])|\Z)""" % "|".join(SUBS))

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {str(detail)[:1500]}")
        FAILURES.append(name)


# (file, how the string is used, pattern, reason). The pattern has to cover the
# hyphenated name; `usage` is what `usage_of` returns for the string.
ALLOW = [
    ("common/bin/cepa-run", "default:agent", r"^cepa-until$",
     "herdr agent id"),
    ("common/bin/cepa-run", "str", r"(?<=:app=)cepa-until",
     "herdr agent id in the OSC 7501 report (regex lookbehind, never prose)"),
    ("common/bin/cepa-run", "after:--target", r"^cepa-until$",
     "feedback target, a key in the feedback ledger"),
    ("common/bin/cepa-run", "assign:tag", r"^cepa-until \{\} \{\}$",
     "stash tag, matched by its text"),
    ("common/bin/cepa-run", "assign:CUT_RULE", r"`cepa-queue finish \.\.\. ",
     "prompt to the item's agent, not printed to the owner"),
    ("common/hooks/_clihelp.py", "str", r"^\^cepa-\{\}",
     "regex that strips the `cepa-x —` prefix of a docstring line"),
    ("common/bin/cepa-prove", "assign:HERDR_AGENT", r"^cepa-prove$",
     "herdr agent id"),
    ("common/hooks/proof-isolate-guard.py", "str", r"(?<![\w`])cepa-isolate(?= -- )",
     "literal command prefix proof agents run, documented in their agent files"),
    ("common/hooks/proof-isolate-guard.py", "match", r"^cepa-isolate$",
     "program name of the command being inspected"),
    ("common/hooks/_state.py", "dictkey", r"^cepa-feedback$",
     "name of a directory in .claude/"),
    # The state catalogue names the script that writes each deposit. Only these
    # phrases, and only in a value of CATALOGUE / DEPOSITS; none is printed.
    ("common/hooks/_state.py", "catalogue", r"^cepa-(queue|intent|doctor)(?= )",
     "writer named first"),
    ("common/hooks/_state.py", "catalogue", r"runs? do cepa-until(?=$|\))",
     "writer of a run record"),
    ("common/hooks/_state.py", "catalogue", r"`cepa-queue finish --status done`",
     "who reads the quick check"),
    ("common/hooks/_state.py", "catalogue", r"lida por cepa-doctor(?=\)$)",
     "who reads the live folder"),
]


# (file, pattern, reason), for the shell scripts.
SHELL_ALLOW = [
    ("common/bin/cepa", r's/\^cepa-\$_name ',
     "sed expression that strips the `cepa-x —` prefix of a help line"),
]

# (file, pattern, reason), for the compass panel (TypeScript).
TS_ALLOW = [
    ("compass/hooks/register.tsx", r"process\.run\(\['cepa-modes'",
     "name of the program the panel executes"),
]

# A comment, or something that keeps `//` and `/*` from opening one: an escape
# or a string. Quotes end with their line; a template literal may span lines.
TS_TOKEN = re.compile(r"""(?P<comment>(?<!:)//[^\n]*|/\*.*?\*/)"""
                      r"""|\\.|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*\""""
                      r"""|`(?:\\.|[^`\\])*`""", re.S)


def covering_entries(rel, line, hit, allow):
    """Indexes of the (file, pattern, reason) entries whose match covers `hit`."""
    return [i for i, (file, pattern, _why) in enumerate(allow)
            if file == rel
            and any(m.start() <= hit.start() and hit.end() <= m.end()
                    for m in re.finditer(pattern, line))]


def scan_ts(rel, source, allow, used):
    """Offending `file:line: line` of one TS/TSX source: whatever is not a
    comment, so quoted strings and JSX text alike."""
    code = TS_TOKEN.sub(
        lambda m: "\n" * m.group().count("\n") if m.group("comment") else m.group(),
        source)
    found = []
    for n, line in enumerate(code.split("\n"), 1):
        for hit in HYPHENATED.finditer(line):
            covering = covering_entries(rel, line, hit, allow)
            if covering:
                used.update(covering)
            else:
                found.append(f"{rel}:{n}: {line.strip()}")
    return found


def usage_of(node, parents):
    """How the program uses this string, from the node around it."""
    p = parents.get(node)
    top = parents.get(p) if isinstance(p, ast.Tuple) else p
    if isinstance(top, ast.Dict) and node not in top.keys:
        owner = parents.get(top)
        if isinstance(owner, ast.Assign) \
                and ast.unparse(owner.targets[0]) in ("CATALOGUE", "DEPOSITS"):
            return "catalogue"
    if isinstance(p, ast.Call) and ast.unparse(p.func).split(".")[-1] \
            in ("startswith", "removeprefix", "len"):
        return "prefix"
    if isinstance(p, ast.BinOp) and isinstance(p.op, ast.Div):
        return "path"
    if isinstance(p, ast.Call) and ast.unparse(p.func) == "os.path.join":
        return "path"
    if isinstance(p, ast.Compare):
        return "match"
    if isinstance(p, ast.arguments):
        args = p.posonlyargs + p.args
        for arg, default in zip(args[len(args) - len(p.defaults):], p.defaults):
            if default is node:
                return f"default:{arg.arg}"
    if isinstance(p, ast.Assign) and isinstance(p.targets[0], ast.Name):
        return f"assign:{p.targets[0].id}"
    if isinstance(p, ast.List):
        i = p.elts.index(node)
        if i and isinstance(p.elts[i - 1], ast.Constant):
            return f"after:{p.elts[i - 1].value}"
    if isinstance(p, ast.Dict) and node in p.keys:
        return "dictkey"
    return "str"


def strings_of(source):
    """(line, usage, text) of each string that is not a docstring. An f-string
    is one text, with `{}` where a value goes."""
    tree = ast.parse(source)
    parents = {c: p for p in ast.walk(tree) for c in ast.iter_child_nodes(p)}
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            if isinstance(parents.get(node), ast.FormattedValue):
                continue  # a format spec
            text = "".join(v.value if isinstance(v, ast.Constant) else "{}"
                           for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)):
            if isinstance(parents.get(node), (ast.JoinedStr, ast.Expr)):
                continue  # piece of an f-string, or docstring
            text = node.value
            if isinstance(text, bytes):
                text = text.decode("utf-8", "replace")
        else:
            continue
        yield node.lineno, usage_of(node, parents), text


def scan(rel, source, allow, used):
    """Offending `file:line: excerpt` of one Python source; marks in `used` the
    indexes of the allowlist entries that covered something."""
    found = []
    for line, usage, text in strings_of(source):
        for hit in HYPHENATED.finditer(text):
            # A bare name used as a path or compared against is never printed.
            # Not so trusted in proof-isolate-guard.py, which tells agents what
            # to type: each bare name there has to be justified in ALLOW.
            if usage in ("path", "match", "prefix") and hit.group() == text \
                    and rel != "common/hooks/proof-isolate-guard.py":
                continue
            covering = [
                i for i, (file, how, pattern, _why) in enumerate(allow)
                if file == rel and how == usage
                and any(m.start() <= hit.start() and hit.end() <= m.end()
                        for m in re.finditer(pattern, text, re.S))]
            if covering:
                used.update(covering)
                continue
            around = text[max(0, hit.start() - 40):hit.end() + 40]
            found.append(f"{rel}:{line}: [{usage}] {around!r}")
    return found


def scan_shell(rel, source, allow=(), used=None):
    """Offending `file:line: line` of a shell script: every line that is not a
    comment. Inside a heredoc a `#` line is text, so it counts."""
    found, end = [], None
    for n, line in enumerate(source.splitlines(), 1):
        if end is None:
            if line.lstrip().startswith("#"):
                continue
            opening = re.search(r"""(?<!<)<<(?!<)-?\s*\\?["']?([A-Za-z_]\w*)""", line)
            end = opening.group(1) if opening else None
        elif line.strip() == end:
            end = None
        for hit in HYPHENATED.finditer(line):
            covering = covering_entries(rel, line, hit, allow)
            if covering:
                used.update(covering)
            else:
                found.append(f"{rel}:{n}: {line.strip()}")
    return found


def descriptions():
    """(where, text) of each `description` Claude Code shows: the plugin screen
    and, from the one-line frontmatter field of each command, the `/` menu."""
    def walk(rel, node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "description" and isinstance(value, str):
                    yield f"{rel} {node.get('name', 'metadata')}", value
                else:
                    yield from walk(rel, value)
        elif isinstance(node, list):
            for value in node:
                yield from walk(rel, value)

    for path in [REPO / ".claude-plugin" / "marketplace.json",
                 *sorted(REPO.glob("*/.claude-plugin/plugin.json"))]:
        yield from walk(path.relative_to(REPO).as_posix(),
                        json.loads(path.read_text(encoding="utf-8")))
    for path in sorted(REPO.glob("*/commands/*.md")):
        head = re.match(r"---\n(.*?)\n---\n", path.read_text(encoding="utf-8"), re.S)
        line = head and re.search(r"^description:[ \t]*(.*)$", head.group(1), re.M)
        if line:
            yield f"{path.relative_to(REPO).as_posix()} command", line.group(1)


def scan_text(where, text):
    return [f"{where}: {text[max(0, m.start() - 40):m.end() + 40]!r}"
            for m in HYPHENATED.finditer(text)]


def shipped_python():
    for d in sorted([*REPO.glob("*/bin"), *REPO.glob("*/hooks")]):
        for path in sorted(d.iterdir()):
            if not path.is_file() or path.suffix not in ("", ".py"):
                continue
            source = path.read_text(encoding="utf-8")
            if path.suffix == ".py" or "python" in source.split("\n", 1)[0]:
                yield path.relative_to(REPO).as_posix(), source


def test_scanner():
    def hits(source, allow=()):
        return scan("x.py", source, list(allow), set())

    for label, source in [
        ("a next step", 'print("answer with: cepa-run decide q")'),
        ("an old name", 'print("o cepa-until recusa")'),
        ("inside an f-string", 'print(f"run cepa-queue {x}")'),
        ("a name completed by an f-string", 'print(f"cepa-{sub}: failed")'),
        ("a bare title", 'print(color("bold", "cepa-run"))'),
        ("a JSON value", 'd = {"comando": "cepa-run pending"}'),
    ]:
        check(f"the scanner flags {label}", len(hits(source)) == 1, hits(source))
    for label, source in [
        ("a docstring", 'def f():\n    "see cepa-run"\n'),
        ("a comment", "# cepa-run\n"),
        ("a path operand", 'p = HERE / "cepa-run"'),
        ("os.path.join", 'p = os.path.join(d, "cepa-run")'),
        ("a ps match", 'ok = "cepa-run" in out'),
        ("a full path", 'print("python3 common/bin/cepa-run")'),
        ("the new form", 'print("cepa run decide")'),
    ]:
        check(f"the scanner accepts {label}", not hits(source), hits(source))
    entry = ("x.py", "assign:AGENT", r"^cepa-run$", "why")
    used = set()
    check("the scanner accepts an allowlisted string and marks the entry",
          not scan("x.py", 'AGENT = "cepa-run"', [entry], used) and used == {0}, used)
    check("the entry does not cover another use of the same text",
          hits('print("cepa-run")', [entry]))
    check("the shell scan flags a printed line and skips a comment",
          len(scan_shell("s", '# cepa-run\necho "run cepa-run x"\n')) == 1)
    for label, source in [
        ("a heredoc line, `#` included", "cat <<EOF\n# cepa-run\nEOF\n"),
        ("a continuation line", 'echo "a" \\\n  "cepa-run x"\n'),
        ("a variable holding a message", 'MSG="rode cepa-run"\n'),
        ("a name after a printf escape", "printf '\\ncepa-run'\n"),
        ("a name completed by a variable", 'echo "cepa-$sub"\n'),
    ]:
        check(f"the shell scan flags {label}", len(scan_shell("s", source)) == 1,
              scan_shell("s", source))
    check("the shell scan accepts a path and resumes comments after a heredoc",
          not scan_shell("s", 'D="$DIR/cepa-doctor"\ncat <<EOF\nx\nEOF\n# cepa-run\n'))
    for label, source in [
        ("a concatenated name", 'x = "cepa-" + sub'),
        ("a %-completed name", 'x = "cepa-%s" % sub'),
        ("bytes", 'x = b"rode cepa-run"'),
        ("a name after an ellipsis", 'x = "wait...cepa-run"'),
    ]:
        check(f"the scanner flags {label}", len(hits(source)) == 1, hits(source))
    check("the scanner accepts the bare prefix used to cut file names",
          not hits('a = n.startswith("cepa-")\nb = n[len("cepa-"):]'))
    writer = ("x.py", "catalogue", r"^cepa-queue(?= )", "w")
    check("a catalogue entry frees the writer's name, not the sentence",
          len(hits('CATALOGUE = {"q": (None, "cepa-queue (cepa-run x)")}', [writer])) == 1
          and len(hits('M = {"q": "cepa-queue x"}', [writer])) == 1)
    check("the description scan flags a command and accepts a path",
          len(scan_text("d", "run cepa-run or common/bin/cepa-dor")) == 1)
    check("a sentence compared against is still flagged",
          hits('a = b == "rode cepa-run"'))
    check("a file name with an extension is accepted",
          not hits('print("see cepa-run.py")'))
    check("an allowlist entry frees only the span it covers",
          len(scan("x.py", 'A = "cepa-run cepa-queue"',
                   [("x.py", "assign:A", r"^cepa-run", "w")], set())) == 1)
    check("a name followed by a hyphen is another name",
          not hits('print("cepa-run-x")'))
    used = set()
    check("a TS allowlist entry frees every occurrence on the line",
          not scan_ts("x.ts", "g('cepa-run'); g('cepa-run')",
                      [("x.ts", r"'cepa-run'", "w")], used) and used == {0})
    check("a TS allowlist entry frees only the span it covers",
          len(scan_ts("x.ts", "f('cepa-run cepa-queue')",
                      [("x.ts", r"'cepa-run", "w")], set())) == 1)
    check("an escaped slash does not open a TS comment",
          len(scan_ts("x.ts", "const r = /a\\//; f('cepa-run')", [], set())) == 1)
    check("a `#` line that mentions echo is still a comment",
          not scan_shell("s", "# echo cepa-run\n"))
    for form in ("cepa-<subcomando>", "cepa-<sub>", "cepa-*"):
        check(f"the scanner flags the generic form {form}",
              len(hits(f'print("use {form}")')) == 1, hits(f'print("use {form}")'))
        check(f"the shell scan flags the generic form {form}",
              len(scan_shell("s", f'echo "use {form}"\n')) == 1,
              scan_shell("s", f'echo "use {form}"\n'))
    check("the scanner accepts a generic form after a path",
          not hits('print("common/bin/cepa-<subcommand> common/bin/cepa-*")')
          and not scan_shell("s", 'ls "$DIR"/cepa-* common/bin/cepa-<subcommand>\n'))
    check("the Python scan reads every shipped folder",
          {"common/bin/cepa-run", "common/hooks/_modes.py", "maestro/bin/maestro-programs",
           "build-hex/hooks/proof-verdict-guard.py", "board-flow/bin/waivers.py"}
          <= {r for r, _ in shipped_python()})
    check("the Python scan reads the folders outside the build teams",
          any(r.startswith("review-gate/hooks/") for r, _ in shipped_python()))


def test_scanner_edges():
    def hits(source, allow=()):
        return scan("x.py", source, list(allow), set())

    def sh(source):
        return scan_shell("s", source)

    for e in ("\\t", "\\r"):
        check(f"the shell scan flags a name after the escape {e}",
              len(sh(f"printf '{e}cepa-run'\n")) == 1)
    check("the scanner flags %(name)s and %r completions",
          len(hits('x = "cepa-%(s)s" % d')) == 1 and len(hits('x = "cepa-%r" % s')) == 1)
    check("the shell scan flags a quoted prefix followed by a variable",
          len(sh('echo "cepa-"$sub\n')) == 1)
    check("an allowlist entry of another file frees nothing",
          len(scan_ts("x.ts", "f('cepa-run')", [("y.ts", "cepa-run", "w")], set())) == 1
          and len(hits('print("cepa-run")', [("y.py", "str", "cepa-run", "w")])) == 1)
    check("the scanner accepts the prefix given to removeprefix",
          not hits('a = n.removeprefix("cepa-")'))
    for opening, closing in (("<<-EOF", "\tEOF"), ("<<'EOF'", "EOF"), ('<<"EOF"', "EOF"),
                             ("<<\\EOF", "EOF")):
        check(f"the shell scan reads and closes a heredoc opened by {opening}",
              len(sh(f"cat {opening}\n# cepa-run\n{closing}\n# cepa-run\n")) == 1)
    check("a here-string does not open a heredoc",
          not sh("read x <<<word\n# cepa-run\n"))
    check("an indented shell line starting with `#` is a comment",
          not sh("  # cepa-run\n"))
    check("the Python scan reads every folder that has Python",
          {"board-flow/bin", "build-hex/bin", "build-hex/hooks", "build-solo/bin",
           "build-team/bin", "build-team/hooks", "common/bin", "common/hooks",
           "design/hooks", "discovery/hooks", "docs-topology/hooks", "maestro/bin",
           "marketing/hooks", "review-gate/hooks"}
          <= {r.rsplit("/", 1)[0] for r, _ in shipped_python()})
    check("the scanner accepts a longer word, a dot or hyphen before, more name after",
          not hits('print("xcepa-run .cepa-run --cepa-run cepa-running")'))
    for q in ("'", '"', "`"):
        check(f"slashes inside a {q} string do not open a TS comment",
              len(scan_ts("x.ts", f"f({q}a // b{q}, cepa-run)", [], set())) == 1)


def test_ts_scanner():
    def hits(source, allow=()):
        return scan_ts("x.tsx", source, list(allow), set())

    for label, source in [
        ("a quoted string", "const a = 'cepa-until parado'"),
        ("a template literal", "const a = `cepa-until ${q}: fim`"),
        ("JSX text", "<Text>Grave com cepa-intent write.</Text>"),
        ("text after a `//` inside a string", "open('http://x', 'cepa-run decide')"),
        ("text after a bare URL in JSX", "<Text>http://x cepa-run</Text>"),
        ("a name after a newline escape", r"const a = 'x\ncepa-run'"),
        ("a template completed by a value", "const a = `cepa-${x}`"),
        ("a concatenated name", "const a = 'cepa-' + x"),
    ]:
        check(f"the TS scanner flags {label}", len(hits(source)) == 1, hits(source))
    for label, source in [
        ("a line comment", "x() // cepa-run"),
        ("a block comment", "/* one\n cepa-queue\n*/"),
        ("a JSX comment", "{/* cepa-run */}"),
    ]:
        check(f"the TS scanner accepts {label}", not hits(source), hits(source))
    check("the TS scanner reports the line after a block comment",
          hits("/*\n*/\n'cepa-run'")[0].startswith("x.tsx:3:"))
    entry = ("x.tsx", r"run\(\['cepa-modes'", "why")
    used = set()
    check("the TS allowlist covers the program name and nothing else",
          not scan_ts("x.tsx", "run(['cepa-modes'])", [entry], used) and used == {0}
          and hits("<Text>cepa-modes</Text>", [entry]), used)


def test_compass():
    used, found, seen = set(), [], []
    for path in sorted((REPO / "compass" / "hooks").glob("*.ts*")):
        if path.name.endswith(".test.tsx"):
            continue
        rel = path.relative_to(REPO).as_posix()
        seen.append(path.name)
        found += scan_ts(rel, path.read_text(encoding="utf-8"), TS_ALLOW, used)
    check("the scan read the compass panel", {"register.tsx", "until.ts"} <= set(seen), seen)
    check("no text of the compass panel says `cepa-<sub>`", not found, "\n".join(found))
    stale = [TS_ALLOW[i][:2] for i in range(len(TS_ALLOW)) if i not in used]
    check("every TS allowlist entry still covers something", not stale, stale)


def test_sources():
    used, found, seen = set(), [], 0
    for rel, source in shipped_python():
        seen += 1
        found += scan(rel, source, ALLOW, used)
    check("the scan read the shipped Python", seen > 40, seen)
    check("no string in the shipped Python says `cepa-<sub>`", not found,
          "\n".join(found))
    shell_used = set()
    for path in (CEPA, REPO / "bin" / "install.sh"):
        rel = path.relative_to(REPO).as_posix()
        shell = scan_shell(rel, path.read_text(encoding="utf-8"),
                           SHELL_ALLOW, shell_used)
        check(f"no line of {rel} says `cepa-<sub>`", not shell, "\n".join(shell))
    check("every shell allowlist entry still covers something",
          shell_used == set(range(len(SHELL_ALLOW))), shell_used)
    shown = list(descriptions())
    check("the scan read the plugin descriptions",
          sum(not w.endswith(" command") for w, _ in shown) > 20, len(shown))
    commands = {w.split(" ")[0]: t for w, t in shown if w.endswith(" command")}
    expected = {"board-flow", "build-hex", "build-solo", "build-team", "common",
                "design", "discovery", "docs-topology", "maestro", "marketing",
                "review-gate"}
    found_folders = {w.split("/", 1)[0] for w in commands}
    check("the scan read the command descriptions, each on one line",
          expected <= found_folders
          and {"common/commands/run-review.md", "common/commands/whereami.md",
               "maestro/commands/run.md"} <= set(commands)
          and all(t.strip() not in ("", "|", ">", "|-", ">-") for t in commands.values()),
          commands)
    bad = [hit for where, text in shown for hit in scan_text(where, text)]
    check("no plugin or command description says `cepa-<sub>`", not bad, "\n".join(bad))
    stale = [ALLOW[i][:3] for i in range(len(ALLOW)) if i not in used]
    check("every allowlist entry still covers something", not stale, stale)


# ── real output ─────────────────────────────────────────────────────────────

def sandbox(root):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith(("HERDR", "CEPA_", "CLAUDE"))
           and k not in ("NO_COLOR", "TMUX")}
    env.update(HOME=str(root / "home"), COLUMNS="100", CEPA_PREFLIGHT="off",
               CEPA_TELEMETRY_DIR=str(root / "telemetry"),
               CEPA_FEEDBACK_DIR=str(root / "feedback"),
               PYTHONDONTWRITEBYTECODE="1")
    repo = root / "repo"
    repo.mkdir()
    (root / "home").mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True, env=env)
    return repo, env


def cepa(args, repo, env):
    p = subprocess.run([str(CEPA), *args], cwd=repo, env=env, capture_output=True,
                       text=True, timeout=120, stdin=subprocess.DEVNULL)
    return p.returncode, p.stdout + p.stderr


def listed_subcommands(text):
    """Names in the `subcommands:` block of a help, or in `ACTION is one of`."""
    block = re.search(r"^subcommands:\n(.*?)(?:\n\n|\Z)", text, re.S | re.M)
    if block:
        return re.findall(r"^(?:  | {4})([a-z][\w-]*)(?:\s{2,}|$)", block.group(1), re.M)
    block = re.search(r"^ACTION is one of.*?\n(.*?)(?:\n\n|\Z)", text, re.S | re.M)
    if block:
        return re.findall(r"^  ([a-z]+)", block.group(1), re.M)
    return []


def test_help(repo, env):
    roots = sorted(s for s in SUBS if s not in OLD_NAMES)
    level = [[], *([s] for s in roots)]
    seen, bad, broken = [], [], []
    with ThreadPoolExecutor(8) as pool:
        while level:
            results = list(pool.map(lambda c: cepa([*c, "--help"], repo, env), level))
            deeper = []
            for command, (code, out) in zip(level, results):
                label = " ".join(["cepa", *command])
                seen.append(label)
                if code != 0:
                    broken.append(f"{label}: exit {code}: {out[:200]}")
                bad += [f"{label}: {line.strip()}" for line in out.splitlines()
                        if HYPHENATED.search(line)]
                if command:
                    deeper += [[*command, n] for n in listed_subcommands(out)]
            level = deeper
    for label in ("cepa run decide", "cepa run digest", "cepa queue write",
                  "cepa intent write", "cepa metrics scorecard"):
        check(f"help walk reached `{label}`", label in seen, seen)
    check("every --help exits 0", not broken, "\n".join(broken))
    check("no --help says `cepa-<sub>`", not bad, "\n".join(bad))


def test_outputs(repo, env):
    r = ["--repo", str(repo)]
    cases = [
        (["run", "--for", "1h", *r], "cepa run: missing the queue name"),
        (["run", "nothing", "--for", "1h", *r], "cepa run: "),
        (["run", "decide", "a/b/c", *r], "cepa run decide: "),
        (["run", "land", "nonsense", *r], "cepa run land: "),
        (["queue", "status", *r], ""),
        (["queue", "status", "nothing", *r], ""),
        (["intent", "step", "x"], "cepa intent"),
        (["modes", "--exit"], "cepa modes --exit exploration"),
        (["doctor", *r], "# cepa doctor"),
    ]
    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(lambda c: cepa(c[0], repo, env), cases))
    for (args, expected), (_code, out) in zip(cases, results):
        label = "cepa " + " ".join(a for a in args if a not in r)
        check(f"`{label}` answers in the `cepa <sub>` form",
              out.strip() and expected in out and not HYPHENATED.search(out), out)


def main():
    test_scanner()
    test_scanner_edges()
    test_sources()
    test_ts_scanner()
    test_compass()
    with tempfile.TemporaryDirectory() as tmp:
        repo, env = sandbox(Path(tmp).resolve())
        test_help(repo, env)
        test_outputs(repo, env)
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        sys.exit(1)
    print("\nall ok")


if __name__ == "__main__":
    main()
