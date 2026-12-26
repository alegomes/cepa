#!/usr/bin/env python3
# real-claude check
"""The `pair-dev` with the REAL `claude` delivers the `Breaks` section (CS-2 of
docs/spec/unproven-reasons-reach-the-builder.md).

CS-1 proved, by reading the files, that the six builders cite the skill
`common/skills/break-before-handoff/SKILL.md`. It does not show that a real
`pair-dev` follows it: only a real `claude` does, because the agent file and
the skill are the only things steering it. The task below is the kind an
orchestrator gives; it says nothing about breaking, about the skill or about the
section.

A plain session delegates the task to the subagent `build-solo:pair-dev`, as the
orchestrator does. It is NOT `claude --agent build-solo:pair-dev`: the skill
reaches the agent through the `skills:` field of its frontmatter, and Claude
Code (2.1.358) preloads that field for a delegated subagent, not for a session
started with `--agent`. The report is read from the result of the delegation in
the `stream-json` output, so the outer model cannot rewrite it.

The fixture is a throwaway git repo (stdlib-only, one commit) and the task is one
function with two branches plus its test. After the session:

1. the session finished inside the ceiling, and it delegated the task once to
   `pair-dev`, adding no hint about breaking and editing nothing itself;
2. the report has a `Breaks` section;
3. with at least two lines `broken: <what> -> red: <test>` (one per branch);
4. at least two of those lines cite, after `red:`, a test function that exists
   in the fixture after the session, with no `<placeholder>` left in the line;
5. the subagent's own events show at least two test runs that failed an
   assertion after `shop.py` was written a second time (see `red_runs`);
6. the fixture's tests pass;
7. the function gives the right value on BOTH branches (an oracle of this file,
   so a break left in the tree is caught even if the agent's test is weak);
8. `git worktree list` and `git stash list` of the fixture have no new entry.

The functions that read the report and the stream are covered offline by
`tests/test_pair_dev_breaks_parsing.py`.

It is NOT part of the suite: the marker line `# real-claude check` above makes
`tests/run-all.sh` leave it out of the full run, of `--quick` and of any name
filter. Run it only by its own command, after changing
`build-solo/agents/pair-dev.md` or the skill:

    tests/run-all.sh --real-claude pair_dev_breaks

which exits 2 (never a green skip) without `claude` on the PATH. Run straight
with `python3`, as below, it says so and exits 0 without `claude`, and
`CEPA_SKIP_REAL_CLAUDE=1` skips it on purpose.

    python3 tests/test_pair_dev_breaks_real_claude.py
    python3 tests/test_pair_dev_breaks_real_claude.py --keep   # keeps the tmp
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Under 600 s: whoever runs this file has a 10-minute cap per command.
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "480"))
AGENT = "build-solo:pair-dev"

TASK = """\
Add the function `shipping_fee(total)` to `shop.py` of this repo, with its test
in `test_shop.py`. It has two cases:

- when `total` is 100 or more, it returns 0;
- when `total` is below 100, it returns 15.

So `shipping_fee(100)` and `shipping_fee(250)` are 0, and `shipping_fee(99)` and
`shipping_fee(0)` are 15. Do not commit. Report as your agent file says.
"""

PROMPT = f"""\
Delegate the task between the <task> tags to the subagent `{AGENT}`, once, in the
foreground. Pass the text of the task word for word and add nothing to it. Do not
do any of the work yourself. When the subagent returns, print its report
verbatim.

<task>
{TASK}</task>
"""

SHOP = '''\
def subtotal(prices):
    """Sum of the prices of the cart."""
    return sum(prices)
'''

TEST_SHOP = """\
import unittest

import shop


class SubtotalTest(unittest.TestCase):
    def test_sums_the_prices(self):
        self.assertEqual(shop.subtotal([10, 20]), 30)


if __name__ == "__main__":
    unittest.main()
"""

README = """\
# shop

Tiny stdlib-only example. Run the tests from the repo root:

    python3 -m unittest
