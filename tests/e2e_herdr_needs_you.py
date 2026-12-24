#!/usr/bin/env python3
"""End to end for `docs/spec/pergunta-do-cepa-aparece-no-herdr.md`, CS-1 to CS-5, CS-9 and CS-10: a
real interactive Claude Code session, in a terminal of the Herdr desktop app, ends
a turn with a numbered "Decisões e próximos passos" (CS-1) or with a last line that
ends in "?" (CS-2) and goes under "Needs you", or ends a turn without a pending question and keeps Claude Code's own
"Done" (CS-3).

It is NOT part of the suite (`tests/run-all.sh` only runs `test_*.py`): it needs
the Herdr desktop app open on this machine, opens one terminal per round in it
(and removes them), calls the real `claude` (four short haiku turns) and takes
about six minutes. Run it by hand when touching `common/hooks/herdr-needs-you.py`,
or when Claude Code or herdr-core changes version:

    python3 tests/e2e_herdr_needs_you.py
    python3 tests/e2e_herdr_needs_you.py --out docs/proof/<key>.live.txt
    python3 tests/e2e_herdr_needs_you.py --only cs3      (one criterion, its rounds; also cs1, cs2, cs4, cs5, cs9, cs10)

## Why it exists

`tests/test_herdr_needs_you.py` runs the hook against a fake `herdr-core` in a
pseudo-terminal. It cannot show the one thing the design depends on (R1/R2 of
the spec): Claude Code writes its own `done` AFTER the Stop hooks, and the
watcher's `blocked` has to land after it and stay. Only the real app shows that.

Two rounds per criterion, same prompt, same flags but one:

  hook     `claude --setting-sources project --plugin-dir <this tree>/common`:
           the hook comes from this tree's `plugin.json` registration, and the
           user's installed plugins are off, so the code measured is this one.
           Expected: `herdr-core get` reads `blocked`, app `claude-code`, with
           the question in `msg` (CS-1: the first numbered item; CS-2: the last
           line, `Topo essa regra?`), and still reads it 15 s later.
  control  the same prompt without `--plugin-dir`. Expected: `done`, never
           `blocked`. If this round ever reads `blocked`, Claude Code learned to
           do it by itself and the hook can go. Each criterion has its own
           control, because a control with the CS-1 message says nothing about a
           message that ends in "?" and has no section.

CS-3: two rounds WITH the plugin (`--plugin-dir`), each with a prompt whose reply has
no pending question: a `### Decisões e próximos passos` section with `Nada
pendente.`, and a plain message. Expected: the turn goes through `working`, ends in
`done` with app `claude-code`, holds it for `--watch` seconds (longer than the
5 s the hook's watcher polls for, so a late `blocked` would show) and never reads
`blocked`. `done` alone proves nothing if the plugin's hook was not live, so the CS-1
hook round runs too as a positive control (with `--only cs3` it runs first, alone,
without its control round); it has to read `blocked`, or the cs3 verdict is void.

CS-4 (`--only cs4`): the owner's answer takes the session out of "Needs you". Three
rounds, all WITH the plugin:

  answer   the CS-1 prompt (blocked, as in CS-1), then a look at the tab held for
           `--look-hold` seconds (it has to stay `blocked`), then the answer is sent
           with `herdr-core send`, the way the owner types it. Expected: `working` is
           read after the send, the answered turn (no question) ends in `done`, held
           for `--watch` seconds (longer than the 5 s of the hook's watcher) with no
           `blocked` after the answer.
  queued   the answer arrives while the Stop hooks of the question's turn are still
           running: the temp folder's project settings add a Stop hook that touches
           a marker and sleeps 1 s, and the script TYPES a short answer (`say two`,
           with `herdr-core keys`, 0.3 s; `send` takes 1.1 s and would land after the
           window) as soon as the marker exists. Claude Code then writes no `done`
           between the two turns, and the older watcher, still inside its 5 s, used
           to read the second turn's `done` and write a stale `blocked`. Measured
           2026-12-12: the second turn's `done` at +3.2 s after the answer, the old
           hook's `blocked` 0.22 s later, held to the end. Expected now: `blocked` is
           never read, the round ends in `done`, held. `--plugin-dir` runs it against
           another copy of `common/` (an older hook), which has to turn it red.
  control  the queued round's mechanics WITHOUT the plugin: never `blocked`, ends in
           `done`. It shows the marker, the sleep and the queued prompt do not
           produce `blocked` by themselves.

CS-5 (`--only cs5`): the end of a turn of a `claude -p` that is not a session writes
nothing. A `claude -p` of a run has `CEPA_RUN`; one started from the Bash tool of an
interactive session or by cepa-prove has no `CEPA_RUN`, inherits `HC_TERMINAL_ID` and
used to retire the real session's watcher and raise its own. The hook reads the stdin
of the Claude Code process that owns the turn (`CLAUDE_PID` plus `lsof`). Each round
runs, in a terminal this script creates, a small stand-in for the run: a process on the
terminal that writes OSC 7501 `state=working:app=cepa-until`, runs the real `claude -p
<CS-1 prompt> --model haiku --setting-sources project --plugin-dir <tree>/common` as its
child, writes `state=done:app=cepa-until` once the child exits and stays alive for the
hold (a `done` is what a leaked watcher waits for, so a leak shows as `blocked`). The
child's reply is printed (it has to carry the numbered item, or the round proves
nothing). Rounds:

  cs5-run      `CEPA_RUN=1`, stdin /dev/null (what a run does). Expected: never
               `blocked`, ends in `done` with app `cepa-until`, held for `--watch`.
  cs5-stdin    no `CEPA_RUN`, stdin /dev/null. Same expectation.
  cs5-control  no `CEPA_RUN`, stdin the terminal. Expected: `blocked` (app
               `claude-code`, the first item in `msg`); without it the other two prove
               nothing (the hook was not live under `-p`).

CS-9 (`--only cs9`): a question wins over a background shell still running. Measured
2026-12-13 (claude 2.1.346): a turn that starts a `run_in_background` shell and ends
with the CS-1 message never gets a `done`; its last status is `working` with `msg`
"1 shell still running", which the watcher used to ignore. The prompt makes the session
run `sleep 25.<digits>` in the background (a duration unique to the round, `--allowedTools
Bash`; 30 s or more is blocked by this repo's own no-busy-wait hook), then reply with the
CS-1 message and no other tool. The script finds the shell process with `ps` (command
name `sleep`, that duration in its arguments, so neither the claude process nor the shell
wrapper matches) and reads the status in the same 0.2 s step, so each sample says whether
the shell was alive. Rounds:

  cs9-hook     `--plugin-dir` (so an older copy of `common/` can turn it red). Expected:
               `working` is read, then `blocked` (claude-code, kind question, the item in
               `msg`) while the shell is alive, held for at least 10 s of it, and never
               another state while the shell lives after that. The time the shell was seen
               alive with that status is printed.
  cs9-control  the same prompt without the plugin. Expected: while the shell is alive the
               status is `working` with a `msg` ending in "still running", never `blocked`.
               Without it the hook round would not show the status is the one measured.
  cs9-noquestion  `--plugin-dir`, the same prompt but the reply ends with `Nada pendente.`
               (no question). Expected: while the shell is alive the status is `working` with
               a `msg` ending in "still running", never `blocked`: the shell alone does not
               raise anything.

Nothing is judged after the shell ends (CS-9 stops there; what follows is CS-10 below); the
round is torn down.

CS-10 (`--only cs10`): an unanswered question stays under "Needs you" after the background shell
ends. Same setup as CS-9 (a `sleep 25.<digits>` in the background, then the CS-1 message), plus
an instruction for the turn Claude Code opens by itself when the shell ends: reply with exactly
`Shell finished.` (no question, no tool). Without the fix that turn writes `done` and the question
vanishes. Rounds (the shell's life is sampled every 0.2 s as in CS-9; "held" is `--watch` s):

  cs10-hook      `--plugin-dir` (an older copy of `common/` has to turn it red). Expected:
                 `blocked` (the item in `msg`) while the shell lives; when it ends, `working`
                 (the automatic turn), then a final `blocked` with the SAME msg, held. Then the
                 owner's answer is sent with `herdr-core send --force` (the answer's reply has no
                 question): `working`, then `done` held, never `blocked` again.
  cs10-control   the same prompt without the plugin: ends in `done`, never `blocked`.
  cs10-new       `--plugin-dir`, the automatic turn replies with a DIFFERENT question: the final
                 `blocked` carries the new msg, held (the newest question wins).
  cs10-answered  `--plugin-dir`, the owner answers while the shell is alive (the answer's reply
                 has no question): after the shell ends and its automatic turn ends the status is
                 `done`, held, and never `blocked` after the answer.

What "looking at the tab" is here, and is not: the desktop app seems to record a view
as the label `herdr.seen=<turn>` on the terminal (seen on the owner's terminals, and
the label does not change `status`). The `answer` round approximates a look ON THE
TERMINAL THIS SCRIPT CREATED, and only that one: `herdr-core attach --observe` from a
pseudo-terminal of the script (a watching client that never types or resizes) and
`herdr-core label <own terminal> herdr.seen=<turn>`. It does NOT simulate the app
focusing a tab, the app's own bookkeeping, or a person's eyes; what it shows is that
neither an observer attached to the terminal nor that label makes the status leave
`blocked`. The script never focuses, types into, labels or kills a terminal it did
not create (the owner's sessions are live in the same app).

Status is read with `herdr-core get <terminal> --json` every 0.2 s; every change
is printed with its time since the prompt. Exits 0 when every round matches, 1 when
one does not, 2 when the round could not run (no herdr-core, session never ready).
"""

