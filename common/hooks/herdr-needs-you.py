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
that way held for as long as the shell lived (22 s measured). A turn with no question and
a shell alive stays `working`, untouched.

An unanswered question survives the turn Claude Code opens by itself (CS-10, measured
live 2026-12-13): when the shell ends Claude Code opens a turn with no prompt from the
owner and writes `done` when it ends, so a question that had been put under "Needs you"
vanished. When the current message has no question, `pending_question` walks the
transcript (`transcript_path`, JSONL) BACKWARDS from the end, in blocks of BLOCK bytes
and at most TRANSCRIPT_CAP (32 MB; past it, nothing is pending), stopping at the first
owner row. An automatic opening row (`origin.kind` `task-notification` or `peer`, or
`promptSource` "system" with a kind that is not `human`) is a boundary: the last
assistant text before it is how the previous turn ended, and a question in it is the
pending one; if it has none, the walk goes on to that turn's own opening. The owner
acting stops the walk with nothing pending: a human row (typed, queued, accepted
suggestion, a slash command that opens a turn), any user row of an unknown shape
(no `origin`: a `!` command or a local command such as /model, an interruption, an older version), a `queued_command` attachment
with a human or unknown origin, and the answer to the option box (a `tool_result` row
whose `toolUseResult` is a dict with `answers`). A row that does not
parse, or is malformed, stops it too: it may be the owner's answer. Skipped: sidechain
rows, blank lines, tool results, meta rows (Stop hook feedback, a skill body, a system-reminder),
compact summaries, automatic `queued_command` attachments. The text of the current turn
(before the first boundary) is never the pending question. So a chain of automatic turns
keeps the question, and when an automatic turn brings a question of its own that one
wins (it is the current message, the normal path); the old one is kept only when the turn
brings none. Then the normal path (watcher, token) runs with that question, so the
supersede token and the answer of the owner (CS-4) work as before. No file is kept: the
transcript is the state.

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


def _assistant_text(row):
    """The text of one non-sidechain assistant row (a string, possibly empty), or None
    when the row is not one or carries no text."""
    if row.get("type") != "assistant" or row.get("isSidechain"):
        return None
    content = (row.get("message") or {}).get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        text = "\n".join(b.get("text", "") for b in content
                         if isinstance(b, dict) and b.get("type") == "text")
        if text.strip():
            return text
    return None


def last_assistant_text(rows):
    """Same rule as safe-exit-gate.py: last non-sidechain assistant row with text."""
    for row in reversed(rows):
        text = _assistant_text(row)
        if text is not None:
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


BLOCK = 1 << 16
TRANSCRIPT_CAP = 32 * 1024 * 1024
# `origin.kind` of the rows Claude Code writes by itself: a finished background task and
# a hand-back from a subagent or another session.
AUTOMATIC_KINDS = ("task-notification", "peer")


def _lines_backwards(path):
    """The lines of the file at `path`, last first, as bytes, reading blocks of BLOCK
    bytes from the end and at most TRANSCRIPT_CAP bytes (a line that starts before the
    cap is dropped). Splitting on b"\\n" is safe for UTF-8: the byte never occurs inside
    a multi-byte character. The pieces of a line that crosses blocks are joined once,
    when its start is found, so the cost is linear."""
    with open(path, "rb") as fh:
        pos = fh.seek(0, os.SEEK_END)
        read, pieces = 0, []   # pieces: the right-hand parts of the unfinished line, rightmost first
        while pos > 0 and read < TRANSCRIPT_CAP:
            size = min(BLOCK, pos, TRANSCRIPT_CAP - read)
            pos -= size
            read += size
            fh.seek(pos)
            parts = fh.read(size).split(b"\n")
            if len(parts) == 1:
                pieces.append(parts[0])
                continue
            pieces.append(parts[-1])
            yield b"".join(reversed(pieces))
            for line in reversed(parts[1:-1]):
                yield line
            pieces = [parts[0]]
        if pos == 0 and pieces:
            yield b"".join(reversed(pieces))


def _opening(row):
    """What a non-assistant transcript row is for the walk of `pending_question`:
    "auto" (Claude Code opened a turn by itself), "owner" (the owner acted, or it cannot
    be told: unknown rows count as the owner), or None (not a prompt)."""
    kind_of = lambda o: o.get("kind") if isinstance(o, dict) else None
    if row.get("type") == "attachment":
        att = row.get("attachment")
        if not isinstance(att, dict) or att.get("type") != "queued_command":
            return None
        return None if kind_of(att.get("origin")) in AUTOMATIC_KINDS else "owner"
    if row.get("type") != "user" or row.get("isCompactSummary"):
        return None
    content = (row.get("message") or {}).get("content")
    if isinstance(content, list) and any(
            isinstance(b, dict) and b.get("type") == "tool_result" for b in content):
        # The answer to the option box (AskUserQuestion) is the owner acting; any other
        # tool result is the turn itself.
        result = row.get("toolUseResult")
        return "owner" if isinstance(result, dict) and "answers" in result else None
    kind = kind_of(row.get("origin"))
    if kind in AUTOMATIC_KINDS or (row.get("promptSource") == "system" and kind != "human"):
        return "auto"
    return None if row.get("isMeta") else "owner"


def pending_question(path):
    """CS-10: the question a turn that Claude Code opened by itself (the end of a
    background shell, a hand-back) must not make the owner lose. Walks the transcript
    backwards from the end: an automatic opening row is a boundary, and the last text
    before it is how the previous turn ended: a question there is the pending one,
    else the walk goes on to that turn's own opening. The owner acting (a human or
    unknown row, a queued human prompt, an option box answered) ends the walk with
    nothing pending. The text of the current turn, before the first boundary, is never
    looked at. None when there is nothing pending, or the file or a row met on the way
    cannot be read."""
    if not isinstance(path, str) or not path or not os.path.isfile(path):
        return None
    armed = False   # a boundary was met: the next text is how a previous turn ended
    try:
        for raw in _lines_backwards(path):
            if not raw.strip():
                continue
            # A row that cannot be read may be the owner's answer: it raises, and the
            # walk ends with nothing pending (a missed notice, never a false one).
            row = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(row, dict) or row.get("isSidechain"):
                continue
            if row.get("type") == "assistant":
                text = _assistant_text(row)
                if armed and text and text.strip():
                    question = first_question(text)
                    if question:
                        return question
                    armed = False
                continue
            opening = _opening(row)
            if opening == "owner":
                return None
            armed = armed or opening == "auto"
    except Exception:  # noqa: BLE001
        return None
    return None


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
    question = (first_question(read_message(payload))
                or pending_question(payload.get("transcript_path")))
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
