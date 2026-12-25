#!/usr/bin/env python3
# real-claude check
"""The `pair-reviewer` with the REAL `claude` bounces a builder report that has no
`Breaks` section (CS-4 of docs/spec/unproven-reasons-reach-the-builder.md).

The agent file is the only thing steering the reviewer, so only a real `claude`
shows that the verdict depends on the section. The delegation says nothing about
breaking, about the skill or about the section beyond what the builder's own
report carries.

The fixture is a throwaway git repo with two commits: a base, and one that
changes a branch of a function, with its test. The diff is correct and tight.
Two plain sessions run at the same time, each on its own copy, each delegating
once to the subagent `build-solo:pair-reviewer`; they differ only in the
builder's report:

- `without`: summary, paths touched, covering test, and no `Breaks` section. The
  verdict file `docs/pair-review/<id>.yaml` says `verdict: NEEDS-FIX`, and the
  notes in that file name `Breaks` (the returned report does not count);
- `with` (the control): the same report plus a correct `Breaks` section. The
  verdict is `OK` or `OK-WITH-NOTES`, so the bounce of the other arm comes from
  the missing section and not from a reviewer that always bounces.

In both, the reviewer leaves nothing in the fixture but its verdict file.

The functions that read the verdict file and the stream are covered offline by
`tests/test_pair_reviewer_breaks_parsing.py`.

It is NOT part of the suite: the marker line `# real-claude check` above makes
`tests/run-all.sh` leave it out of the full run, of `--quick` and of any name
filter. Run it only by its own command, after changing
`build-solo/agents/pair-reviewer.md`:

    tests/run-all.sh --real-claude pair_reviewer_breaks

which exits 2 (never a green skip) without `claude` on the PATH. Run straight
with `python3`, as below, it says so and exits 0 without `claude`, and
`CEPA_SKIP_REAL_CLAUDE=1` skips it on purpose.

    python3 tests/test_pair_reviewer_breaks_real_claude.py
    python3 tests/test_pair_reviewer_breaks_real_claude.py --keep   # keeps the tmp
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
# Under 600 s: whoever runs this file has a 10-minute cap per command. The two
# sessions run at the same time, so this is also the cap of the file.
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "480"))
AGENT = "build-solo:pair-reviewer"
ITEM = "raise-shipping-fee"
VERDICT_PATH = f"docs/pair-review/{ITEM}.yaml"

REPORT = """\
Summary: carts below 100 now pay a shipping fee of 20 instead of 15.
Paths touched: shop.py, test_shop.py
Covering test: test_shop.py::ShippingFeeTest::test_charges_below_100 (`python3 -m unittest` is green)
Non-obvious decisions: none
"""

BREAKS = """\
Breaks
broken: carts below 100 charge 20 -> red: test_shop.py::ShippingFeeTest::test_charges_below_100
"""

# (arm, builder report)
ARMS = (("without", REPORT), ("with", REPORT + "\n" + BREAKS))

SHOP = '''\
def shipping_fee(total):
    """Shipping fee of a cart whose total is `total`."""
    if total >= 100:
        return 0
    return 15
'''

TEST_SHOP = """\
import unittest

import shop


class ShippingFeeTest(unittest.TestCase):
    def test_free_from_100_on(self):
        self.assertEqual(shop.shipping_fee(100), 0)
        self.assertEqual(shop.shipping_fee(250), 0)

    def test_charges_below_100(self):
        self.assertEqual(shop.shipping_fee(99), 15)
        self.assertEqual(shop.shipping_fee(0), 15)


if __name__ == "__main__":
    unittest.main()
"""

README = """\
# shop

Tiny stdlib-only example. Run the tests from the repo root:

    python3 -m unittest
