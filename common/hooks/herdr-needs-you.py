#!/usr/bin/env python3
"""Stop hook: a turn that ends with a pending question puts the session under
"Needs you" in the Herdr desktop app (docs/spec/pergunta-do-cepa-aparece-no-herdr.md, CS-1 and CS-2).

Reason (2026-12-11): an interactive session whose report ended with a
"Decisões e próximos passos" section full of numbered questions showed "Done" in the
Agents panel, like a session that simply finished, and the owner did not notice it
was waiting. herdr-core reads a terminal's status from an OSC 7501 escape sequence
(`ESC ] 7501 ; state=blocked:kind=question:app=claude-code:msg=<base64> ESC \\`).

Why the hook does not write it itself (R1, measured 2026-12-11): Claude Code writes
its own `done` AFTER the Stop hooks and would overwrite a `blocked` written here. So
the hook starts a DETACHED watcher (this same file with `--watch`) that polls
`herdr-core get <terminal> --json` every 0.2 s for at most 5 s and writes `blocked`
only after it reads `done` (or, CS-9, a background shell still running, below). If it
never reads `done` (the state stayed `working`: the owner already answered, or
something else is going on) it writes nothing.

The owner's answer (CS-4, spec docs/spec/pergunta-do-cepa-aparece-no-herdr.md): the
plain case needs no code, Claude Code writes `working` on the next prompt and
nothing here touches it. The case that needs code is a prompt sent while the Stop
hooks of the question's turn are still running (measured live 2026-12-12, claude
2.1.346): Claude Code goes straight into the next turn, writes NO `done` between the
two (`working` stays, herdr-core's `turn` does not move), and writes one `done` when
the second turn ends. A watcher still inside its 5 s reads that `done` and would
write `blocked` with a question that was already answered, over the second turn.
The second turn's Stop hook runs BEFORE that `done`, so every Stop hook that is a
real turn of the terminal leaves a token (a file per terminal under the temp dir)
and a watcher gives up as soon as the token is no longer its own, checked before
each poll and again after reading `done`. A turn with no question leaves the token
too; the file is not herdr-core and not an OSC byte. No token can be stored: the
watcher carries on as before (a missed supersede is a stale `blocked` that the
turn's own `done` replaces; a hook that stops working would be worse).
What remains: (1) the gap between the watcher reading `done` and its write, a
`herdr-core get` return plus one `write` (`get` measured at 5 to 13 ms on 2026-12-12); an
answer inside it is overwritten by `blocked` until that turn ends; (2) an answering
turn interrupted with Esc runs no Stop hook, so within 5 s of the question's turn
it can still let the older watcher write.

Pending question: (a) a heading "Decisions and next steps" (the plain-report format)
or "Decisões e próximos passos" (its older form) followed, before the next
heading, by at least one numbered item (`Nada pendente.` is not a question), or (b) a
last non-empty line that ends in "?" (CS-2). (a) wins when both exist. For (b)
only the last line counts, not a "?" in the middle of the text; trailing blanks and
closing Markdown emphasis after the "?" are ignored (`**Topo essa regra?**` counts);
a last line inside a code fence does not count. The `msg` is the first numbered item,
or the last line without its enclosing emphasis and leading list/quote/heading
marker; one line, 200 chars, base64 of UTF-8 (same rule as `_hc_flat`/`_hc_b64` in
`common/bin/cepa-run`).

A question wins over a background shell (CS-9, measured live 2026-12-13, claude 2.1.346):
a turn that starts a `run_in_background` shell and ends with the question never gets
a `done`. Its last status is `working` with `msg` "1 shell still running" (written at
the end of the turn; during a turn the status is plain `working`), so a watcher that
waits only for `done` writes nothing and the question stays under "Working". The
watcher therefore also writes `blocked` when it reads `working` with a `msg` that is a
string ending in "still running" (right-stripped); the supersede check after the read
applies to both reads. Plain `working`, `working` with any other msg (or one that is
not a string) and any other state with that msg keep it polling. The `blocked` written
that way held for as long as the shell lived (22 s measured). What remains: when the
shell ends Claude Code opens a turn on its own and writes `done` when that turn ends;
that turn's own end decides the status, so if its message carries no question the row
goes to `done` with the question unanswered (measured, not covered by CS-9). A turn
with no question and a shell alive stays `working`, untouched.

Silent (and exit 0, nothing on stdout, whatever happens) when: `HC_TERMINAL_ID` is
unset (not a Herdr desktop terminal), `CEPA_RUN` is set (a run reports its own
status; read through _cepaenv, which also honours the old name), the payload has `agent_id` (a subagent), no pending question, no
`herdr-core`, or no terminal device can be resolved. Also silent (CS-5) when the
stdin of the Claude Code process that owns the turn is known not to be a terminal: a
`claude -p` child of a run, or one started from the Bash tool of an interactive
session or by cepa-prove (it inherits `HC_TERMINAL_ID` and would retire the real
session's watcher and raise its own). It is NOT the hook's stdin (always the payload
pipe): Claude Code exports `CLAUDE_PID` (the pid of the process that runs the hook,
fresh even when nested) and `lsof -a -p <pid> -d 0 -Ftn` names fd 0; a name that starts
with `/dev/tty` or `/dev/pts/` is a terminal, any other name is not. FAIL OPEN: no
`CLAUDE_PID`, a pid that is not digits, no `lsof`, an error or timeout, or no name in
the output means "unknown" and the hook goes on as before (CS-1 must not stop working).
Not covered: a `claude -p` typed by hand in a terminal, whose stdin is that terminal.
The hook's own stdio are pipes
and the watcher has no controlling terminal, so the hook resolves the terminal
device by walking up the parent chain with `ps` and hands the path to the watcher.

Modes:
  (Stop payload on stdin)                       -- the hook.
  --watch <terminal-id> <tty-path> <b64-msg> [token]
                                                -- the detached watcher.
"""