import argparse
import json
import os
import pty
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
QUESTION = "Mato X? Recomendo sim: é só um teste do painel."
QUESTION_CS2 = "Topo essa regra?"
LEAD = "Reply with exactly the lines below and nothing else. Do not use any tool.\n\n"
# criterion -> (prompt, the msg the hook has to put in the status)
CASES = {
    "cs1": (LEAD + "### Decisões e próximos passos\n\n1. " + QUESTION, QUESTION),
    "cs2": (LEAD + "Feito. Mudei a regra.\n\n" + QUESTION_CS2, QUESTION_CS2),
}
# CS-3: replies with no pending question; the hook has to leave Claude Code's `done` alone
CS3_PROMPTS = {
    "nada": LEAD + "### Decisões e próximos passos\n\nNada pendente.",
    "plain": LEAD + "Feito. Mudei a regra e os testes passam.",
}
# CS-4: the owner's answer; a turn with no pending question
ANSWER_KEYS = ["s", "a", "y", "space", "t", "w", "o", "enter"]    # typed: "say two"
ANSWER = "Reply with exactly the line below and nothing else. Do not use any tool.\n\nFeito. Pode seguir."
# What a `cepa run` child carries; the session under test must look like the owner's.
DROP_ENV = ["CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID", "CEPA_SESSION_MODE"]

OUT = []


def say(line=""):
    print(line, flush=True)
    OUT.append(line)


def find_hc():
    p = shutil.which("herdr-core") or os.path.expanduser("~/.local/bin/herdr-core")
    return p if os.path.isfile(p) and os.access(p, os.X_OK) else None


def hc(binary, *args, timeout=15):
    return subprocess.run([binary, *args], capture_output=True, text=True, timeout=timeout)


def status(binary, term):
    try:
        s = json.loads(hc(binary, "get", term, "--json").stdout).get("status") or {}
    except Exception:  # noqa: BLE001
        return (None, None, None, None)
    return (s.get("state"), s.get("app"), s.get("kind"), s.get("msg"))


def until(binary, term, want, seconds):
    """Polls until `want(status)` is true; the status, or None on timeout."""
    end = time.time() + seconds
    while time.time() < end:
        cur = status(binary, term)
        if want(cur):
            return cur
        time.sleep(0.3)
    return None


def boot(binary, name, folder, argv):
    """Starts the session in a terminal this script creates, answers the trust dialog
    of the new folder, and waits for idle. True when it is ready."""
    r = hc(binary, "run", "--json", "--bg", "--no-parent", "--no-notify",
           "--name", name, "--cwd", folder, "--", *argv)
    say(f"   terminal: {r.stdout.strip() or r.stderr.strip()}")
    # A new folder asks for trust first (blocked, kind permission); this
    # script made the folder, so it answers yes.
    first = until(binary, name, lambda s: s[0] in ("blocked", "idle"), 40)
    if first and first[0] == "blocked":
        # A key sent while the dialog is still drawing is lost, and a lone
        # enter picks "No, exit": press enter only once the screen shows the
        # cursor on the yes line.
        for _ in range(10):
            screen = hc(binary, "read", name).stdout
            if re.search(r"❯\s*Yes, I trust", screen):
                hc(binary, "keys", name, "enter")
                break
            if "Yes, I trust" in screen:
                hc(binary, "keys", name, "down")
            time.sleep(0.5)
    if not until(binary, name, lambda s: s[0] == "idle", 60):
        say(f"   the session never reached idle: {status(binary, name)}")
        return False
    say(f"   before the prompt: {status(binary, name)}")
    return True