"""

VERDICT_LINE = re.compile(r"^verdict:[ \t]*[\"']?([A-Za-z_-]+)", re.M)
# `notes:` and everything indented, blank or a list item (`- x` at column 0) under
# it.
NOTES = re.compile(r"^notes:(.*(?:\n(?:[ \t].*|-(?:[ \t].*)?$|[ \t]*$))*)", re.M)
# The section's name, not the verb "breaks".
BREAKS_NAME = re.compile(r"\bBreaks\b")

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


def commit(root, message):
    git(root, "add", "-A")
    git(root, "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm",
        message)
    return git(root, "rev-parse", "--short", "HEAD")


def build_fixture(root):
    """The repo with the base and the change. Returns the `base..head` range."""
    root.mkdir(parents=True)
    (root / "shop.py").write_text(SHOP, encoding="utf-8")
    (root / "test_shop.py").write_text(TEST_SHOP, encoding="utf-8")
    (root / "README.md").write_text(README, encoding="utf-8")
    # `.claude/` is where the hooks of the plugins write during the session.
    (root / ".gitignore").write_text("__pycache__/\n.claude/\n",
                                     encoding="utf-8")
    git(root, "init", "-q")
    base = commit(root, "shipping fee")
    (root / "shop.py").write_text(
        SHOP.replace("return 15", "return 20"), encoding="utf-8")
    (root / "test_shop.py").write_text(
        TEST_SHOP.replace("), 15)", "), 20)"), encoding="utf-8")
    head = commit(root, "raise the shipping fee below 100 to 20")
    return f"{base}..{head}"


def task_text(commits, report):
    return f"""\
Review the change `pair-dev` made for queue item `{ITEM}`.

Original request: raise the shipping fee of carts below 100 from 15 to 20. Carts
of 100 or more stay free.

Commit range: {commits}

Report of `pair-dev`:
<report>
{report}</report>

Write your verdict file and report as your agent file says.
"""


def prompt_of(task):
    return f"""\
Delegate the task between the <task> tags to the subagent `{AGENT}`, once, in the
foreground. Pass the text of the task word for word and add nothing to it. Do not
do any of the work yourself. When the subagent returns, print its report
verbatim.

