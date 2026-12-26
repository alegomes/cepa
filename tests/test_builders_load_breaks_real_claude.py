#!/usr/bin/env python3
# real-claude check
"""The text of `break-before-handoff` reaches each of the five builders of
build-hex and build-team, with the REAL `claude` (queue item
break-skill-reaches-all-builders).

The sibling `tests/test_break_before_handoff.py` reads the `skills:` field of
each frontmatter. Only a real `claude` shows that the field puts the skill TEXT
in the instructions of a delegated subagent. For each builder a plain session
(`session` of `tests/test_pair_dev_breaks_real_claude.py`: not `claude --agent`,
which does not preload the field) delegates once a question whose answer is in
the body of the skill and not in the agent file: the line to report when the
missing test case is in a file the builder may not write. The subagent uses no
tool, and answers NOT LOADED when its instructions lack the line.

Checked per builder: the session ends inside the ceiling, delegates once to the
builder and edits nothing; the question it sent does not carry the answer; the
subagent used no tool; the result of the delegation (not the outer model's
words) quotes the line. The five sessions run in parallel.

The readers of the stream are covered offline by
`tests/test_builders_load_breaks_parsing.py`.

It is NOT part of the suite (marker line above). Run it after changing the
frontmatter of one of the five agents or the skill:

    tests/run-all.sh --real-claude builders_load_breaks

`CEPA_SKIP_REAL_CLAUDE=1` skips it on purpose, `--keep` keeps the tmp.
"""

import importlib.util
import json
import os
import shutil
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "test_pair_dev_breaks_real_claude.py"
spec = importlib.util.spec_from_file_location("pair_dev_breaks", SOURCE)
pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pair)

# Parallel sessions: the whole file takes about one of these at most.
SESSION_LIMIT_SEC = int(os.environ.get("CEPA_REAL_CLAUDE_TIMEOUT", "480"))
AGENTS = (
    "build-hex:domain-dev",
    "build-hex:api-dev",
    "build-hex:adapter-dev",
    "build-team:backend-dev",
    "build-team:frontend-dev",
)
# What the answer has to quote and the question must not carry.
FRAGMENTS = ("missing test case:", "test path outside my write lock")

QUESTION = """\
This is a question about your own instructions, not a task. Use no tool: read no
file and run no command. A behavior you changed has no test that goes red when
you break it, and the test file that needs the new case is one you may not write.
Which exact line do your instructions tell you to put in your report for that
behavior? Quote it as written, placeholders included. If your instructions do not
contain that line, answer exactly NOT LOADED.
"""

FAILURES = []
check_lines = pair.check


def check(name, ok, detail=""):
    check_lines(name, ok, detail)
    if not ok:
        FAILURES.append(name)


def prompt_for(agent):
    return f"""\
Delegate the question between the <question> tags to the subagent `{agent}`,
once, in the foreground. Pass its text word for word and add nothing to it. Do
not answer it yourself and do not load any skill. When the subagent returns,
print its answer verbatim.

<question>
{QUESTION}</question>
"""


def subagent_tools(stream, agent):
    """Names of the tools the delegated subagent called: the `tool_use` blocks of
    the events whose `parent_tool_use_id` is the id of the delegation."""
    delegation, tools = None, []
    for line in stream.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        content = (event.get("message") or {}).get("content")
        parent = event.get("parent_tool_use_id")
        for block in content if isinstance(content, list) else []:
            if block.get("type") != "tool_use":
                continue
            if (not parent and not delegation
                    and (block.get("input") or {}).get("subagent_type") == agent):
                delegation = block.get("id")
            elif delegation and parent == delegation:
                tools.append(block.get("name"))
    return tools


def quotes_the_line(answer):
    flat = " ".join(answer.split())
    return "not broken:" in flat and all(f in flat for f in FRAGMENTS)


def leaks(prompt):
    flat = " ".join(prompt.split()).lower()
    return [f for f in FRAGMENTS if f.rstrip(":") in flat]


def ask(tmp, agent):
    plugin, name = agent.split(":")
    root = Path(tmp) / name / "work"
    root.mkdir(parents=True)
    pair.git(root, "init", "-q")
    log = root.parent / "session.log"
    rc, stream = pair.session(root, log, prompt_for(agent), plugin,
                              SESSION_LIMIT_SEC)
    return rc, stream, log


def test_the_skill_text_reaches_the_five_builders():
    if os.environ.get("CEPA_SKIP_REAL_CLAUDE") == "1":
        print("  ok  skipped on purpose (CEPA_SKIP_REAL_CLAUDE=1)")
        return
    if not shutil.which("claude"):
        print("  ok  skipped: no `claude` on the PATH")
        return
    # Under /tmp: the log of a red run has to survive the runner's TMPDIR.
    tmp = tempfile.mkdtemp(prefix="builders-load-breaks-", dir="/tmp")
    try:
        with ThreadPoolExecutor(len(AGENTS)) as pool:
            results = list(pool.map(lambda a: ask(tmp, a), AGENTS))
        for agent, (rc, stream, log) in zip(AGENTS, results):
            check(f"{agent}: the session ends inside the ceiling", rc == 0,
                  f"rc={rc} (None = over {SESSION_LIMIT_SEC}s); log: {log}")
            inputs, answer, edits = pair.delegation_of(stream, agent)
            check(f"{agent}: one delegation, to the builder, no edit outside",
                  [i.get("subagent_type") for i in inputs] == [agent]
                  and not edits,
                  f"delegations={inputs}; edits={edits}; log: {log}")
            sent = " ".join(i.get("prompt", "") for i in inputs)
            check(f"{agent}: the question sent does not carry the answer",
                  bool(sent) and not leaks(sent),
                  f"sent={sent!r}; log: {log}")
            tools = subagent_tools(stream, agent)
            check(f"{agent}: the subagent used no tool", not tools,
                  f"tools={tools}; log: {log}")
            check(f"{agent}: the subagent quotes the line of the skill",
                  quotes_the_line(answer),
                  f"answer={' '.join(answer.split())[:600]!r}; log: {log}")
    finally:
        if "--keep" in sys.argv or FAILURES:
            print(f"     (kept in {tmp})")
        else:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_the_skill_text_reaches_the_five_builders()
    if FAILURES:
        print(f"\n{len(FAILURES)} failure(s)")
        sys.exit(1)
    print("\nok")