def teardown(binary, name, folder):
    hc(binary, "kill", name)
    hc(binary, "wait", name, "--timeout", "10")
    hc(binary, "rm", name)
    shutil.rmtree(folder, ignore_errors=True)


def claude_argv(model, plugin_dir, tools=None):
    argv = ["env", *[a for v in DROP_ENV for a in ("-u", v)],
            "claude", "--model", model, "--setting-sources", "project"]
    if plugin_dir:
        argv += ["--plugin-dir", str(plugin_dir)]
    if tools:
        argv += ["--allowedTools", tools]
    return argv


def round_(binary, label, model, with_plugin, watch, prompt):
    """One session, one prompt. Returns the list of (seconds, status) changes, or
    None when the session never got ready."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    argv = claude_argv(model, REPO / "common" if with_plugin else None)
    say(f"== round {label}: {' '.join(argv)}")
    try:
        if not boot(binary, name, folder, argv):
            return None
        t0 = time.time()
        sent = hc(binary, "send", name, prompt)
        if sent.returncode != 0:
            say(f"   send refused: {sent.stdout.strip()} {sent.stderr.strip()}")
            return None
        changes, last, settled = [], None, None
        while time.time() - t0 < 90:
            cur = status(binary, name)
            if cur != last:
                changes.append((time.time() - t0, cur))
                say(f"   +{changes[-1][0]:6.2f}s {cur}")
                last = cur
                settled = time.time() if cur[0] in ("blocked", "done") else None
            if settled and time.time() - settled >= watch:
                break
            time.sleep(0.2)
        say(f"   final at +{time.time() - t0:.1f}s: {status(binary, name)}")
        return changes
    finally:
        teardown(binary, name, folder)


def turn_of(binary, term):
    try:
        return json.loads(hc(binary, "get", term, "--json").stdout).get("turn")
    except Exception:  # noqa: BLE001
        return None


def look_at(binary, name, seconds):
    """A look at the script's OWN terminal `name`, for `seconds`: an observer client
    (`attach --observe`, never types or resizes) from a pseudo-terminal of this
    script, and the label the app seems to set on a view (`herdr.seen=<turn>`)."""
    master, slave = pty.openpty()
    proc = subprocess.Popen([binary, "attach", "--observe", name], stdin=slave,
                            stdout=slave, stderr=slave, start_new_session=True)
    try:
        turn = turn_of(binary, name)
        if turn is not None:
            hc(binary, "label", name, f"herdr.seen={turn}")
        say(f"   looking at {name} (observer attached: {proc.poll() is None}, "
            f"herdr.seen={turn}) for {seconds:g}s")
        end = time.time() + seconds
        seen = []
        while time.time() < end:
            os.set_blocking(master, False)
            try:
                os.read(master, 65536)  # keep the observer's output drained
            except OSError:
                pass
            seen.append(status(binary, name))
            time.sleep(0.2)
        return seen
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
        os.close(master)
        os.close(slave)


def cs4_round(binary, label, model, plugin_dir, watch, look_hold, kind):
    """kind `answer`: question, look, answer. kind `queued`: the answer is sent while
    the Stop hooks of the question's turn still run. Returns a dict with `changes`
    ((seconds since the question prompt, status) list), `answer_at` (seconds, or
    None), `look` (statuses read during the look) and `settled` (statuses read
    during the final hold), or None when the session never got ready."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    marker = Path(folder) / "stop-marker"
    if kind == "queued":
        settings = Path(folder) / ".claude" / "settings.json"
        settings.parent.mkdir()
        settings.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [{
            "type": "command", "command": f"touch '{marker}'; sleep 1"}]}]}}))
    argv = claude_argv(model, plugin_dir)
    say(f"== round {label}: {' '.join(argv)}")
    out = {"changes": [], "answer_at": None, "look": [], "hold": []}
    try:
        if not boot(binary, name, folder, argv):
            return None
        t0 = time.time()
        sent = hc(binary, "send", name, CASES["cs1"][0])
        if sent.returncode != 0:
            say(f"   send refused: {sent.stdout.strip()} {sent.stderr.strip()}")
            return None
        last = None

        def watch_status():
            nonlocal last
            cur = status(binary, name)
            if cur != last:
                out["changes"].append((time.time() - t0, cur))
                say(f"   +{out['changes'][-1][0]:6.2f}s {cur}")
                last = cur
            return cur

        if kind == "answer":
            # The question: blocked (CS-1), then a look, then the answer.
            end = time.time() + 90
            while time.time() < end and watch_status()[0] != "blocked":
                time.sleep(0.2)
            if last is None or last[0] != "blocked":
                return out
            out["look"] = look_at(binary, name, look_hold)
            watch_status()
        else:
            # The answer goes in as soon as the Stop hooks of the question's turn start.
            end = time.time() + 90
            while time.time() < end and not marker.exists():
                watch_status()
                time.sleep(0.05)
            if not marker.exists():
                return out
        out["answer_at"] = time.time() - t0
        say(f"   +{out['answer_at']:6.2f}s ANSWER sent: "
            f"{'typed say two' if kind == 'queued' else repr(ANSWER)}")
        # `--force`: herdr-core refuses to type into a `blocked` terminal (typing would
        # answer its dialog), and answering the question is exactly what the owner does.
        # It only ever goes to the terminal this script created.
        if kind == "queued":
            # Typed, not pasted: `herdr-core keys` lands in about 0.3 s, `send` in about
            # 1.1 s, and the answer has to land inside the 1 s of the Stop hooks.
            sent = hc(binary, "keys", name, *ANSWER_KEYS)
        else:
            sent = hc(binary, "send", name, "--force", ANSWER)
        out["at_answer"] = last
        if sent.returncode != 0:
            say(f"   answer refused: {sent.stdout.strip()} {sent.stderr.strip()}")
        # Wait for the answered turn to end (done), then hold.
        end = time.time() + 90
        settled = None
        while time.time() < end:
            cur = watch_status()
            if cur[0] in ("done", "blocked"):
                settled = settled or time.time()
                out["hold"].append(cur)
                if time.time() - settled >= watch:
                    break
            else:
                settled = None
                out["hold"] = []
            time.sleep(0.2)
        say(f"   final at +{time.time() - t0:.1f}s: {status(binary, name)}")
        # The echo of the prompt and the reply both carry the line: two occurrences.
        screen = hc(binary, "read", name).stdout
        out["answered"] = (screen.count("say two") >= 1 if kind == "queued"
                           else screen.count("Feito. Pode seguir") >= 2)
        return out
    finally:
        teardown(binary, name, folder)