import base64
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _cepaenv as E  # noqa: E402

HC_MSG_MAX = 200
WATCH_SECONDS = 5.0
POLL_SECONDS = 0.2

HEADING = re.compile(r"^\s{0,3}#{1,6}\s")
# Matched against the line with its right side stripped, and with ONE whitespace
# run before the optional colon: two (`\s*:?\s*$`) made the match quadratic, and a
# heading followed by 32 000 spaces and a letter held the end of the turn for 3.4 s
# (proof pass of 2026-12-12).
# Both headings the plain-report format has had: English since 2026-10-23, and the
# Portuguese one it still accepts.
DECISIONS = re.compile(r"^\s{0,3}#{1,6}\s*(?:decisões e próximos passos"
                       r"|decisions and next steps)[ \t]*:?$", re.I)
NUMBERED = re.compile(r"^\s*\d+[.)]\s+(\S.*)$")


def _hc_flat(text):
    """`text` on one line, capped (same rule as cepa-run)."""
    return " ".join(str(text).split())[:HC_MSG_MAX]


def _hc_b64(text):
    return base64.b64encode(_hc_flat(text).encode("utf-8")).decode("ascii")


def last_assistant_text(rows):
    """Same rule as safe-exit-gate.py: last non-sidechain assistant row with text."""
    for row in reversed(rows):
        if row.get("type") != "assistant" or row.get("isSidechain"):
            continue
        content = (row.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            text = "\n".join(b.get("text", "") for b in content
                             if isinstance(b, dict) and b.get("type") == "text")
            if text.strip():
                return text
    return ""


def read_message(payload):
    msg = payload.get("last_assistant_message")
    if isinstance(msg, str) and msg.strip():
        return msg
    path = payload.get("transcript_path")
    # A regular file only: opening a FIFO with no writer would hold the turn forever.
    if not isinstance(path, str) or not path or not os.path.isfile(path):
        return ""
    rows = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if line.strip():
                    try:
                        rows.append(json.loads(line))
                    except Exception:  # noqa: BLE001
                        pass
    except Exception:  # noqa: BLE001
        return ""
    return last_assistant_text(rows)


def _strip_marker(line):
    """`line` without a leading quote, heading, bullet or number marker. Three passes,
    each one linear: a loop until nothing changes would be quadratic on `>>>>>>`."""
    t = line.strip()
    for _ in range(3):
        if t.startswith(">"):
            t = t[1:].strip()
        elif t.startswith("#"):
            rest = t.lstrip("#")
            if len(t) - len(rest) <= 6 and rest[:1] in (" ", "\t"):
                t = rest.strip()
        elif t[:2] in ("- ", "* ", "+ "):
            t = t[2:].strip()
        else:
            m = NUMBERED.match(t)
            if m:
                t = m.group(1)
    return t


def last_line_question(text):
    """The last non-empty line of `text` when it ends in "?" as the reader sees it, or
    None. Trailing blanks and closing Markdown emphasis (`*`, `_`) after the "?" are
    ignored; the returned line has no enclosing emphasis and no leading quote, heading,
    bullet or number marker. A line inside a code fence (or the fence line itself) is
    not a question. Only str methods: linear in the length of the line."""
    last, in_fence = None, False
    for line in unicodedata.normalize("NFC", text).splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            last = None
        elif in_fence:
            last = None
        elif line.strip():
            last = line
    if last is None:
        return None
    body = _strip_marker(last)
    shown = body.rstrip("*_ \t")
    if not shown.endswith("?"):
        return None
    body = body.rstrip()
    closing = len(body) - len(body.rstrip("*_"))
    lead = len(body) - len(body.lstrip("*_"))
    body = body[min(closing, lead):len(body) - closing]
    return body.strip() or None


def first_question(text):
    """What the owner has to answer: the first numbered item under "Decisões e
    próximos passos", else the last line when it ends in "?", else None."""
    return _numbered_question(text) or last_line_question(text)


def _numbered_question(text):
    """Text of the first numbered item under a decisions heading (DECISIONS), or None.
    Lines that continue the item (no blank line, no new number, no heading) are kept."""
    lines = unicodedata.normalize("NFC", text).splitlines()
    in_section, in_fence, item = False, False, None
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        if item is not None:
            if (not line.strip() or HEADING.match(line) or NUMBERED.match(line)):
                break
            item.append(line.strip())
            continue
        if DECISIONS.match(line.rstrip()):
            in_section = True
            continue
        if HEADING.match(line):
            if in_section:
                return None
            continue
        if in_section:
            m = NUMBERED.match(line)
            if m:
                item = [m.group(1)]
    return " ".join(item) if item else None


def find_hc():
    return shutil.which("herdr-core") or next(
        (p for p in [os.path.expanduser("~/.local/bin/herdr-core")]
         if os.path.isfile(p) and os.access(p, os.X_OK)), None)


def find_tty():
    """First real tty up the parent chain from our parent, as a /dev path, or None."""
    pid = os.getppid()
    for _ in range(8):
        if pid <= 1:
            return None
        r = subprocess.run(["ps", "-o", "tty=,ppid=", "-p", str(pid)],
                           capture_output=True, text=True, timeout=3)
        parts = r.stdout.split()
        if len(parts) < 2:
            return None
        tty, ppid = parts[0], parts[1]
        if tty not in ("??", "-", "?"):
            return tty if tty.startswith("/dev/") else "/dev/" + tty
        pid = int(ppid)
    return None


def session_stdin_is_terminal():
    """False when the stdin of the Claude Code process that owns this turn is known
    not to be a terminal (a headless `claude -p`), True when it is one, None when
    unknown (no CLAUDE_PID, no lsof, an error): unknown makes the hook go on."""
    pid = os.environ.get("CLAUDE_PID", "")
    if not (pid.isascii() and pid.isdigit()):
        return None
    lsof = shutil.which("lsof") or next(
        (p for p in ["/usr/sbin/lsof", "/usr/bin/lsof"] if os.access(p, os.X_OK)), None)
    if not lsof:
        return None
    try:
        r = subprocess.run([lsof, "-a", "-p", pid, "-d", "0", "-Ftn"],
                           capture_output=True, text=True, timeout=3)
    except Exception:  # noqa: BLE001
        return None
    for line in r.stdout.splitlines():
        if line.startswith("n"):
            name = line[1:]
            return name.startswith("/dev/tty") or name.startswith("/dev/pts/")
    return None


def hook():
    if not os.environ.get("HC_TERMINAL_ID") or E.is_set("CEPA_RUN"):
        return
    payload = json.load(sys.stdin)
    if not isinstance(payload, dict) or payload.get("agent_id"):
        return
    if session_stdin_is_terminal() is False:
        return
    token = leave_token(os.environ["HC_TERMINAL_ID"])
    question = first_question(read_message(payload))
    if not question:
        return
    if not find_hc():
        return
    tty = find_tty()
    if not tty:
        return
    subprocess.Popen(
        [sys.executable, os.path.abspath(__file__), "--watch",
         os.environ["HC_TERMINAL_ID"], tty, _hc_b64(question), token],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True, close_fds=True)


def token_path(terminal):
    """The file that names the newest Stop hook of this terminal."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", terminal)[:80]
    return os.path.join(tempfile.gettempdir(), f"herdr-needs-you-{os.getuid()}", safe)


def leave_token(terminal):
    """Makes this Stop hook the newest of the terminal; returns its token ("" when
    the token cannot be stored, which makes nothing supersede nothing)."""
    token = f"{os.getpid()}-{time.time_ns()}"
    path = token_path(terminal)
    tmp = f"{path}.{os.getpid()}"
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(tmp, "w", encoding="ascii") as fh:
            fh.write(token)
        os.replace(tmp, path)
    except Exception:  # noqa: BLE001
        try:
            os.unlink(tmp)
        except OSError:
            pass
        return ""
    return token


def superseded(terminal, token):
    """True when a later Stop hook of the terminal has left its own token."""
    if not token:
        return False
    try:
        with open(token_path(terminal), encoding="ascii") as fh:
            return fh.read(200) != token
    except Exception:  # noqa: BLE001
        return False


SHELL_RUNNING = "working-shell-still-running"


def state_of(hc, terminal):
    """The terminal's state; SHELL_RUNNING for `working` whose `msg` is a string
    ending in "still running" (a background shell outlives the turn, CS-9)."""
    r = subprocess.run([hc, "get", terminal, "--json"], capture_output=True,
                       text=True, timeout=3)
    status = json.loads(r.stdout).get("status") or {}
    msg = status.get("msg")
    if (status.get("state") == "working" and isinstance(msg, str)
            and msg.rstrip().endswith("still running")):
        return SHELL_RUNNING
    return status.get("state")


def watch(terminal, tty, b64msg, token=""):
    hc = find_hc()
    if not hc:
        return
    end = time.time() + WATCH_SECONDS
    while time.time() < end:
        if superseded(terminal, token):
            return
        try:
            state = state_of(hc, terminal)
        except Exception:  # noqa: BLE001
            state = None
        if state in ("done", SHELL_RUNNING):
            # A later turn's Stop ran before this `done` (it is that turn's), so the
            # question was answered: check after the read, never before it.
            if superseded(terminal, token):
                return
            fd = os.open(tty, os.O_WRONLY | os.O_NOCTTY)
            try:
                os.write(fd, (f"\033]7501;state=blocked:kind=question:app=claude-code"
                              f":msg={b64msg}\033\\").encode("ascii"))
            finally:
                os.close(fd)
            return
        time.sleep(POLL_SECONDS)


def main():
    try:
        if len(sys.argv) in (5, 6) and sys.argv[1] == "--watch":
            watch(*sys.argv[2:])
        else:
            hook()
    except BaseException:  # noqa: BLE001  a hook never breaks the turn
        pass
    sys.exit(0)


if __name__ == "__main__":
    main()