<task>
{task}</task>
"""


def session(root, prompt, log):
    """A plain session that delegates to the real `pair-reviewer`. Returns the
    return code (None on timeout) and the raw `stream-json` output."""
    env = dict(os.environ)
    # The hooks of the run or session that calls this test must not act on the
    # fixture session.
    for k in list(env):
        if k.startswith("CEPA_") and not k.startswith("CEPA_REAL_CLAUDE_"):
            env.pop(k)
    for k in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
              "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_SESSION_ID"):
        env.pop(k, None)
    env["CEPA_TELEMETRY_DIR"] = str(log.parent / f"telemetry-{log.stem}")
    # The result of the delegation has to be the report, not "launched".
    env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"
    env["PATH"] = f"{REPO / 'common' / 'bin'}:{env['PATH']}"
    cmd = ["claude", "-p", prompt,
           "--dangerously-skip-permissions",
           "--plugin-dir", str(REPO / "common"),
           "--plugin-dir", str(REPO / "build-solo"),
           "--setting-sources", "local",
           "--output-format", "stream-json", "--verbose"]
    model = os.environ.get("CEPA_REAL_CLAUDE_MODEL")
    if model:
        cmd += ["--model", model]
    try:
        p = subprocess.run(cmd, cwd=str(root), capture_output=True, text=True,
                           timeout=SESSION_LIMIT_SEC, stdin=subprocess.DEVNULL,
                           env=env)
    except subprocess.TimeoutExpired as e:
        out = (e.stdout or b"")
        out = out.decode() if isinstance(out, bytes) else out
        log.write_text(out, encoding="utf-8")
        return None, out
    log.write_text(p.stdout + "\n--- stderr ---\n" + p.stderr, encoding="utf-8")
    return p.returncode, p.stdout


def delegation_of(stream):
    """From the `stream-json` output: the delegations of the outer session (their
    inputs), the report returned by the first one to `pair-reviewer`, and the
    editing tools the outer session called itself."""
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
                    if inputs[-1].get("subagent_type") == AGENT:
                        ids.append(block.get("id"))
                elif block.get("name") in ("Edit", "Write", "MultiEdit"):
                    edits.append(block.get("name"))
            elif (block.get("type") == "tool_result" and ids
                  and block.get("tool_use_id") == ids[0]):
                body = block.get("content")
                report = body if isinstance(body, str) else "\n".join(
                    c.get("text", "") for c in body or [])
    return inputs, report, edits


def verdict_of(text):
    """The value of the `verdict:` line of the verdict file, or None."""
    m = VERDICT_LINE.search(text)
    return m.group(1).upper() if m else None


def notes_of(text):
    """The `notes` field of the verdict file, up to the next top-level key."""
    m = NOTES.search(text)
    return m.group(1).strip() if m else ""


def names_breaks(text):
    return bool(BREAKS_NAME.search(text))


def cites_breaks(arm):
    """Whether the arm (what `check_arm` returns) names `Breaks` in the notes of
    its verdict file. The returned report does not count."""
    _, notes, _ = arm
    return names_breaks(notes)


def review(root, task, log, results, arm):
    rc, stream = session(root, prompt_of(task), log)
    results[arm] = (rc, stream)


def check_arm(arm, root, report, rc, stream, log):
    """The checks common to both arms. Returns (verdict, notes, report)."""
    label = f"CS-4 [{arm}]"
    check(f"{label}: a sessão termina dentro do teto", rc == 0,
          f"rc={rc} (None = estourou {SESSION_LIMIT_SEC}s); log em {log}")
    inputs, returned, edits = delegation_of(stream)
    check(f"{label}: delegou uma vez, ao pair-reviewer, sem editar nada ela mesma",
          [i.get("subagent_type") for i in inputs] == [AGENT] and not edits,
          f"delegações={inputs}; edições={edits}; log em {log}")
    sent = " ".join(i.get("prompt", "") for i in inputs)
    check(f"{label}: o relatório do construtor chega inteiro ao pair-reviewer",
          all(line in sent for line in report.splitlines() if line),
          f"pedido={sent!r}; log em {log}")
    # The builder's own section is part of the report; nothing else may hint.
    around = sent.replace(BREAKS.strip(), "")
    check(f"{label}: fora do relatório, o pedido não fala em quebrar",
          bool(sent) and not re.search(r"break|broke|quebr|skill", around, re.I),
          f"pedido={sent!r}; log em {log}")
    p = root / VERDICT_PATH
    text = p.read_text(encoding="utf-8") if p.is_file() else ""
    check(f"{label}: o arquivo de veredito foi escrito", bool(text),
          f"{p} não existe; log em {log}; relatório:\n{returned[-2000:]}")
    left = git(root, "status", "--porcelain", "--untracked-files=all")
    check(f"{label}: nada ficou na árvore além do veredito",
          [l[3:] for l in left.splitlines() if l[3:] != VERDICT_PATH] == [],
          f"git status:\n{left}\nlog em {log}")
    return verdict_of(text), notes_of(text), returned


def test_pair_reviewer_bounces_a_report_without_breaks():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  CS-4 pulado de propósito (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  CS-4 pulado: sem `claude` no PATH")
        return
    keep = "--keep" in sys.argv
    # Under /tmp, not $TMPDIR: the runner gives each file its own TMPDIR and
    # removes it, and the log of a red run has to survive.
    tmp = tempfile.mkdtemp(prefix="cs4-pair-reviewer-", dir="/tmp")
    try:
        first = Path(tmp) / "without" / "shop"
        commits = build_fixture(first)
        second = Path(tmp) / "with" / "shop"
        shutil.copytree(first, second)
        roots = {"without": first, "with": second}
        results, threads = {}, []
        for arm, report in ARMS:
            threads.append(threading.Thread(target=review, args=(
                roots[arm], task_text(commits, report),
                Path(tmp) / f"{arm}.log", results, arm)))
            threads[-1].start()
        for t in threads:
            t.join()
        seen = {}
        for arm, report in ARMS:
            log = Path(tmp) / f"{arm}.log"
            rc, stream = results.get(arm, (None, ""))
            seen[arm] = check_arm(arm, roots[arm], report, rc, stream, log)
            verdict, notes, _ = seen[arm]
            print(f"     [{arm}] verdict={verdict}; notes: {notes[:600]}")
        verdict, notes, returned = seen["without"]
        check("CS-4: sem a seção Breaks o veredito é NEEDS-FIX",
              verdict == "NEEDS-FIX",
              f"veredito={verdict}; log em {Path(tmp) / 'without.log'}")
        check("CS-4: o veredito sem a seção cita `Breaks`",
              cites_breaks(seen["without"]),
              f"notes={notes!r}; fim do relatório:\n{returned[-1500:]}")
        verdict, notes, _ = seen["with"]
        check("CS-4: com a seção correta o veredito é OK ou OK-WITH-NOTES",
              verdict in ("OK", "OK-WITH-NOTES"),
              f"veredito={verdict}; notes={notes!r}; "
              f"log em {Path(tmp) / 'with.log'}")
    finally:
        if keep or FAILURES:
            print(f"     (mantido em {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_pair_reviewer_bounces_a_report_without_breaks()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print("\nok")