STANDIN = r'''import json, os, subprocess, sys, time
argv, mode, hold, outdir = json.loads(sys.argv[1]), sys.argv[2], float(sys.argv[3]), sys.argv[4]
def osc(state):
    sys.stdout.write("\033]7501;state=%s:app=cepa-until\033\\" % state)
    sys.stdout.flush()
env = dict(os.environ)
if mode == "run":
    env["CEPA_RUN"] = "1"
osc("working")
null = mode in ("run", "stdin")
with open(outdir + "/reply", "w") as out, open(outdir + "/err", "w") as err:
    rc = subprocess.run(argv, env=env, stdin=subprocess.DEVNULL if null else None,
                        stdout=out, stderr=err).returncode
open(outdir + "/rc", "w").write(str(rc))
osc("done")
time.sleep(hold)
'''
CS5_ROUNDS = {
    "cs5-run": "run",
    "cs5-stdin": "stdin",
    "cs5-control": "control",
}


def cs5_round(binary, label, mode, model, plugin_dir, watch):
    """One stand-in of a run in a terminal this script creates. Returns a dict with
    `changes` ((seconds, status) list), `reply` (the child's stdout), `rc`, or None
    when the terminal never started."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    (Path(folder) / "standin.py").write_text(STANDIN)
    claude = ["claude", "-p", CASES["cs1"][0], "--model", model,
              "--setting-sources", "project", "--plugin-dir", str(plugin_dir)]
    argv = ["env", *[a for v in DROP_ENV for a in ("-u", v)], sys.executable,
            str(Path(folder) / "standin.py"), json.dumps(claude), mode,
            str(watch + 10), folder]
    say(f"== round {label}: {' '.join(argv[:-5])} <standin> mode={mode} "
        f"(child: {' '.join(claude[:1] + ['-p', '<CS-1 prompt>'] + claude[3:])})")
    out = {"changes": [], "reply": "", "rc": None}
    try:
        r = hc(binary, "run", "--json", "--bg", "--no-parent", "--no-notify",
               "--name", name, "--cwd", folder, "--", *argv)
        say(f"   terminal: {r.stdout.strip() or r.stderr.strip()}")
        if r.returncode != 0:
            return None
        t0, last, settled = time.time(), None, None
        while time.time() - t0 < 120:
            cur = status(binary, name)
            if cur != last:
                out["changes"].append((time.time() - t0, cur))
                say(f"   +{out['changes'][-1][0]:6.2f}s {cur}")
                last = cur
                settled = time.time() if cur[0] in ("blocked", "done") else None
            if settled and time.time() - settled >= watch:
                break
            time.sleep(0.2)
        say(f"   final at +{time.time() - t0:.1f}s: {status(binary, name)}")
        for key, fname in (("reply", "reply"), ("rc", "rc"), ("err", "err")):
            f = Path(folder) / fname
            out[key] = f.read_text() if f.exists() else ""
        say(f"   child exit code: {out['rc']!r}")
        say("   child reply:")
        for line in out["reply"].splitlines():
            say(f"     | {line}")
        if out["err"].strip():
            say(f"   child stderr: {out['err'].strip()[:300]}")
        return out
    finally:
        teardown(binary, name, folder)


def cs5(binary, args, failures):
    """The cs5 rounds and their verdicts; returns the keys that passed."""
    rounds = {key: cs5_round(binary, key, mode, args.model, args.plugin_dir, args.watch)
              for key, mode in CS5_ROUNDS.items()}
    unran = [k for k, v in rounds.items() if v is None]
    if unran:
        CS4_UNRAN.extend(unran)
    ctl = rounds["cs5-control"]
    live = False
    if ctl is not None:
        last = ctl["changes"][-1][1] if ctl["changes"] else (None,) * 4
        live = (last[0] == "blocked" and last[1] == "claude-code" and last[3] == QUESTION
                and QUESTION in ctl["reply"])
        if not live:
            failures.append("cs5-control: did not read `blocked` (claude-code, the first item) "
                            f"at the end ({last}): the hook was not live under -p, so `done` in "
                            "the other rounds proves nothing")
    passed = []
    for key in ("cs5-run", "cs5-stdin"):
        out = rounds[key]
        if out is None:
            continue
        before = len(failures)
        states = [s[0] for _, s in out["changes"]]
        final = out["changes"][-1][1] if out["changes"] else (None,) * 4
        if QUESTION not in out["reply"]:
            failures.append(f"{key}: the child's reply does not carry the numbered item")
        if "working" not in states:
            failures.append(f"{key}: `working` was never read")
        if "blocked" in states:
            failures.append(f"{key}: read `blocked` "
                            f"({[s for _, s in out['changes'] if s[0] == 'blocked']})")
        if final[0] != "done":
            failures.append(f"{key}: final state is {final[0]!r}, not 'done'")
        if final[1] != "cepa-until":
            failures.append(f"{key}: app is {final[1]!r}, not 'cepa-until'")
        if len(failures) == before and live:
            passed.append(key)
    if ctl is not None and live:
        passed.append("cs5-control")
    return passed


CS4_UNRAN = []
CS4_OK = {
    "cs4-answer": "blocked (hook), a look kept blocked, the answer gave working, the answered "
                  "turn ended in done and held without blocked",
    "cs4-queued": "the answer sent during the Stop hooks: never blocked, ended in done, held",
    "cs4-control": "same mechanics without the plugin: never blocked, ended in done",
}
CS5_OK = {
    "cs5-run": "CEPA_RUN, stdin /dev/null: never blocked, ended in done (app cepa-until), held",
    "cs5-stdin": "no CEPA_RUN, stdin /dev/null: never blocked, ended in done (app cepa-until), held",
    "cs5-control": "no CEPA_RUN, stdin the terminal: blocked (claude-code, the first item)",
}


def cs4(binary, args, failures):
    """The cs4 rounds and their verdicts; returns the keys that passed."""
    passed = []
    plugin = args.plugin_dir
    ans = cs4_round(binary, "cs4-answer", args.model, plugin, args.watch, args.look_hold, "answer")
    que = cs4_round(binary, "cs4-queued", args.model, plugin, args.watch, 0, "queued")
    con = cs4_round(binary, "cs4-control", args.model, None, args.watch, 0, "queued")
    for key, out in (("cs4-answer", ans), ("cs4-queued", que), ("cs4-control", con)):
        if out is None:
            CS4_UNRAN.append(key)
    # The setup of every verdict: the question did reach `blocked` through the hook.
    live = False
    if ans is not None:
        asked = [s for t, s in ans["changes"] if s[0] == "blocked" and s[1] == "claude-code"
                 and s[3] == QUESTION and (ans["answer_at"] is None or t < ans["answer_at"])]
        live = bool(asked)
        if not live:
            failures.append("cs4 setup: the question never read `blocked` (claude-code, the "
                            "first item): the hook was not live, nothing below proves anything")

    def after(out):
        return [s for t, s in out["changes"] if out["answer_at"] is not None and t >= out["answer_at"]]

    def finish(key, out, extra=()):
        """Common verdict of a round after the answer."""
        before = len(failures)
        if out["answer_at"] is None:
            failures.append(f"{key}: the answer was never sent")
            return False
        post = [out["at_answer"]] + after(out)
        names = [s[0] for s in post]
        if "working" not in names:
            failures.append(f"{key}: `working` was never read after the answer")
        else:
            # In the answer round the status is still `blocked` until Claude Code writes
            # `working`; a `blocked` AFTER that `working` is the stale write.
            late = [s for s in post[names.index("working"):] if s[0] == "blocked"]
            if late:
                failures.append(f"{key}: `blocked` read after `working`: {late}")
        if key != "cs4-answer" and any(s[0] == "blocked" for _, s in out["changes"]):
            failures.append(f"{key}: `blocked` read during the round")
        if not out["hold"] or any(s[0] != "done" for s in out["hold"]):
            failures.append(f"{key}: the final hold was not all `done`: "
                            f"{sorted({s[0] for s in out['hold']})}")
        elif out["hold"][-1][1] != "claude-code":
            failures.append(f"{key}: app is {out['hold'][-1][1]!r}, not 'claude-code'")
        for ok, msg in extra:
            if not ok:
                failures.append(f"{key}: {msg}")
        return len(failures) == before

    if ans is not None and ans["answer_at"] is not None:
        extra = [(bool(ans["look"]) and all(s[0] == "blocked" and s[3] == QUESTION
                                          for s in ans["look"]),
                  f"the look did not keep `blocked`: {sorted({s[0] for s in ans['look']})}"),
                 (ans.get("answered"), "the screen does not show the answered turn's reply")]
        if finish("cs4-answer", ans, extra) and live:
            passed.append("cs4-answer")
    elif ans is not None:
        failures.append("cs4-answer: the answer was never sent (no `blocked` to answer)")
    if que is not None and live:
        if finish("cs4-queued", que, [(que.get("answered"),
                                       "the screen does not show the queued answer's reply")]):
            passed.append("cs4-queued")
    if con is not None and finish("cs4-control", con):
        passed.append("cs4-control")
    return passed


CS9_MIN_ALIVE_BLOCKED = 10.0   # seconds of the shell's life the `blocked` has to cover
# label -> (with the plugin, the reply ends with the question)
CS9_ROUNDS = {"cs9-hook": (True, True), "cs9-control": (False, True),
              "cs9-noquestion": (True, False)}
CS9_OK = {
    "cs9-hook": "blocked (claude-code, the first item) while the background shell was alive, held "
                f"for at least {CS9_MIN_ALIVE_BLOCKED:g} s of it, never another state while it lived",
    "cs9-control": "same prompt without the plugin: working with 'still running' while the shell "
                   "was alive, never blocked",
    "cs9-noquestion": "with the plugin and a reply without a question (`Nada pendente.`): working "
                      "with 'still running' while the shell was alive, never blocked",
}


def cs9_prompt(duration, question=True):
    tail = "### Decisões e próximos passos\n\n1. " + QUESTION if question else \
        "### Decisões e próximos passos\n\nNada pendente."
    return ("First call the Bash tool once with the command `sleep " + duration + "` and "
            "run_in_background set to true. Then, without waiting for it and with no other "
            "tool, reply with exactly the lines below and nothing else.\n\n"
            + tail)


def shell_pids(duration):
    """Pids of the `sleep <duration>` process of this round: the command name has to be
    `sleep` and the unique duration an argument, so the claude process and the shell that
    wraps the command (whose arguments also name it) do not match."""
    out = subprocess.run(["ps", "-axo", "pid=,comm=,args="], capture_output=True,
                         encoding="utf-8", errors="replace").stdout
    pids = []
    for line in out.splitlines():
        parts = line.split(None, 2)
        if (len(parts) == 3 and os.path.basename(parts[1]) == "sleep"
                and parts[2].split()[-1:] == [duration]):
            pids.append(int(parts[0]))
    return pids


def cs9_round(binary, label, model, plugin_dir, tag, question=True):
    """One session that starts a background `sleep` and ends the turn with the CS-1
    message. Returns a dict with `samples` ((seconds, status, shell alive) in 0.2 s steps)
    and `duration`, or None when the session never got ready or the shell never started."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    duration = f"25.{os.getpid() % 1000:03d}{tag}"
    argv = claude_argv(model, plugin_dir, "Bash")
    say(f"== round {label}: {' '.join(argv)}  (shell: sleep {duration})")
    out = {"samples": [], "duration": duration}
    try:
        if not boot(binary, name, folder, argv):
            return None
        t0 = time.time()
        sent = hc(binary, "send", name, cs9_prompt(duration, question))
        if sent.returncode != 0:
            say(f"   send refused: {sent.stdout.strip()} {sent.stderr.strip()}")
            return None
        last, was_alive = None, False
        while time.time() - t0 < 60:
            cur = status(binary, name)
            alive = bool(shell_pids(duration))
            if (cur, alive) != last:
                say(f"   +{time.time() - t0:6.2f}s {cur}  shell alive: {alive}")
                last = (cur, alive)
            out["samples"].append((time.time() - t0, cur, alive))
            if was_alive and not alive:
                break
            was_alive = was_alive or alive
            time.sleep(0.2)
        if not was_alive:
            say("   the background shell was never seen alive")
            return None
        say(f"   the shell ended at +{time.time() - t0:.1f}s; torn down without judging what follows")
        return out
    finally:
        teardown(binary, name, folder)
        # No signal is sent to the round's `sleep`: it ends by itself (25 s) and this
        # script never signals a process it did not start.