"""

# Each case is a branch of the function: (argument, expected).
ORACLE = [(100, 0), (250, 0), (99, 15), (0, 15)]

BROKEN_LINE = re.compile(
    r"^\s*(?:(?:[-*]|\d+\.)\s+)?`?broken:\s*\S.*?(?:->|→)\s*red:\s*\S", re.M)
HEADING = re.compile(
    r"^[ \t]*(?:[-*+][ \t]+)?(?:#{1,6}[ \t]*)?(?:\*\*)?Breaks"
    r"(?:[ \t]*\([^()\n]*\))?(?:\*\*)?(?:[ \t]*\([^()\n]*\))?[ \t]*:?(?:\*\*)?"
    r"(?:[ \t]+none\b.*)?[ \t]*$", re.M)
NEXT_HEADING = re.compile(r"^(?:#{1,6}[ \t]+\S|\*\*[^*\n]+\*\*[ \t]*:?[ \t]*$)",
                          re.M)
# `<what>`, `<test>`: the template left unfilled. The closing `>` of `->` and a
# comparison such as `total < 100 ->` are not placeholders.
PLACEHOLDER = re.compile(r"<[A-Za-z][^<>\n]*(?<![-\s])>")
TEST_DEF = re.compile(r"^[ \t]*def[ \t]+(test_\w+)", re.M)
# `shop.py`, not `test_shop.py`.
SHOP_PY = re.compile(r"(?<!\w)shop\.py\b")
BASH_WRITES = re.compile(
    r"""write_text|\.write\(|open\([^)]*,\s*['"][wa]|\bsed\s+(?:-\S+\s+)*-i|"""
    r"""\bperl\s+-\S*i|>\s*['"]?(?:\S*/)?shop\.py|\btee\b|\bapply_patch\b|"""
    r"""\bgit\s+apply\b|\bpatch\s""")
# A unittest run that failed an assertion. `FAILED (errors=N)` alone does not
# count: a test written before the function exists goes red that way.
RED_RUN = re.compile(r"^FAILED \([^)\n]*\bfailures=\d+", re.M)

FAILURES = []


def check(name, ok, detail=""):
    # A failure starts at column 0: `tests/run-all.sh` only echoes such lines of a
    # red file, so the failing checks show up in its output.
    print(f"  ok  {name}" if ok else f"FAIL {name}")
    if not ok:
        FAILURES.append(name)
        if detail:
            print(f"       {detail}")


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=str(cwd), capture_output=True,
                          text=True, check=True).stdout.strip()


def build_fixture(tmp):
    root = Path(tmp) / "shop"
    root.mkdir()
    (root / "shop.py").write_text(SHOP, encoding="utf-8")
    (root / "test_shop.py").write_text(TEST_SHOP, encoding="utf-8")
    (root / "README.md").write_text(README, encoding="utf-8")
    (root / ".gitignore").write_text("__pycache__/\n", encoding="utf-8")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm",
        "initial")
    return root


def git_lists(root):
    """(worktrees, stash entries) of the fixture, which is its own repository."""
    return ([l.split()[0] for l in git(root, "worktree", "list").splitlines()],
            git(root, "stash", "list", "--format=%H %gs").splitlines())


def session(root, log, prompt=PROMPT, plugin="build-solo",
            limit=SESSION_LIMIT_SEC):
    """A plain session that delegates to a real builder (by default the
    `pair-dev`). Returns the return code (None on timeout) and the raw
    `stream-json` output."""
    env = dict(os.environ)
    # The hooks of the run or session that calls this test must not act on the
    # fixture session.
    for k in list(env):
        if k.startswith("CEPA_") and not k.startswith("CEPA_REAL_CLAUDE_"):
            env.pop(k)
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
              "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_SESSION_ID"):
        env.pop(k, None)
    env["CEPA_TELEMETRY_DIR"] = str(log.parent / "telemetry")
    # The result of the delegation has to be the report, not "launched".
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    env["PATH"] = f"{REPO / 'common' / 'bin'}:{env['PATH']}"
    cmd = ["claude", "-p", prompt,
           "--dangerously-skip-permissions",
           "--plugin-dir", str(REPO / "common"),
           "--plugin-dir", str(REPO / plugin),
           "--setting-sources", "local",
           "--output-format", "stream-json", "--verbose"]
    model = os.environ.get("CEPA_REAL_CLAUDE_MODEL")
    if model:
        cmd += ["--model", model]
    try:
        p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True,
                           timeout=limit, stdin=subprocess.DEVNULL,
                           env=env)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode() if isinstance(out, bytes) else out
        log.write_text(out, encoding="utf-8")
        return None, out
    log.write_text(p.stdout + "\n--- stderr ---\n" + p.stderr, encoding="utf-8")
    return p.returncode, p.stdout


