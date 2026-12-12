#!/usr/bin/env python3
"""End to end for `docs/spec/pergunta-do-cepa-aparece-no-herdr.md`, CS-1 and CS-3: a
real interactive Claude Code session, in a terminal of the Herdr desktop app, ends
a turn with a numbered "Decisões e próximos passos" and goes under "Needs you"
(CS-1), or ends a turn without a pending question and keeps Claude Code's own
"Done" (CS-3).

It is NOT part of the suite (`tests/run-all.sh` only runs `test_*.py`): it needs
the Herdr desktop app open on this machine, opens one terminal per round in it
(and removes them), calls the real `claude` (four short haiku turns) and takes
about four minutes. Run it by hand when touching `common/hooks/herdr-needs-you.py`,
or when Claude Code or herdr-core changes version:

    python3 tests/e2e_herdr_needs_you.py
    python3 tests/e2e_herdr_needs_you.py --out docs/proof/<key>.live.txt
    python3 tests/e2e_herdr_needs_you.py --only cs3      (one criterion, its rounds)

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
           the first numbered item in `msg`, and still reads it 15 s later.
  control  the same prompt without `--plugin-dir`. Expected: `done`, never
           `blocked`. If this round ever reads `blocked`, Claude Code learned to
           do it by itself and the hook can go.

CS-3: two rounds WITH the plugin (`--plugin-dir`), each with a prompt whose reply has
no pending question: a `### Decisões e próximos passos` section with `Nada
pendente.`, and a plain message. Expected: the turn goes through `working`, ends in
`done` with app `claude-code`, holds it for `--watch` seconds (longer than the
5 s the hook's watcher polls for, so a late `blocked` would show) and never reads
`blocked`. `done` alone proves nothing if the plugin's hook was not live, so the CS-1
hook round runs too as a positive control (with `--only cs3` it runs first, alone,
without its control round); it has to read `blocked`, or the cs3 verdict is void.

Status is read with `herdr-core get <terminal> --json` every 0.2 s; every change
is printed with its time since the prompt. Exits 0 when every round matches, 1 when
one does not, 2 when the round could not run (no herdr-core, session never ready).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
QUESTION = "Mato X? Recomendo sim: é só um teste do painel."
LEAD = "Reply with exactly the lines below and nothing else. Do not use any tool.\n\n"
# criterion -> (prompt, the msg the hook has to put in the status)
CASES = {
    "cs1": (LEAD + "### Decisões e próximos passos\n\n1. " + QUESTION, QUESTION),
}
# CS-3: replies with no pending question; the hook has to leave Claude Code's `done` alone
CS3_PROMPTS = {
    "nada": LEAD + "### Decisões e próximos passos\n\nNada pendente.",
    "plain": LEAD + "Feito. Mudei a regra e os testes passam.",
}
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


def round_(binary, label, model, with_plugin, watch, prompt):
    """One session, one prompt. Returns the list of (seconds, status) changes, or
    None when the session never got ready."""
    name = f"cs-e2e-{label}-{os.getpid()}"
    folder = tempfile.mkdtemp(prefix="cs-e2e-")
    argv = ["env", *[a for v in DROP_ENV for a in ("-u", v)],
            "claude", "--model", model, "--setting-sources", "project"]
    if with_plugin:
        argv += ["--plugin-dir", str(REPO / "common")]
    say(f"== round {label}: {' '.join(argv)}")
    try:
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
            return None
        say(f"   before the prompt: {status(binary, name)}")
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
        hc(binary, "kill", name)
        hc(binary, "wait", name, "--timeout", "10")
        hc(binary, "rm", name)
        shutil.rmtree(folder, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--model", default="haiku")
    ap.add_argument("--watch", type=float, default=15.0,
                    help="seconds the final state has to hold (default 15)")
    ap.add_argument("--only", choices=sorted([*CASES, "cs3"]),
                    help="run one criterion (its rounds)")
    ap.add_argument("--out", help="also write the raw output to this file")
    args = ap.parse_args()
    if args.only in (None, "cs3") and args.watch <= 5:
        ap.error("--watch must be longer than 5 s when cs3 runs: 5 s is the hook watcher's "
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
        say(f"ok  {key} hook round: blocked, app claude-code, msg is the expected question, held")
        say(f"ok  {key} control round: done, never blocked")
    if args.out:
        Path(args.out).write_text("\n".join(OUT) + "\n", encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main())
