#!/usr/bin/env python3
# repo-wide check
"""Every command cepa prints is written `cepa <sub>`, never `cepa-<sub>`.

No third-party deps — run with `python3 tests/test_messages_use_cepa_sub.py`.

The launcher `common/bin/cepa` is the one command the owner has to remember
(fb-20261126-2), and the next-step sentences said `cepa-run decide`. Three
proofs, plus one for the scanner itself:

  - every string in the shipped Python (docstrings aside), every printed line
    of the launcher and the code of the compass panel (comments aside) is scanned for `cepa-<subcommand>`, including the old names
    plan / until / until-digest and a name completed by an f-string;
  - the real `--help` of every subcommand, nested ones too, run through the
    launcher;
  - a few real next-step and error outputs.

What is allowed to keep the hyphen is machine-read (a file name, an agent id, a
tag another program matches), listed in ALLOW with the reason. An entry that
matches nothing fails.
"""

import ast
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
# Not preceded by a path, a dot or a hyphen, not followed by more name or by a
# file extension. `{}` is a piece of an f-string that completes the name.
HYPHENATED = re.compile(r"(?<![\w./-])cepa-(?:(?:%s)(?![\w-])(?!\.\w)|\{\})"
                        % "|".join(SUBS))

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
    ("common/hooks/_state.py", "str",
     r"^(o registro de um run do cepa-until|cepa-(queue|intent|doctor) .*"
     r"|/common:feedback .*|o dono \(declara o comando do quick check.*"
     r"|.*lida por cepa-doctor\))$",
     "state catalogue: names the script that writes each deposit"),
]


# (file, pattern, reason), for the compass panel (TypeScript).
TS_ALLOW = [
    ("compass/hooks/register.tsx", r"process\.run\(\['cepa-modes'",
     "name of the program the panel executes"),
]

# A comment, or something that keeps `//` and `/*` from opening one: an escape
# or a string. Quotes end with their line; a template literal may span lines.
TS_TOKEN = re.compile(r"""(?P<comment>//[^\n]*|/\*.*?\*/)"""
                      r"""|\\.|'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*\""""
                      r"""|`(?:\\.|[^`\\])*`""", re.S)


def scan_ts(rel, source, allow, used):
    """Offending `file:line: line` of one TS/TSX source: whatever is not a
    comment, so quoted strings and JSX text alike."""
    code = TS_TOKEN.sub(
        lambda m: "\n" * m.group().count("\n") if m.group("comment") else m.group(),
        source)
    found = []
    for n, line in enumerate(code.split("\n"), 1):
        for hit in HYPHENATED.finditer(line):
            covering = [
                i for i, (file, pattern, _why) in enumerate(allow)
                if file == rel
                and any(m.start() <= hit.start() and hit.end() <= m.end()
                        for m in re.finditer(pattern, line))]
            if covering:
                used.update(covering)
            else:
                found.append(f"{rel}:{n}: {line.strip()}")
    return found


def usage_of(node, parents):
    """How the program uses this string, from the node around it."""
    p = parents.get(node)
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
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if isinstance(parents.get(node), (ast.JoinedStr, ast.Expr)):
                continue  # piece of an f-string, or docstring
            text = node.value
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
            if usage in ("path", "match") and hit.group() == text \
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


def scan_shell(rel, source):
    """Printed lines (echo / printf) of a shell script."""
    return [f"{rel}:{n}: {line.strip()}"
            for n, line in enumerate(source.splitlines(), 1)
            if not line.lstrip().startswith("#")
            and re.search(r"\b(echo|printf)\b", line) and HYPHENATED.search(line)]


def shipped_python():
    dirs = [BIN, REPO / "common" / "hooks", REPO / "board-flow" / "bin",
            REPO / "maestro" / "bin",
            *REPO.glob("build-*/bin"), *REPO.glob("build-*/hooks")]
    for d in dirs:
        for path in sorted(d.iterdir()) if d.is_dir() else []:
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


def test_ts_scanner():
    def hits(source, allow=()):
        return scan_ts("x.tsx", source, list(allow), set())

    for label, source in [
        ("a quoted string", "const a = 'cepa-until parado'"),
        ("a template literal", "const a = `cepa-until ${q}: fim`"),
        ("JSX text", "<Text>Grave com cepa-intent write.</Text>"),
        ("text after a `//` inside a string", "open('http://x', 'cepa-run decide')"),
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
    shell = scan_shell("common/bin/cepa", CEPA.read_text(encoding="utf-8"))
    check("no printed line of the launcher says `cepa-<sub>`", not shell, shell)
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