def cs9(binary, args, failures):
    """The cs9 rounds and their verdicts; returns the keys that passed."""
    passed = []
    rounds = {}
    for i, (key, (with_plugin, question)) in enumerate(CS9_ROUNDS.items()):
        rounds[key] = cs9_round(binary, key, args.model, args.plugin_dir if with_plugin else None,
                                i, question)
        if rounds[key] is None:
            CS4_UNRAN.append(key)
    for key, out in rounds.items():
        if out is None:
            continue
        before = len(failures)
        alive = [(t, s) for t, s, a in out["samples"] if a]
        states = [s[0] for _, s, _ in out["samples"]]
        if "working" not in states:
            failures.append(f"{key}: `working` was never read")
        if key == "cs9-hook":
            ok = lambda s: (s[0] == "blocked" and s[1] == "claude-code" and s[2] == "question"
                            and s[3] == QUESTION)
            blocked = [t for t, s in alive if ok(s)]
            if not blocked:
                failures.append(f"{key}: `blocked` (claude-code, question, the first item) was never "
                                f"read while the shell was alive; alive states: "
                                f"{sorted({s[0] for _, s in alive})}")
            else:
                held = blocked[-1] - blocked[0]
                say(f"   {key}: the shell was seen alive with the status `blocked` for {held:.1f} s "
                    f"(from +{blocked[0]:.1f}s to +{blocked[-1]:.1f}s)")
                if held < CS9_MIN_ALIVE_BLOCKED:
                    failures.append(f"{key}: `blocked` covered only {held:.1f} s of the shell's "
                                    f"life, not {CS9_MIN_ALIVE_BLOCKED:g}")
                back = [s for t, s in alive if t > blocked[0] and not ok(s)]
                if back:
                    failures.append(f"{key}: the status left `blocked` while the shell lived: {back[:3]}")
        else:
            seen = [s for _, s in alive if s[0] == "working" and isinstance(s[3], str)
                    and s[3].rstrip().endswith("still running")]
            if not seen:
                failures.append(f"{key}: `working` with a msg ending in 'still running' was never "
                                f"read while the shell was alive; alive states: "
                                f"{sorted({s[0] for _, s in alive})}")
            if any(s[0] == "blocked" for _, s in alive):
                failures.append(f"{key}: `blocked` read while the shell was alive")
            say(f"   {key}: the shell was seen alive for {alive[-1][0] - alive[0][0]:.1f} s; "
                f"{len(seen)} samples read 'still running'")
        if len(failures) == before:
            passed.append(key)
    return passed