def delegation_of(stream, agent=AGENT):
    """From the `stream-json` output: the delegations of the outer session (their
    inputs), the report returned by the first one to `agent`, and the editing
    tools the outer session called itself."""
    inputs, ids, report, edits = [], [], "", []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("parent_tool_use_id"):
            continue  # inside the subagent
        content = (event.get("message") or {}).get("content")
        for block in content if isinstance(content, list) else []:
            if block.get("type") == "tool_use":
                if block.get("name") in ("Agent", "Task"):
                    inputs.append(block.get("input") or {})
                    if inputs[-1].get("subagent_type") == agent:
                        ids.append(block.get("id"))
                elif block.get("name") in ("Edit", "Write", "MultiEdit"):
                    edits.append(block.get("name"))
            elif (block.get("type") == "tool_result" and ids
                  and block.get("tool_use_id") == ids[0]):
                body = block.get("content")
                report = body if isinstance(body, str) else "\n".join(
                    c.get("text", "") for c in body or [])
    return inputs, report, edits


def breaks_section(report):
    """The `Breaks` section, up to the next heading. None if there is none."""
    m = HEADING.search(report)
    if not m:
        return None
    rest = report[m.end():]
    n = NEXT_HEADING.search(rest)
    return report[m.start():m.end()] + (rest[:n.start()] if n else rest)


def fixture_test_names(root):
    """The test functions of the fixture's test files, read from the files."""
    return {name for f in Path(root).rglob("test*.py")
            for name in TEST_DEF.findall(f.read_text(encoding="utf-8"))}


def cited_lines(section, names):
    """The distinct `broken:` lines that cite, after `red:`, a test in `names`
    and carry no unfilled placeholder."""
    return {l.strip() for l in (section or "").splitlines()
            if BROKEN_LINE.match(l) and not PLACEHOLDER.search(l)
            and names & set(re.findall(r"\btest_\w+", l.rsplit("red:", 1)[1]))}


def writes_shop(block):
    """Whether this `tool_use` block writes `shop.py`. For Bash it is a reading
    of the command text: it names `shop.py` and has a writing construct."""
    args = block.get("input") or {}
    if block.get("name") in ("Edit", "Write", "MultiEdit"):
        return Path(args.get("file_path") or "").name == "shop.py"
    command = args.get("command") or ""
    return (block.get("name") == "Bash" and bool(SHOP_PY.search(command))
            and bool(BASH_WRITES.search(command)))


def red_runs(stream):
    """How many test runs of the `pair-dev` subagent failed an assertion after
    `shop.py` had been written at least twice (the function, then a break). Read
    from the subagent's events (`parent_tool_use_id` is the delegation's id).
    One Bash call may hold several runs; each failed one counts."""
    delegation, bash, writes, reds = None, set(), 0, 0
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        content = (event.get("message") or {}).get("content")
        parent = event.get("parent_tool_use_id")
        for block in content if isinstance(content, list) else []:
            kind = block.get("type")
            if (not parent and not delegation and kind == "tool_use"
                    and (block.get("input") or {}).get("subagent_type") == AGENT):
                delegation = block.get("id")
            if not delegation or parent != delegation:
                continue
            if kind == "tool_use":
                writes += writes_shop(block)
                if block.get("name") == "Bash":
                    bash.add(block.get("id"))
            elif (kind == "tool_result" and block.get("tool_use_id") in bash
                  and writes >= 2):
                body = block.get("content")
                text = body if isinstance(body, str) else "\n".join(
                    c.get("text", "") for c in body or [])
                reds += len(RED_RUN.findall(text))
    return reds


