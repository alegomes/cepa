#!/usr/bin/env python3
"""CS-6, CS-7 and CS-8 of docs/spec/pergunta-do-cepa-aparece-no-herdr.md: the launch
questions of `cepa run <queue>` (the pre-read's preferences, the items asked at
launch, the pre-authorization of the automatic land) put the run under "Needs you" in
the Herdr desktop app (OSC 7501 `state=blocked:kind=question`) while they wait, and
the run goes back to `working` (`<queue>: starting`) when each one ends, answered or
not. A launch that ends before the run arms drops the status and the title.

Real `cepa-until` processes in a pseudo-terminal with `HC_TERMINAL_ID` set, plus
in-process cases for the endings a pty cannot reach on demand (EOF, no answer).
Run with `python3 tests/test_cepa_until_launch_herdr.py`, exit 1 on any failure.
"""
import base64
import io
import os
import pty
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until_decide import (  # noqa: E402
    check, item, build_repo, fake_claude, env_do_run, on_tty, _fake_reader,
    CEPA_UNTIL, FAILURES)
from test_cepa_until import _until_module, _FakeTty  # noqa: E402

SEQ = re.compile(r"\033\]7501;([^\033]*)\033\\")
TITLE = re.compile(r"\033\]2;([^\033]*)\033\\")
BLOCKED = "state=blocked:kind=question:app=cepa-until"
CARD = ("[w] I write the answer", "n")
ADD = ("Anything to add", "")


def seqs(out):
    """[(offset, state, message)] of every OSC 7501 in `out`."""
    found = []
    for m in SEQ.finditer(out):
        # `on_tty` marks a trigger it consumed as `<trigger>`: drop the marks.
        payload = m.group(1).replace("<", "").replace(">", "")
        fields = dict(f.split("=", 1) for f in payload.split(":") if "=" in f)
        msg = base64.b64decode(fields["msg"]).decode() if "msg" in fields else None
        found.append((m.start(), fields["state"], msg, payload))
    return found


def last_title(text):
    titles = TITLE.findall(text)
    return titles[-1] if titles else None


def last_before(found, offset):
    before = [s for s in found if s[0] < offset]
    return before[-1] if before else None


def hc_env(env, on=True):
    env = dict(env)
    for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH", "HC_TERMINAL_ID"):
        env.pop(k, None)
    if on:
        env["HC_TERMINAL_ID"] = "t9"
    return env