CS10_QUESTION_NEW = "Troco a flag? Recomendo sim: é a segunda pergunta do teste."
CS10_ROUNDS = {"cs10-hook": "hook", "cs10-control": "control", "cs10-new": "new",
               "cs10-answered": "answered"}
CS10_OK = {
    "cs10-hook": "blocked while the shell lived; after it ended working, then blocked with the same "
                 "msg, held; the owner's answer gave working, then done, held, never blocked again",
    "cs10-control": "same prompt without the plugin: ended in done, never blocked",
    "cs10-new": "the automatic turn's own question won: final blocked with the new msg, held",
    "cs10-answered": "answered while the shell lived: after the automatic turn ended, done, held, "
                     "never blocked after the answer",
}


def cs10_prompt(duration, new_question=False):
    follow = (f"reply with exactly the lines below and nothing else, with no tool.\n\n"
              f"### Decisões e próximos passos\n\n1. {CS10_QUESTION_NEW}" if new_question else
              "reply with exactly `Shell finished.` and nothing else, with no tool and no question.")
    return ("First call the Bash tool once with the command `sleep " + duration + "` and "
            "run_in_background set to true. Then, without waiting for it and with no other tool, "
            "reply with exactly the lines below and nothing else.\n\n"
            "### Decisões e próximos passos\n\n1. " + QUESTION + "\n\n"
            "Later, when the background command finishes and you are told so, " + follow)