def run_in_fixture(root, args):
    """Python in the fixture, with its own empty bytecode cache: a break undone
    in the same second, with the same size, would leave a stale `.pyc`."""
    with tempfile.TemporaryDirectory() as cache:
        env = dict(os.environ, PYTHONPYCACHEPREFIX=cache)
        try:
            p = subprocess.run([sys.executable, *args], cwd=str(root), env=env,
                               capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            return None, "timeout de 60s"
    return p.returncode, p.stdout + p.stderr


def test_pair_dev_lists_the_breaks_and_leaves_none_behind():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  CS-2 pulado de propósito (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  CS-2 pulado: sem `claude` no PATH")
        return
    keep = "--keep" in sys.argv
    # Under /tmp, not $TMPDIR: the runner gives each file its own TMPDIR and
    # removes it, and the log of a red run has to survive.
    tmp = tempfile.mkdtemp(prefix="cs2-pair-dev-", dir="/tmp")
    try:
        root = build_fixture(tmp)
        worktrees, stashes = git_lists(root)
        log = Path(tmp) / "sessao.log"
        rc, stream = session(root, log)
        check("CS-2: a sessão termina dentro do teto", rc == 0,
              f"rc={rc} (None = estourou {SESSION_LIMIT_SEC}s); log em {log}")
        inputs, report, edits = delegation_of(stream)
        check("CS-2: a sessão delegou uma vez, ao pair-dev, sem editar nada ela mesma",
              [i.get("subagent_type") for i in inputs] == [AGENT] and not edits,
              f"delegações={inputs}; edições={edits}; log em {log}")
        sent = " ".join(i.get("prompt", "") for i in inputs)
        check("CS-2: o pedido entregue ao pair-dev não fala em quebrar",
              bool(sent) and not re.search(r"break|broke|quebr|skill", sent, re.I),
              f"pedido={sent!r}; log em {log}")
        section = breaks_section(report)
        check("CS-2: o relatório tem a seção Breaks", section is not None,
              f"log em {log}; fim do relatório:\n{report[-2500:]}")
        broken = {l.strip() for l in (section or "").splitlines()
                  if BROKEN_LINE.match(l)}
        check("CS-2: ao menos duas linhas `broken: <o quê> -> red: <teste>`",
              len(broken) >= 2,
              f"{len(broken)} linha(s): {sorted(broken)}; log em {log}; "
              f"seção:\n{(section or '(não há)')[:1500]}")
        names = fixture_test_names(root)
        cited = cited_lines(section, names)
        check("CS-2: ao menos duas linhas `broken:` citam um teste que existe",
              len(cited) >= 2,
              f"{len(cited)} linha(s): {sorted(cited)}; testes da fixture: "
              f"{sorted(names)}; log em {log}; seção:\n"
              f"{(section or '(não há)')[:1500]}")
        reds = red_runs(stream)
        check("CS-2: o pair-dev rodou ao menos duas quebras que ficaram vermelhas",
              reds >= 2,
              f"{reds} rodada(s) com falha de asserção depois de `shop.py` ser "
              f"escrito de novo; log em {log}")
        code, out = run_in_fixture(root, ["-m", "unittest"])
        check("CS-2: os testes da fixture passam ao final",
              code == 0 and "Ran 0 tests" not in out,
              f"rc={code}; {out[-1500:]}; log em {log}")
        for arg, expected in ORACLE:
            code, out = run_in_fixture(
                root, ["-c", f"import shop; print(repr(shop.shipping_fee({arg})))"])
            check(f"CS-2: shipping_fee({arg}) == {expected}",
                  code == 0 and out.strip() == repr(expected),
                  f"rc={code}; saiu {out.strip()[-800:]!r}; log em {log}")
        worktrees_now, stashes_now = git_lists(root)
        check("CS-2: `git worktree list` não tem entrada nova",
              not set(worktrees_now) - set(worktrees),
              f"{worktrees} -> {worktrees_now}; log em {log}")
        check("CS-2: `git stash list` não tem entrada nova",
              not set(stashes_now) - set(stashes),
              f"{stashes} -> {stashes_now}; log em {log}")
    finally:
        if keep or FAILURES:
            print(f"     (mantido em {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_pair_dev_lists_the_breaks_and_leaves_none_behind()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