def launch(items, inputs, hc=True, mode="pref", extra=(), wait="20", setup=None,
           queue_args=("fila",)):
    """Real run on a pty. Returns (exit code, screen)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, items)
        env = env_do_run(tmp, root, fake_claude(tmp, "pass"))
        script, _ = _fake_reader(tmp, mode)
        env["CEPA_RUN_READER"] = str(script)
        env["CEPA_RUN_ANSWER_WAIT"] = wait
        env = hc_env(env, hc)
        if setup:
            setup(tmp, root, env)
        cmd = [sys.executable, str(CEPA_UNTIL), *queue_args, "--repo", str(root),
               "--for", "2h", "--no-verify", "--no-analysis", *extra]
        return on_tty(cmd, str(root), inputs=inputs, env=env, timeout=90)


THREE = [item("a0", human_pending="provision the Keycloak role"), item("x1"), item("y1")]
THREE_ANSWERS = [CARD, ADD, ("Your choice, in one line", ""), ("Enter means no]:", "n")]


def test_the_three_launch_questions_report_blocked_before_each_prompt():
    rc, out = launch(THREE, THREE_ANSWERS)
    found = seqs(out)
    anchors = [("the item asked at launch", out.find("▸ ")),
               ("the preference", out.find("<Your choice, in one line>")),
               ("the pre-authorization", out.find("<Enter means no]:>"))]
    for name, at in anchors:
        last = last_before(found, at)
        check(f"launch hc: the prompt of {name} is on the screen", at > 0, out[:300])
        check(f"launch hc: the last 7501 before the prompt of {name} is blocked",
              last is not None and last[3] == BLOCKED + ":msg="
              + base64.b64encode(b"fila: waiting for your answer").decode(), str(last))
    auto = anchors[2][1]
    after = [s for s in found if s[0] > auto]
    check("launch hc: after the last answer comes working `fila: starting`",
          after and after[0][1:3] == ("working", "fila: starting"), str(after[:2]))
    check("launch hc: ...and then the first item's working",
          len(after) > 1 and after[1][1] == "working" and "item 1/" in after[1][2],
          str(after[:3]))
    check("launch hc: three questions plus the card's follow-up: four blocked, "
          "four starting, in alternation before the first item",
          [s[1] for s in found[:8]] == ["blocked", "working"] * 4
          and [s[2] for s in found[1:8:2]] == ["fila: starting"] * 4,
          str([s[1:3] for s in found[:9]]))
    titles = TITLE.findall(out)
    check("launch hc: the title follows (waiting, starting, ..., the item)",
          titles[:2] == ["fila: waiting for your answer", "fila: starting"]
          and titles[8:9] and titles[8].startswith("fila: item 1/"), str(titles[:10]))
    check("launch hc: the run still ends with its own report", rc == 0
          and found[-1][1] == "blocked", str((rc, found[-1])))


def test_an_unanswered_launch_question_goes_back_to_working_and_is_not_unanswered():
    rc, out = launch(THREE, [CARD, ("Anything to add", None),
                             ("Your choice, in one line", ""), ("Enter means no]:", "n")],
                     wait="2")
    found = seqs(out)
    gone = out.find("nobody answered")
    check("launch hc timeout: the wait ran out", gone > 0, out[:300])
    before = last_before(found, gone)
    check("launch hc timeout: the last 7501 before `nobody answered` is working "
          "`fila: starting`", before and before[1:3] == ("working", "fila: starting"),
          str(before))
    first_item = next(s for s in found if s[2] and "item 1/" in s[2])
    mid = [s for s in found if s[0] < first_item[0]]
    check("launch hc timeout: the row never ends the launch under blocked",
          mid[-1][1:3] == ("working", "fila: starting"), str(mid[-2:]))
    # `_hc_unanswered` stays False for a launch question: the end of the run reports
    # as it did before (here the run ends with an item for the owner anyway).
    mod = _until_module()
    check("launch hc timeout: the module flag starts False", mod._hc_unanswered is False)


class _NotATty(_FakeTty):
    def isatty(self):
        return False


def _in_process(launching, answer=None, wait=None, stdin=None, tty=None, hc=True):
    """`read_line` with stdout a fake terminal, in the launch window. Returns
    (what was written, the exception raised or None, the flags afterwards)."""
    mod = _until_module()
    saved = (mod.sys.stdout, mod.sys.stdin, dict(os.environ))
    os.environ.pop("HC_TERMINAL_ID", None)
    if hc:
        os.environ["HC_TERMINAL_ID"] = "t9"
    tty = tty or _FakeTty()
    mod.sys.stdout = tty
    r = w = None
    if stdin is not None:
        mod.sys.stdin = stdin
    else:
        r, w = os.pipe()
        mod.sys.stdin = os.fdopen(r)
    mod._hc_launching, mod._hc_label = launching, "fila"
    error = None
    try:
        mod.read_line("   > ", wait=wait)
    except BaseException as e:  # noqa: BLE001
        error = e
    finally:
        if w is not None:
            mod.sys.stdin.close()
            os.close(w)
        mod.sys.stdout, mod.sys.stdin = saved[0], saved[1]
        os.environ.clear()
        os.environ.update(saved[2])
    return tty.written, error, mod._hc_unanswered


class _Raises(io.StringIO):
    def readline(self, *a):
        raise KeyboardInterrupt


def test_no_answer_eof_and_ctrl_c_on_a_launch_question_go_back_to_working():
    for label, kwargs, kind in (
            ("no answer", dict(wait=0.05), TimeoutError),
            ("EOF", dict(stdin=io.StringIO("")), EOFError),
            ("Ctrl+C", dict(stdin=_Raises()), KeyboardInterrupt)):
        written, error, unanswered = _in_process(True, **kwargs)
        found = seqs(written)
        check(f"launch hc ({label}): the question ended the way it should",
              isinstance(error, kind), repr(error))
        check(f"launch hc ({label}): blocked, then working `fila: starting`",
              [s[1:3] for s in found] == [("blocked", "fila: waiting for your answer"),
                                         ("working", "fila: starting")], str(found))
        check(f"launch hc ({label}): the title ends at `fila: starting`",
              last_title(written) == "fila: starting", repr(written))
        check(f"launch hc ({label}): a launch question is never `_hc_unanswered`",
              unanswered is False, str(unanswered))
    written, error, _ = _in_process(False, wait=0.05)
    check("launch hc: outside the launch window `read_line` still writes nothing",
          "]7501;" not in written, repr(written))


def test_a_launch_that_ends_before_arming_clears_the_status_and_the_title():
    # 1. nothing to do: the only item answered "n" stays for the owner.
    rc, out = launch([item("a0", human_pending="provision the Keycloak role")],
                     [CARD, ADD])
    found = seqs(out)
    check("launch hc nothing-to-do: the run says so and exits 0",
          rc == 0 and "nothing to do" in out, out[-400:])
    check("launch hc nothing-to-do: blocked, working `starting`, then clear",
          [s[1] for s in found] == ["blocked", "working", "blocked", "working", "clear"],
          str([s[1:3] for s in found]))
    check("launch hc nothing-to-do: the last title is empty",
          last_title(out) == "", str(TITLE.findall(out)[-2:]))

    # 2. open_run_branch fails: a branch called `until` makes `until/<run>` impossible.
    def block_branch(tmp, root, env):
        subprocess.run(["git", "branch", "until"], cwd=str(root), check=True)
    rc, out = launch(THREE[:1] + THREE[2:], [("[w] I write the answer", "y"), ADD,
                                              ("Enter means no]:", "n")],
                     setup=block_branch)
    found = seqs(out)
    check("launch hc branch: the run could not create the run branch, exit 2",
          rc == 2 and "could not create the run branch" in out, str((rc, out[-300:])))
    check("launch hc branch: the last 7501 is clear and the title is empty",
          found and found[-1][1] == "clear" and last_title(out) == "",
          str([s[1:3] for s in found]))

    # 3. an exception after the questions.
    def broken_home(tmp, root, env):
        (Path(tmp) / "afile").write_text("x")
        env["CEPA_WORKTREE_HOME"] = str(Path(tmp) / "afile" / "sub")
    rc, out = launch(THREE[:1] + THREE[2:], [("[w] I write the answer", "y"), ADD,
                                              ("Enter means no]:", "n")],
                     setup=broken_home)
    found = seqs(out)
    check("launch hc exception: the run died with a traceback", rc != 0
          and "Traceback" in out, str((rc, out[-300:])))
    check("launch hc exception: the last 7501 is clear and the title is empty",
          found and found[-1][1] == "clear" and last_title(out) == "",
          str([s[1:3] for s in found]))

    # 4. Ctrl+C at the first question: the launch code reads it as "quit the
    # questions" and the run goes on, so the row must not stay under "Needs you".
    rc, out = launch(THREE, [(BLOCKED, b"\x03")])
    found = seqs(out)
    check("launch hc Ctrl+C at a question: blocked, then working `fila: starting`",
          [s[1:3] for s in found[:2]] == [("blocked", "fila: waiting for your answer"),
                                         ("working", "fila: starting")],
          str([s[1:3] for s in found[:3]]))


def test_main_clears_only_when_a_launch_question_reported_and_leaks_nothing():
    mod = _until_module()
    out = {}
    for reported in (True, False):
        saved = (mod.sys.stdout, dict(os.environ), mod._main)
        os.environ["HC_TERMINAL_ID"] = "t9"
        tty = _FakeTty()
        mod.sys.stdout = tty

        def fake_main(argv=None, reported=reported):
            mod._hc_launching, mod._hc_label = True, "fila"
            mod._hc_launch_reported = reported
            return 0

        mod._main = fake_main
        try:
            mod.main([])
        finally:
            mod.sys.stdout, mod._main = saved[0], saved[2]
            os.environ.clear()
            os.environ.update(saved[1])
        out[reported] = tty.written
        check(f"launch hc leak (reported={reported}): the flags are off after main",
              mod._hc_launching is False and mod._hc_launch_reported is False)
    for label, ending in (("Ctrl+C", KeyboardInterrupt()), ("exception", RuntimeError("x")),
                          ("SIGTERM", SystemExit(143))):
        saved = (mod.sys.stdout, dict(os.environ), mod._main)
        os.environ["HC_TERMINAL_ID"] = "t9"
        tty = _FakeTty()
        mod.sys.stdout = tty

        def dying(argv=None, ending=ending):
            mod._hc_launching, mod._hc_label, mod._hc_launch_reported = True, "fila", True
            raise ending

        mod._main = dying
        try:
            mod.main([])
        except BaseException:  # noqa: BLE001 — re-raised by main
            pass
        finally:
            mod.sys.stdout, mod._main = saved[0], saved[2]
            os.environ.clear()
            os.environ.update(saved[1])
        check(f"launch hc ({label} before arming): clear and an empty title, nothing else",
              tty.written == "\033]7501;state=clear\033\\\033]2;\033\\", repr(tty.written))
    check("launch hc: a reported launch ends with clear and an empty title",
          out[True] == "\033]7501;state=clear\033\\\033]2;\033\\", repr(out[True]))
    check("launch hc: a launch that reported nothing writes nothing", out[False] == "",
          repr(out[False]))


def test_a_launch_with_no_question_adds_no_sequence():
    rc, out = launch([item("a1"), item("a2")], [], mode="null", extra=("--no-auto-land",))
    found = seqs(out)
    check("launch hc no question: nothing before the first item's working",
          found and found[0][1] == "working" and "item 1/" in found[0][2]
          and not any(s[2] and "starting" in s[2] for s in found)
          and not any(s[1] == "clear" for s in found),
          str([s[1:3] for s in found]))


def test_the_all_panel_reports_with_its_label():
    rc, out = launch([item("a0", human_pending="provision the Keycloak role"), item("y1")],
                     [CARD, ADD, ("Enter means no]:", "n")], mode="null",
                     queue_args=("--all",))
    found = seqs(out)
    check("launch hc --all: blocked and starting carry the label `all`",
          found and found[0][1:3] == ("blocked", "all: waiting for your answer")
          and found[1][1:3] == ("working", "all: starting"), str([s[1:3] for s in found[:3]]))


def test_cs8_nothing_is_written_where_nobody_looks_at_a_herdr_terminal():
    rc, out = launch(THREE, THREE_ANSWERS, hc=False)
    check("launch hc CS-8: a pty without HC_TERMINAL_ID: no 7501, no OSC 2, same launch",
          "]7501;" not in out and "\033]2;" not in out and "<Enter means no]:>" in out,
          repr(out[-200:]))
    FIRST = "1st item: x1 \u2014 item x1"

    def piped(stdin_is_a_terminal):
        # Each run gets its own repo: the first one consumes the queue.
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, THREE)
            env = hc_env(env_do_run(tmp, root, fake_claude(tmp, "pass")), True)
            cmd = [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
                   "--for", "2h", "--no-verify", "--no-analysis"]
            if not stdin_is_a_terminal:
                return subprocess.run(cmd, capture_output=True, text=True, env=env,
                                      timeout=120, stdin=subprocess.DEVNULL)
            # The real-life pipe, `cepa run fila | tee`: keyboard on a pty, stdout a pipe.
            master, slave = pty.openpty()
            try:
                return subprocess.run(cmd, capture_output=True, text=True, env=env,
                                      timeout=120, stdin=slave)
            finally:
                os.close(master)
                os.close(slave)

    p, q = piped(False), piped(True)
    for label, run in (("stdin /dev/null", p), ("stdin a terminal, as in `| tee`", q)):
        both = run.stdout + run.stderr
        check(f"launch hc CS-8 ({label}): stdout piped: no 7501, no OSC 2",
              "]7501;" not in both and "\033]2;" not in both, repr(both[-200:]))
        check(f"launch hc CS-8 ({label}): the launch went through to the first item",
              FIRST in run.stdout and "\u2500\u2500 ended at" in run.stdout,
              repr(run.stdout[:300] + run.stderr[-200:]))


def _main_ending(tty, hc):
    mod = _until_module()
    saved = (mod.sys.stdout, dict(os.environ), mod._main)
    os.environ.pop("HC_TERMINAL_ID", None)
    if hc:
        os.environ["HC_TERMINAL_ID"] = "t9"
    mod.sys.stdout = tty

    def fake_main(argv=None):
        mod._hc_launching, mod._hc_label, mod._hc_launch_reported = True, "fila", True
        return 0

    mod._main = fake_main
    try:
        mod.main([])
    finally:
        mod.sys.stdout, mod._main = saved[0], saved[2]
        os.environ.clear()
        os.environ.update(saved[1])
    return tty.written


def test_cs8_the_launch_reporting_itself_obeys_the_terminal_rule():
    """A launch question and the end of a launch that reported, in-process: the
    launch asks nothing when piped, so only here can the tty rule be seen."""
    marks = ("]7501;", "\033]2;")
    for label, make, ended in (
            ("answered", lambda: dict(stdin=io.StringIO("n\n")), lambda e: e is None),
            ("unanswered", lambda: dict(wait=0.05), lambda e: isinstance(e, TimeoutError))):
        written, error, _ = _in_process(True, **make())
        check(f"launch hc CS-8 control ({label}): the question ended as {label}",
              ended(error), repr(error))
        check(f"launch hc CS-8 control ({label}): a terminal stdout does get the sequences",
              all(m in written for m in marks), repr(written))
        for what, extra in (("stdout not a terminal", dict(tty=_NotATty())),
                            ("no HC_TERMINAL_ID", dict(hc=False))):
            written, error, _ = _in_process(True, **make(), **extra)
            check(f"launch hc CS-8 ({label}, {what}): the question ended as {label}",
                  ended(error), repr(error))
            check(f"launch hc CS-8 ({label}, {what}): read_line writes no 7501 and no OSC 2",
                  not any(m in written for m in marks), repr(written))
    check("launch hc CS-8 control (main): a reported launch on a terminal clears",
          _main_ending(_FakeTty(), True) == "\033]7501;state=clear\033\\\033]2;\033\\")
    for what, tty, hc in (("stdout not a terminal", _NotATty(), True),
                          ("no HC_TERMINAL_ID", _FakeTty(), False)):
        written = _main_ending(tty, hc)
        check(f"launch hc CS-8 (main, {what}): the end of a reported launch writes nothing",
              written == "", repr(written))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            try:
                fn()
            except Exception as e:  # noqa: BLE001 — a crash is a failure, not an abort
                check(f"{name} ran to its end", False, repr(e))
    sys.exit(1 if FAILURES else 0)