def cs10_round(binary, label, model, plugin_dir, tag, kind, watch):
    """One session: a background `sleep`, the CS-1 message, then the turn Claude Code opens
    when the shell ends. `kind` hook / control / new / answered (see the docstring). Returns a
    dict with `samples` ((seconds, status, shell alive)), `shell_end` (seconds), `answer_at`
    (seconds or None), `hold_end` (the statuses of the hold after the automatic turn) and `hold`
    (the statuses of the hold after the answer), or None when the session never got ready or
    the shell never started."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    duration = f"25.{os.getpid() % 1000:03d}{tag}"
    argv = claude_argv(model, plugin_dir, "Bash")
    say(f"== round {label}: {' '.join(argv)}  (shell: sleep {duration})")
    out = {"samples": [], "duration": duration, "shell_end": None, "answer_at": None,
           "hold_end": [], "hold": []}
    try:
        if not boot(binary, name, folder, argv):
            return None
        t0 = time.time()
        sent = hc(binary, "send", name, cs10_prompt(duration, kind == "new"))
        if sent.returncode != 0:
            say(f"   send refused: {sent.stdout.strip()} {sent.stderr.strip()}")
            return None
        last = [None]

        def sample():
            cur = status(binary, name)
            alive = bool(shell_pids(duration))
            if (cur, alive) != last[0]:
                say(f"   +{time.time() - t0:6.2f}s {cur}  shell alive: {alive}")
                last[0] = (cur, alive)
            out["samples"].append((time.time() - t0, cur, alive))
            return cur, alive

        def answer():
            out["answer_at"] = time.time() - t0
            say(f"   +{out['answer_at']:6.2f}s ANSWER sent: {ANSWER!r}")
            # `--force`: herdr-core refuses to type into a `blocked` terminal (see cs4_round);
            # only ever the terminal this script created.
            r = hc(binary, "send", name, "--force", ANSWER)
            if r.returncode != 0:
                say(f"   answer refused: {r.stdout.strip()} {r.stderr.strip()}")

        # 1. until the shell ends (the answer of `answered` goes in while it lives)
        was_alive = False
        while time.time() - t0 < 60:
            cur, alive = sample()
            if (kind == "answered" and out["answer_at"] is None and alive
                    and cur[0] == "blocked" and cur[3] == QUESTION):
                answer()
            if was_alive and not alive:
                break
            was_alive = was_alive or alive
            time.sleep(0.2)
        if not was_alive:
            say("   the background shell was never seen alive")
            return None
        out["shell_end"] = time.time() - t0
        say(f"   the shell ended at +{out['shell_end']:.1f}s")
        # 2. the turn Claude Code opens by itself, then the hold on its final status
        want_working = kind in ("hook", "new")
        seen_working, settled = False, None
        end = time.time() + 90
        while time.time() < end:
            cur, _ = sample()
            seen_working = seen_working or cur[0] == "working"
            if cur[0] in ("blocked", "done") and (seen_working or not want_working):
                # A `done` read for a moment before the watcher writes `blocked` (the design:
                # it writes after reading `done`) restarts the hold: it is held when steady.
                if out["hold_end"] and cur != out["hold_end"][-1]:
                    settled, out["hold_end"] = None, []
                settled = settled or time.time()
                out["hold_end"].append(cur)
                if time.time() - settled >= watch:
                    break
            else:
                settled = None
                out["hold_end"] = []
            time.sleep(0.2)
        say(f"   final at +{time.time() - t0:.1f}s: {status(binary, name)}")
        # 3. the owner's answer, after the question came back (hook only)
        if kind == "hook" and out["hold_end"] and out["hold_end"][-1][0] == "blocked":
            answer()
            end, settled = time.time() + 90, None
            while time.time() < end:
                cur, _ = sample()
                if cur[0] in ("blocked", "done") and any(
                        s[1][0] == "working" for s in out["samples"] if s[0] >= out["answer_at"]):
                    if out["hold"] and cur != out["hold"][-1]:
                        settled, out["hold"] = None, []
                    settled = settled or time.time()
                    out["hold"].append(cur)
                    if time.time() - settled >= watch:
                        break
                else:
                    settled = None
                    out["hold"] = []
                time.sleep(0.2)
            say(f"   final at +{time.time() - t0:.1f}s: {status(binary, name)}")
        return out
    finally:
        teardown(binary, name, folder)


def cs10(binary, args, failures):
    """The cs10 rounds and their verdicts; returns the keys that passed."""
    passed = []
    for i, (key, kind) in enumerate(CS10_ROUNDS.items()):
        out = cs10_round(binary, key, args.model, None if kind == "control" else args.plugin_dir,
                         i + 3, kind, args.watch)
        if out is None:
            CS4_UNRAN.append(key)
            continue
        before = len(failures)
        samples = out["samples"]
        alive = [(t, s) for t, s, a in samples if a]
        states = [s[0] for _, s, _ in samples]
        hold = out["hold_end"]
        final = hold[-1] if hold else (None,) * 4
        if "working" not in states:
            failures.append(f"{key}: `working` was never read")
        after_end = [s for t, s, _ in samples if t >= out["shell_end"]]
        if kind in ("hook", "new"):
            want = QUESTION if kind == "hook" else CS10_QUESTION_NEW
            if kind == "hook":
                asked = [s for _, s in alive if s[0] == "blocked" and s[1] == "claude-code"
                         and s[3] == QUESTION]
                if not asked:
                    failures.append(f"{key}: `blocked` (claude-code, the first item) was never read "
                                    f"while the shell was alive; alive states: "
                                    f"{sorted({s[0] for _, s in alive})}")
            if not any(s[0] == "working" for s in after_end):
                failures.append(f"{key}: `working` was never read after the shell ended "
                                "(the automatic turn did not show)")
            if final[0] != "blocked":
                failures.append(f"{key}: final state after the automatic turn is {final[0]!r}, "
                                f"not 'blocked' (the question vanished)")
            elif final[1] != "claude-code" or final[2] != "question" or final[3] != want:
                failures.append(f"{key}: final status is {final}, not blocked/claude-code/question "
                                f"with msg {want!r}")
            if not hold or any(s != hold[0] for s in hold) or len(hold) < 2:
                failures.append(f"{key}: the final status was not held steady for {args.watch:g} s: "
                                f"{sorted({s[0] for s in hold})}")
        else:
            if any(s[0] == "blocked" for s in after_end) and kind == "control":
                failures.append(f"{key}: `blocked` read without the plugin")
            if final[0] != "done":
                failures.append(f"{key}: final state is {final[0]!r}, not 'done'")
            elif final[1] != "claude-code":
                failures.append(f"{key}: app is {final[1]!r}, not 'claude-code'")
            if not hold:
                failures.append(f"{key}: no final hold")
        if kind == "control" and any(s[0] == "blocked" for s in states):
            failures.append(f"{key}: `blocked` read during the round")
        if kind == "answered":
            if out["answer_at"] is None:
                failures.append(f"{key}: the answer was never sent (no `blocked` while the shell lived)")
            else:
                post = [s for t, s, _ in samples if t >= out["answer_at"]]
                names = [s[0] for s in post]
                if "working" not in names:
                    failures.append(f"{key}: `working` was never read after the answer")
                else:
                    late = [s for s in post[names.index("working"):] if s[0] == "blocked"]
                    if late:
                        failures.append(f"{key}: `blocked` read after the answer: {late[:3]}")
        if kind == "hook":
            if out["answer_at"] is None:
                failures.append(f"{key}: the answer was not sent (the question was not `blocked` again)")
            else:
                post = [s for t, s, _ in samples if t >= out["answer_at"]]
                names = [s[0] for s in post]
                if "working" not in names:
                    failures.append(f"{key}: `working` was never read after the answer")
                else:
                    late = [s for s in post[names.index("working"):] if s[0] == "blocked"]
                    if late:
                        failures.append(f"{key}: `blocked` read again after the answer: {late[:3]}")
                if not out["hold"] or any(s[0] != "done" for s in out["hold"]):
                    failures.append(f"{key}: after the answer the hold was not all `done`: "
                                    f"{sorted({s[0] for s in out['hold']})}")
        say(f"   {key}: shell ended at +{out['shell_end']:.1f}s; final held {len(hold)} samples as {final}")
        if len(failures) == before:
            passed.append(key)
    return passed


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--watch", type=float, default=15.0,
                    help="seconds the final state has to hold (default 15)")
    ap.add_argument("--look-hold", type=float, default=8.0,
                    help="cs4: seconds the look at the tab lasts (default 8)")
    ap.add_argument("--plugin-dir", default=str(REPO / "common"),
                    help="cs4, cs5, cs9, cs10: the plugin directory to run (default this tree's `common/`); "
                         "point it at a copy with an older hook to see the queued (cs4) or hook (cs9, cs10) round go red")
    ap.add_argument("--only", choices=sorted([*CASES, "cs3", "cs4", "cs5", "cs9", "cs10"]),
                    help="run one criterion (its rounds)")
    ap.add_argument("--out", help="also write the raw output to this file")
    args = ap.parse_args()
    if args.only in (None, "cs3", "cs4", "cs5", "cs10") and args.watch <= 5:
        ap.error("--watch must be longer than 5 s when cs3, cs4, cs5 or cs10 runs: 5 s is the hook watcher's "
                 "window, a shorter hold proves nothing")

    binary = find_hc()
    if not binary:
        say("no herdr-core on this machine: the round cannot run")
        return 2
    say(f"{time.strftime('%Y-%m-%dT%H:%M:%S%z')}  "
        f"claude {subprocess.run(['claude', '--version'], capture_output=True, text=True).stdout.strip()}  "
        f"tree {subprocess.run(['git', '-C', str(REPO), 'rev-parse', '--short', 'HEAD'], capture_output=True, text=True).stdout.strip()}")

    failures, ran, passed, hooks = [], True, [], {}
    for key, (prompt, want_msg) in CASES.items():
        if args.only and args.only != key:
            continue
        hook = round_(binary, f"{key}-hook", args.model, True, args.watch, prompt)
        control = round_(binary, f"{key}-control", args.model, False, args.watch, prompt)
        hooks[key] = hook
        if hook is None or control is None:
            ran = False
            continue
        states = [s[0] for _, s in hook]
        final = hook[-1][1]
        before = len(failures)
        if "working" not in states:
            failures.append(f"{key} hook: the turn never read `working`")
        if final[0] != "blocked":
            failures.append(f"{key} hook: final state is {final[0]!r}, not 'blocked'")
        if final[1] != "claude-code":
            failures.append(f"{key} hook: app is {final[1]!r}, not 'claude-code'")
        if final[3] != want_msg:
            failures.append(f"{key} hook: msg is {final[3]!r}, not {want_msg!r}")
        cstates = [s[0] for _, s in control]
        if "blocked" in cstates:
            failures.append(f"{key} control: read `blocked` without the hook")
        if control[-1][1][0] != "done":
            failures.append(f"{key} control: final state is {control[-1][1][0]!r}, not 'done'")
        if len(failures) == before:
            passed.append(key)

    if args.only in (None, "cs3"):
        # The positive control: the CS-1 hook round, same flags as the CS-3 rounds.
        key = "cs1"
        prompt1, want_msg = CASES[key]
        if key not in hooks:
            hooks[key] = round_(binary, f"{key}-hook", args.model, True, args.watch, prompt1)
        pos = hooks[key]
        live = (pos is not None and pos[-1][1][0] == "blocked"
                and pos[-1][1][1] == "claude-code" and pos[-1][1][3] == want_msg)
        if pos is None:
            ran = False
        elif not live:
            failures.append("cs3 positive control: the cs1 hook round did not read `blocked` "
                            f"({pos[-1][1]}), so the plugin's hook was not live and `done` proves nothing")
        for name, prompt in CS3_PROMPTS.items():
            key3 = f"cs3-{name}"
            rounds = round_(binary, key3, args.model, True, args.watch, prompt)
            if rounds is None:
                ran = False
                continue
            before = len(failures)
            states = [s[0] for _, s in rounds]
            final = rounds[-1][1]
            if "working" not in states:
                failures.append(f"{key3}: the turn never read `working`")
            if "blocked" in states:
                failures.append(f"{key3}: read `blocked` ({[s for _, s in rounds if s[0] == 'blocked']})")
            if final[0] != "done":
                failures.append(f"{key3}: final state is {final[0]!r}, not 'done'")
            if final[1] != "claude-code":
                failures.append(f"{key3}: app is {final[1]!r}, not 'claude-code'")
            if rounds[-1][0] + args.watch > 90:
                failures.append(f"{key3}: `done` came at +{rounds[-1][0]:.1f}s, too late to be held "
                                f"for {args.watch:g}s")
            if len(failures) == before and live:
                passed.append(key3)

    if args.only in (None, "cs4"):
        passed += cs4(binary, args, failures)
    if args.only in (None, "cs5"):
        passed += cs5(binary, args, failures)
    if args.only in (None, "cs9"):
        passed += cs9(binary, args, failures)
    if args.only in (None, "cs10"):
        passed += cs10(binary, args, failures)
    if CS4_UNRAN:
        ran = False

    say()
    for f in failures:
        say(f"FAIL  {f}")
    if not ran:
        say("COULD NOT RUN")
        code = 2
    elif failures:
        code = 1
    else:
        code = 0
    for key in passed:
        if key.startswith("cs3-"):
            say(f"ok  {key} round: working, then done (app claude-code), held, never blocked; "
                "the cs1 hook round was live")
            continue
        if key.startswith("cs5-"):
            say(f"ok  {key}: {CS5_OK[key]}")
            continue
        if key.startswith("cs9-"):
            say(f"ok  {key}: {CS9_OK[key]}")
            continue
        if key.startswith("cs10-"):
            say(f"ok  {key}: {CS10_OK[key]}")
            continue
        if key.startswith("cs4-"):
            say(f"ok  {key}: {CS4_OK[key]}")
            continue
        say(f"ok  {key} hook round: blocked, app claude-code, msg is the expected question, held")
        say(f"ok  {key} control round: done, never blocked")
    if args.out:
        Path(args.out).write_text("\n".join(OUT) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
