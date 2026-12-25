#!/usr/bin/env python3
"""The `herdr-needs-you.py` Stop hook puts a session that ends its turn with a
pending question under "Needs you" in the Herdr desktop app
(docs/spec/pergunta-do-cepa-aparece-no-herdr.md, CS-1 and CS-2).

No third-party dependency; run with `python3 tests/test_herdr_needs_you.py`.
Exits non-zero when any check fails.

Why it is shaped this way: Claude Code writes its own `done` (OSC 7501) AFTER the
Stop hooks, so the hook cannot write `blocked` itself. It starts a detached
watcher that polls `herdr-core get <terminal> --json` and writes `blocked` only
after it reads `done`. The hook and the watcher find the terminal by walking up
the parent chain (`ps`), so each case runs the hook under a shell whose
controlling terminal is a pseudo-terminal this test reads.

The environment of every child is built here: this suite may itself run inside a
`cepa run` (`CEPA_RUN`) and a Herdr terminal (`HC_TERMINAL_ID`), and the hook
must never touch that terminal or call the real `herdr-core`.
"""

import base64
import fcntl
import importlib.util
import json
import os
import pty
import re
import select
import shutil
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "herdr-needs-you.py"
PLUGIN = REPO / "common" / ".claude-plugin" / "plugin.json"
FAILURES = []

OSC = re.compile(rb"\x1b\]7501;([^\x1b]*)\x1b\\")
QUESTION = "Mato o hook antigo? Recomendo sim: ninguém mais o chama."

FAKE_HC = r'''#!/usr/bin/env python3
import os, sys, time
d = os.environ["FAKE_DIR"]
open(d + "/calls.log", "a").write(" ".join(sys.argv[1:]) + "\n")
# The parent of this fake is the watcher: log its pid and its session id.
open(d + "/sid.log", "a").write("%d %d\n" % (os.getppid(), os.getsid(os.getppid())))
n = len(open(d + "/calls.log").read().splitlines())
mode = os.environ.get("FAKE_MODE", "working")
state = "working"
msg = None

def msg_of(text):
    # `@null` is JSON null, `@int` a number, anything else the text itself
    return {"@null": None, "@int": 5}.get(text, text)

def reported():
    open(d + "/seen_at", "a").write(repr(time.time()) + "\n")
if mode == "fail":
    sys.stderr.write("boom\n")
    print("not json")
    sys.exit(1)
elif mode.startswith("done_after:"):
    if n > int(mode.split(":")[1]):
        state = "done"
elif mode.startswith("fail_then_done:"):
    if n <= int(mode.split(":")[1]):
        print("not json")
        sys.exit(1)
    state = "done"
elif mode.startswith("then:"):
    # then:<polls>:<state>:<msg>: plain working for <polls> polls, then that state and msg
    _, k, st, m = mode.split(":", 3)
    if n > int(k):
        state, msg = st, msg_of(m)
        reported()
elif mode.startswith("msg_then_done:"):
    # msg_then_done:<polls>:<msg>: working with that msg for <polls> polls, then done
    _, k, m = mode.split(":", 2)
    if n <= int(k):
        msg = msg_of(m)
    else:
        state = "done"
elif mode.startswith("done_after_s:"):
    if not os.path.exists(d + "/t0"):
        open(d + "/t0", "w").write(repr(time.time()))
    if time.time() - float(open(d + "/t0").read()) >= float(mode.split(":")[1]):
        state = "done"
if state == "done" and not os.path.exists(d + "/done_at"):
    open(d + "/done_at", "w").write(repr(time.time()))
import json
status = {"state": state, "app": "claude-code"}
if msg is not None or mode.startswith(("then:", "msg_then_done:")):
    status["msg"] = msg
print(json.dumps({"id": "t99", "status": status}))
'''

# Starts the hook from a child that has dropped its controlling terminal (setsid),
# while the wrapper itself (the grandparent of the hook) keeps the pty.
WRAPPER = r'''import os, subprocess, sys
pid = os.fork()
if pid == 0:
    os.setsid()
    os._exit(subprocess.run([sys.executable, sys.argv[1]]).returncode)
_, status = os.waitpid(pid, 0)
sys.exit(os.waitstatus_to_exitcode(status))
'''


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def message(tail):
    return ("Feito.\n\n### Detalhe técnico\n\n1. isto não é pergunta\n\n"
            "### Decisões e próximos passos\n\n" + tail)


def read_until(fd, seconds, stop_after_osc=False):
    """(bytes, time of the first 7501 sequence or None); every read has a deadline."""
    end = time.time() + seconds
    data, first = b"", None
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if not r:
            continue
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        data += chunk
        if first is None and OSC.search(data):
            first = time.time()
            if stop_after_osc:
                end = min(end, time.time() + 0.6)
    return data, first


def watcher_pids(tty_name):
    """Pids of the hook's detached watchers (`herdr-needs-you.py --watch`) aimed at
    `tty_name`."""
    # errors="replace": the list has the arguments of every process of the machine,
    # and one of them may carry a byte that is not UTF-8.
    out = subprocess.run(["ps", "-axo", "pid=,command="], capture_output=True,
                         encoding="utf-8", errors="replace").stdout
    return [int(ln.split(None, 1)[0]) for ln in out.splitlines()
            if HOOK.name in ln and " --watch " in ln and f" {tty_name} " in ln]


def reap_watchers(tty_name):
    """Kill the watchers a case left behind, and wait until they are gone.

    A watcher polls for up to WATCH_SECONDS (5 s) and is detached, so it outlives a
    case that reads for less than that (`mode="working"`, `wait=1.5`). Left alive it
    keeps calling the fake `herdr-core` of the SAME folder, whose `calls.log` the next
    case has just emptied: that case then sees calls it never made, and a counting
    mode (`fail_then_done:3`) reaches `done` early. A full build, with many files at
    once, makes the overlap wider (item herdr-needs-you-instavel, 2026-12-19)."""
    for pid in watcher_pids(tty_name):
        try:
            os.kill(pid, 9)
        except ProcessLookupError:
            pass
    end = time.time() + 5
    while watcher_pids(tty_name) and time.time() < end:
        time.sleep(0.05)


def run_case(tmp, payload, *, mode="working", wait=1.5, env_extra=None,
             drop=(), stop_after_osc=False, raw_stdin=None, wrap=False, second=None):
    """Run the hook under a shell with a pty as controlling terminal.

    `second=(delay, payload, env)` runs the hook a second time from the same shell
    `delay` seconds after the first one returned (the next turn's Stop), with `env`
    (a dict of `NAME=value` overrides) on top; its exit code goes to `rc2`."""
    tmp = Path(tmp)
    fake = tmp / "bin"
    fake.mkdir(exist_ok=True)
    hc = fake / "herdr-core"
    hc.write_text(FAKE_HC)
    hc.chmod(0o755)
    for f in ("calls.log", "done_at", "stdout", "rc", "rc2", "sid.log", "t0", "seen_at", "stdin2", "stdout2"):
        (tmp / f).unlink(missing_ok=True)
    (tmp / "calls.log").write_text("")
    stdin = tmp / "stdin"
    stdin.write_text(raw_stdin if raw_stdin is not None else json.dumps(payload))
    env = {"PATH": f"{fake}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
           "HOME": str(tmp), "HC_TERMINAL_ID": "t99", "FAKE_DIR": str(tmp),
           "FAKE_MODE": mode, "LANG": "en_US.UTF-8",
           # The supersede token lives under TMPDIR: keep it inside this case's folder,
           # never in the real /tmp (a real terminal could be called t99 too).
           "TMPDIR": str(tmp / "tmpdir")}
    (tmp / "tmpdir").mkdir(exist_ok=True)
    env.update(env_extra or {})
    for k in drop:
        env.pop(k, None)
    wrapper = tmp / "wrapper.py"
    wrapper.write_text(WRAPPER)
    start = f'python3 "{wrapper}" "{HOOK}"' if wrap else f'python3 "{HOOK}"'
    script = (f'{start} < "{stdin}" > "{tmp}/stdout"; '
              f'echo $? > "{tmp}/rc"; ')
    if second:
        delay, payload2, overrides = second
        (tmp / "stdin2").write_text(json.dumps(payload2))
        assigns = " ".join(f"{k}={v}" for k, v in overrides.items())
        script += (f'sleep {delay}; env {assigns} python3 "{HOOK}" < "{tmp}/stdin2" '
                   f'> "{tmp}/stdout2"; echo $? > "{tmp}/rc2"; ')
    script += "exec sleep 60"
    # The shell stays alive (`sleep`) until the case is over, like the Claude Code
    # process that owns the terminal: macOS hangs the terminal up when its session
    # leader exits, and the detached watcher still has to write to it.
    master, slave = pty.openpty()
    tty_name = os.ttyname(slave)
    proc = subprocess.Popen(
        ["/bin/sh", "-c", script], env=env, stdin=slave, stdout=slave, stderr=slave,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    try:
        data, first = read_until(master, wait, stop_after_osc)
    finally:
        proc.kill()
        proc.wait(timeout=10)
        reap_watchers(tty_name)
        os.close(master)
        os.close(slave)
    rc = (tmp / "rc").read_text().strip() if (tmp / "rc").exists() else None
    out = (tmp / "stdout").read_text() if (tmp / "stdout").exists() else None
    done_at = (float((tmp / "done_at").read_text())
               if (tmp / "done_at").exists() else None)
    rc2 = (tmp / "rc2").read_text().strip() if (tmp / "rc2").exists() else None
    seen = ((tmp / "seen_at").read_text().split() if (tmp / "seen_at").exists() else [])
    return {"seen_at": float(seen[0]) if seen else None, "data": data, "first": first, "rc": rc, "rc2": rc2, "stdout": out,
            "calls": (tmp / "calls.log").read_text(), "done_at": done_at,
            "shell_pid": proc.pid,
            "sids": [tuple(map(int, ln.split())) for ln in
                     (tmp / "sid.log").read_text().splitlines()]
                    if (tmp / "sid.log").exists() else []}


def b64(text):
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def silent(label, r, hc_untouched=True):
    check(f"{label}: no 7501 byte", not OSC.search(r["data"]), repr(r["data"][-120:]))
    if hc_untouched:
        check(f"{label}: herdr-core never called", r["calls"] == "", r["calls"])
    check(f"{label}: exit 0, empty stdout", r["rc"] == "0" and r["stdout"] == "",
          f"rc={r['rc']} stdout={r['stdout']!r}")


def test_core(tmp):
    print("core: blocked is written only after herdr-core reports done")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n2. outra coisa?\n")}
    r = run_case(tmp, payload, mode="done_after:4", wait=12, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    want = f"state=blocked:kind=question:app=claude-code:msg={b64(QUESTION)}"
    check("core: the last 7501 is blocked/question/claude-code with the first item",
          bool(seqs) and seqs[-1].decode() == want, f"{seqs!r} want {want}")
    if seqs:
        msg = seqs[-1].decode().split("msg=", 1)[1]
        check("core: msg decodes to the first question",
              base64.b64decode(msg).decode("utf-8") == QUESTION)
    check("core: the fake reported done", r["done_at"] is not None)
    check("core: nothing written before done was read",
          r["first"] is not None and r["done_at"] is not None
          and r["first"] >= r["done_at"] - 0.05,
          f"first={r['first']} done_at={r['done_at']}")
    check("core: polled working at least 4 times first",
          len(r["calls"].splitlines()) >= 5, r["calls"])
    check("core: asked about the terminal t99",
          r["calls"].startswith("get t99 --json"), r["calls"])
    check("core: hook exit 0, empty stdout", r["rc"] == "0" and r["stdout"] == "",
          f"rc={r['rc']} stdout={r['stdout']!r}")


def test_long_item(tmp):
    print("msg: wrapped item is flattened and capped at 200 chars")
    q = "Mato " + "x" * 300 + "?"
    payload = {"last_assistant_message": message(f"1. {q}\n   segunda linha\n")}
    r = run_case(tmp, payload, mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    msg = base64.b64decode(seqs[-1].decode().split("msg=", 1)[1]).decode() if seqs else None
    check("msg: one line, 200 chars", msg == q[:200], repr(msg))


def test_transcript(tmp):
    print("transcript: message read from transcript_path")
    tp = Path(tmp) / "t.jsonl"
    rows = [{"type": "assistant", "message": {"content": [
                {"type": "text", "text": message("1. sidechain?\n")}]},
             "isSidechain": True},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": message(f"1. {QUESTION}\n")}]}},
            {"type": "user", "message": {"content": "x"}}]
    tp.write_text("\n".join(json.dumps(x) for x in rows) + "\n")
    r = run_case(tmp, {"transcript_path": str(tp)}, mode="done_after:0", wait=8,
                 stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("transcript: blocked with the first question",
          bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(QUESTION)}"), repr(seqs))


def test_never_done(tmp):
    print("never done: nothing is written")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    r = run_case(tmp, payload, mode="working", wait=6.5)
    silent("never done", r, hc_untouched=False)
    check("never done: the watcher did poll", len(r["calls"].splitlines()) >= 5, r["calls"])
    check("never done: it stopped polling within ~5 s", len(r["calls"].splitlines()) <= 30,
          str(len(r["calls"].splitlines())))


def test_no_question(tmp):
    print("no pending question: nothing runs")
    for label, text in [
        ("Nada pendente", message("Nada pendente.\n")),
        ("no heading", "Feito.\n\n1. um item\n2. outro\n"),
        ("numbered item after the next heading",
         "### Decisões e próximos passos\n\nNada pendente.\n\n### Outro\n\n1. item\n"),
    ]:
        silent(label, run_case(tmp, {"last_assistant_message": text}, mode="done_after:0"))
    for label, text in [("heading in other case, no colon issue",
                         "## decisões e próximos passos:  \n\n1. Topo?\n")]:
        r = run_case(tmp, {"last_assistant_message": text}, mode="done_after:0",
                     wait=8, stop_after_osc=True)
        check(f"{label}: detected", bool(OSC.search(r["data"])), repr(r["data"]))


def test_report_heading(tmp):
    """The heading the reports really use. Until 2026-12-13 the hook knew only the
    Portuguese one while plain-report had asked for the English one since 2026-10-23,
    so no real report raised the notice and every test was green."""
    print("CS-1: the decisions heading of the plain-report format")
    h = load_hook()
    item = "1. **Topo essa regra?** I recommend yes: e simples.\n"
    want = "**Topo essa regra?** I recommend yes: e simples."
    skill = (REPO / "common/skills/plain-report/SKILL.md").read_text(encoding="utf-8")
    named = re.findall(r"^### Dec.*$", skill, re.M)
    check("plain-report: its template has a decisions heading", bool(named), repr(named))
    for head in dict.fromkeys([*named, "### Decisions and next steps",
                               "### Decisões e próximos passos", "## decisions AND next steps:",
                               "### Decisions and next steps \t:",
                               "###Decisions and next steps"]):
        text = f"Feito.\n\n{head}\n\n{item}"
        check(f"heading {head!r}: the first item is the question",
              h.first_question(text) == want, repr(h.first_question(text)))
    r = run_case(tmp, {"last_assistant_message":
                       f"Feito.\n\n### Decisions and next steps\n\n{item}"},
                 mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("English heading through the hook: blocked with the item as msg",
          bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(want)}"), repr(seqs))
    for label, text in [
        ("Nothing pending", "Feito.\n\n### Decisions and next steps\n\nNothing pending.\n"),
        ("the words without a heading", f"Feito.\n\nDecisions and next steps\n\n{item}"),
        ("a longer heading", f"Feito.\n\n### Decisions and next steps taken\n\n{item}"),
    ]:
        check(f"English, {label}: no question", h.first_question(text) is None,
              repr(h.first_question(text)))
        silent(f"English, {label}", run_case(tmp, {"last_assistant_message": text},
                                             mode="done_after:0"))


def test_cs3(tmp):
    """CS-3: a turn without a pending question keeps Claude Code's own `done`.
    Each silent case is paired with a control that has the same shape, mode and wait
    but a numbered item, which must write the sequence: a harness that never runs
    the hook could not pass both."""
    print("CS-3: a turn without a pending question writes nothing (each with a control)")
    prose = "Feito. Atualizei a regra e os testes passam. Nada mais a dizer."
    nothing = message("Nada pendente.\n")
    asked = message(f"1. {QUESTION}\n")

    def text_row(text):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}

    user = {"type": "user", "message": {"content": "segue"}}

    def transcript(name, rows):
        path = Path(tmp) / name
        path.write_text("\n".join(json.dumps(x) for x in rows) + "\n")
        return {"transcript_path": str(path)}

    cases = [
        ("message, full report with Nada pendente",
         {"last_assistant_message": nothing}, {"last_assistant_message": asked}),
        ("message, plain prose with no question",
         {"last_assistant_message": prose}, {"last_assistant_message": asked}),
        ("transcript, full report with Nada pendente",
         transcript("a.jsonl", [user, text_row(nothing)]),
         transcript("a2.jsonl", [user, text_row(asked)])),
        ("transcript, plain prose with no question",
         transcript("b.jsonl", [user, text_row(prose)]),
         transcript("b2.jsonl", [user, text_row(asked)])),
        ("transcript, an OLDER turn had a numbered decision, the last has none",
         transcript("c.jsonl", [text_row(asked), user, text_row(nothing)]),
         transcript("c2.jsonl", [text_row(nothing), user, text_row(asked)])),
        ("transcript, older numbered decision, last turn is plain prose",
         transcript("d.jsonl", [text_row(asked), user, text_row(prose)]),
         transcript("d2.jsonl", [text_row(prose), user, text_row(asked)])),
    ]
    for label, quiet, loud in cases:
        silent(f"CS-3 {label}",
               run_case(tmp, quiet, mode="done_after:0", wait=3))
        r = run_case(tmp, loud, mode="done_after:0", wait=3, stop_after_osc=True)
        seqs = OSC.findall(r["data"])
        check(f"CS-3 control for {label}: the numbered item writes blocked",
              bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(QUESTION)}"), repr(seqs))
        check(f"CS-3 control for {label}: herdr-core did report done",
              r["done_at"] is not None, r["calls"])


def test_guards(tmp):
    print("guards: the hook stays out")
    ok = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    silent("CEPA_RUN set", run_case(tmp, ok, mode="done_after:0",
                                    env_extra={"CEPA_RUN": "1"}))
    silent("CEPA_UNTIL_RUN set (old name)", run_case(tmp, ok, mode="done_after:0",
                                                    env_extra={"CEPA_UNTIL_RUN": "1"}))
    silent("no HC_TERMINAL_ID", run_case(tmp, ok, mode="done_after:0",
                                         drop=("HC_TERMINAL_ID",)))
    silent("agent_id (subagent)", run_case(tmp, dict(ok, agent_id="a1"),
                                           mode="done_after:0"))


def test_garbage(tmp):
    print("garbage on stdin")
    for raw in ["", "not json", "[1,2]", '{"last_assistant_message": 5}']:
        silent(f"garbage {raw!r}", run_case(tmp, None, raw_stdin=raw))


def load_hook():
    spec = importlib.util.spec_from_file_location("herdr_needs_you_under_test", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_parsing(tmp):
    print("parsing: first_question and read_message called directly")
    h = load_hook()
    head = "### Decisões e próximos passos\n\n"
    fq = h.first_question
    check("fence: a numbered item only inside a code fence is no question",
          fq(head + "```\n1. dentro do bloco?\n```\n") is None)
    check("fence: a fence before the real item is skipped",
          fq(head + "```\n1. dentro do bloco?\n```\n1. Item real?\n") == "Item real?",
          repr(fq(head + "```\n1. dentro do bloco?\n```\n1. Item real?\n")))
    check("numbering 1) is accepted", fq(head + "1) Mato X?\n") == "Mato X?")
    check("continuation line is joined by one space",
          fq(head + "1. Mato X?\n   segunda linha\n") == "Mato X? segunda linha",
          repr(fq(head + "1. Mato X?\n   segunda linha\n")))
    check("a blank line ends the item",
          fq(head + "1. Mato X?\n\nParágrafo solto.\n") == "Mato X?",
          repr(fq(head + "1. Mato X?\n\nParágrafo solto.\n")))
    check("a heading right after the item ends it",
          fq(head + "1. Mato X?\n### Outro\n") == "Mato X?",
          repr(fq(head + "1. Mato X?\n### Outro\n")))
    check("a new number ends the item",
          fq(head + "1. Mato X?\n2. Mato Y?\n") == "Mato X?")

    def rows_file(name, rows):
        p = Path(tmp) / name
        p.write_text("\n".join(json.dumps(x) for x in rows) + "\n")
        return {"transcript_path": str(p)}

    def arow(q, side=False):
        row = {"type": "assistant", "message": {"content": [
            {"type": "text", "text": message(f"1. {q}\n")}]}}
        if side:
            row["isSidechain"] = True
        return row

    got = fq(h.read_message(rows_file("a.jsonl", [arow("Principal?"), arow("Lateral?", True)])))
    check("transcript: a sidechain row AFTER the main row is skipped", got == "Principal?",
          repr(got))
    got = fq(h.read_message(rows_file("b.jsonl", [arow("Antiga?"), arow("Nova?"),
                                                  {"type": "user", "message": {"content": "x"}}])))
    check("transcript: the last main assistant row wins over an older one", got == "Nova?",
          repr(got))


def test_tty_walk(tmp):
    print("tty walk: parent without a controlling terminal")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    r = run_case(tmp, payload, mode="done_after:0", wait=8, stop_after_osc=True, wrap=True)
    seqs = OSC.findall(r["data"])
    check("tty walk: the hook's parent has no tty, the grandparent has: written to the pty",
          bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(QUESTION)}"),
          f"{seqs!r} rc={r['rc']}")
    check("tty walk: hook exit 0, empty stdout", r["rc"] == "0" and r["stdout"] == "",
          f"rc={r['rc']} stdout={r['stdout']!r}")


def test_hc_failures(tmp):
    print("herdr-core failing: a failed read is not `done`")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    r = run_case(tmp, payload, mode="fail", wait=2.5)
    check("failing herdr-core: no 7501 byte", not OSC.search(r["data"]), repr(r["data"][-120:]))
    check("failing herdr-core: the watcher did poll", len(r["calls"].splitlines()) >= 3,
          r["calls"])
    r = run_case(tmp, payload, mode="fail_then_done:3", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("fail then done: blocked is written", bool(seqs), repr(r["data"]))
    check("fail then done: written only after done was read",
          r["first"] is not None and r["done_at"] is not None
          and r["first"] >= r["done_at"] - 0.05,
          f"first={r['first']} done_at={r['done_at']}")
    check("fail then done: the failed calls were retried",
          len(r["calls"].splitlines()) >= 4, r["calls"])


def test_window(tmp):
    print("window: the watcher gives up after ~5 s")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    r = run_case(tmp, payload, mode="done_after_s:7", wait=9)
    check("window: done at ~7 s is too late, nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))
    check("window: it stopped polling", len(r["calls"].splitlines()) <= 30,
          str(len(r["calls"].splitlines())))


def test_detached(tmp):
    print("detached: the watcher runs in its own session")
    payload = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    r = run_case(tmp, payload, mode="working", wait=1.5)
    check("detached: the fake was called by the watcher", bool(r["sids"]), r["calls"])
    if r["sids"]:
        wpid, wsid = r["sids"][0]
        check("detached: the watcher is its own session leader", wsid == wpid, str(r["sids"][0]))
        check("detached: not in the session of the shell that owns the pty",
              wsid != r["shell_pid"], f"sid={wsid} shell={r['shell_pid']}")
    # The watcher of a `working` case is still inside its 5 s window when the case ends
    # at 1.5 s: run_case reaps it, so it writes nothing into the next case's calls.log.
    calls_log = Path(tmp) / "calls.log"
    calls_log.write_text("")
    time.sleep(0.6)   # three polls of a watcher that survived (POLL_SECONDS = 0.2)
    alive = [p for p, _ in r["sids"] if subprocess.run(["kill", "-0", str(p)],
                                                        capture_output=True).returncode == 0]
    check("detached: no watcher of the case is alive after run_case returns", not alive, str(alive))
    check("detached: ...and none calls herdr-core after the case", calls_log.read_text() == "",
          calls_log.read_text())


def test_hostile(tmp):
    """Input the hook does not control: the model's text and the transcript file."""
    print("hostile input: nothing in the message can end or forge the sequence")
    h = load_hook()
    check("flat: runs of spaces, tabs and newlines become one space",
          h._hc_flat("Mato   X?\tRecomendo\n\n sim") == "Mato X? Recomendo sim",
          repr(h._hc_flat("Mato   X?\tRecomendo\n\n sim")))
    # An item that carries the sequence terminator, a forged status and a BEL: the
    # terminal must receive ONE 7501, whose only free field is base64.
    evil = "Mato X?\x1b\\\x1b]7501;state=done:app=evil\x1b\\ fim\x07: msg=AAAA"
    r = run_case(tmp, {"last_assistant_message": message(f"1. {evil}\n")},
                 mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("hostile: exactly one 7501 reaches the terminal", len(seqs) == 1, repr(seqs))
    if seqs:
        body = seqs[0].decode()
        head, _, msg = body.partition(":msg=")
        check("hostile: the fixed fields are untouched",
              head == "state=blocked:kind=question:app=claude-code", head)
        check("hostile: msg is plain base64", re.fullmatch(r"[A-Za-z0-9+/=]+", msg) is not None,
              msg)
        check("hostile: msg decodes to the item, flattened",
              base64.b64decode(msg).decode("utf-8") == " ".join(evil.split()),
              repr(base64.b64decode(msg)))
    check("hostile: no raw ESC ] 7501 with state=done", b"state=done" not in r["data"],
          repr(r["data"][-200:]))
    # A heading followed by a long run of blanks and one letter: the match was
    # quadratic (3.4 s at 32 000 blanks, about 12 s at 60 000).
    for blank, name in ((" ", "spaces"), ("\t", "tabs")):
        # (the item has no "?": a last line ending in one is a question since CS-2)
        text = "### Decisões e próximos passos" + blank * 60000 + "x\n\n1. Mato X\n"
        t0 = time.time()
        got = h.first_question(text)
        took = time.time() - t0
        check(f"hostile: heading plus 60 000 {name} and a letter is not the heading, "
              "and costs under 1 s", got is None and took < 1.0, f"{got!r} in {took:.2f}s")
    check("heading with blanks before and after the colon still opens the section",
          h.first_question("### Decisões e próximos passos  :  \n\n1. Mato X?\n") == "Mato X?")
    # A FIFO with no writer as transcript: open() would never return.
    fifo = Path(tmp) / "fifo.jsonl"
    os.mkfifo(fifo)
    box = []
    th = threading.Thread(target=lambda: box.append(h.read_message(
        {"transcript_path": str(fifo)})), daemon=True)
    th.start()
    th.join(3)
    if th.is_alive():  # let the stuck open() go, so the file can end
        try:
            os.close(os.open(fifo, os.O_WRONLY | os.O_NONBLOCK))
        except OSError:
            pass
    check("hostile: a FIFO as transcript is not opened", box == [""], repr(box))
    # An empty terminal id is no terminal: nothing written, herdr-core not called.
    silent("hostile empty HC_TERMINAL_ID",
           run_case(tmp, {"last_assistant_message": message("1. Mato X?\n")},
                    mode="done_after:0", wait=3, env_extra={"HC_TERMINAL_ID": ""}))
    # A transcript that is not what it should be.
    t = Path(tmp)
    (t / "bin.jsonl").write_bytes(b"\xff\xfe\x00garbage\n{\"type\": \"assistant\"}\n[1]\n")
    (t / "dir.jsonl").mkdir()
    for label, payload in [
            ("binary transcript", {"transcript_path": str(t / "bin.jsonl")}),
            ("transcript is a directory", {"transcript_path": str(t / "dir.jsonl")}),
            ("transcript missing", {"transcript_path": str(t / "nope.jsonl")}),
            ("message is a list", {"last_assistant_message": ["### Decisões e próximos passos", "1. x?"]}),
            ("agent_id with a question", {"agent_id": "a1",
                                          "last_assistant_message": message("1. Mato X?\n")})]:
        silent(f"hostile {label}", run_case(tmp, payload))
    huge = message("1. " + "Mato X? " * 200000 + "\n")
    r = run_case(tmp, {"last_assistant_message": huge}, mode="done_after:0", wait=10,
                 stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("hostile: a 1.6 MB item still yields one capped msg",
          len(seqs) == 1 and len(base64.b64decode(seqs[0].decode().split("msg=", 1)[1])) <= 200,
          repr(seqs)[:200])


def test_cs4(tmp):
    """CS-4: the owner's answer takes the session out of "Needs you".

    Measured live 2026-12-12 (claude 2.1.346): a prompt sent while the Stop hooks of
    the previous turn are still running makes Claude Code go straight into the next
    turn: no `done` is written between the two, `working` stays and `turn` does not
    move; one `done` comes when the SECOND turn ends. The watcher of the first turn,
    still inside its 5 s, reads that `done` and used to write `blocked` with a
    question the owner had already answered. The next turn's Stop hook always runs
    before that `done`, so every Stop hook that is a real session turn of the terminal
    leaves a token and the older watcher gives up when the token changed.

    The fake reports `working` until 2.5 s after the first poll, then `done`; the
    second Stop runs 0.8 s after the first. Every case that writes nothing has a
    control that differs only in the thing under test and writes."""
    print("CS-4: a later Stop of the same terminal supersedes the older watcher")
    q1 = message(f"1. {QUESTION}\n")
    other = "Troco a flag? Recomendo sim: é a segunda pergunta."
    q2 = message(f"1. {other}\n")
    nada = message("Nada pendente.\n")
    mode = "done_after_s:2.5"
    want1 = f"state=blocked:kind=question:app=claude-code:msg={b64(QUESTION)}"
    want2 = f"state=blocked:kind=question:app=claude-code:msg={b64(other)}"

    def go(second, wait=4.2, stop=False):
        return run_case(tmp, {"last_assistant_message": q1}, mode=mode, wait=wait,
                        stop_after_osc=stop, second=second)

    r = go(None, wait=6, stop=True)
    seqs = [x.decode() for x in OSC.findall(r["data"])]
    check("CS-4 control: no later Stop, the done is read and blocked is written",
          seqs == [want1], repr(seqs))

    r = go((0.8, {"last_assistant_message": nada}, {}))
    check("CS-4 queued answer, next turn without a question: nothing written",
          not OSC.search(r["data"]), repr(r["data"][-160:]))
    check("CS-4 queued answer: the older watcher stopped polling before the fake's done",
          r["done_at"] is None and len(r["calls"].splitlines()) <= 8, r["calls"])
    check("CS-4 queued answer: both hooks exit 0 with empty stdout",
          r["rc"] == "0" and r["rc2"] == "0" and r["stdout"] == "", f"{r['rc']} {r['rc2']}")

    r = go((0.8, {"last_assistant_message": q2}, {}))
    seqs = [x.decode() for x in OSC.findall(r["data"])]
    check("CS-4 queued answer, next turn with its own question: only the new question",
          seqs == [want2], repr(seqs))

    # The same second Stop, but it is not a turn of this session: the first watcher
    # must still write (each is the control of the silent cases above).
    for label, env, payload in [
            ("another terminal", {"HC_TERMINAL_ID": "t98"}, {"last_assistant_message": nada}),
            ("a run (CEPA_RUN)", {"CEPA_RUN": "1"}, {"last_assistant_message": nada}),
            ("a subagent (agent_id)", {}, {"last_assistant_message": nada, "agent_id": "a1"})]:
        r = go((0.8, payload, env), wait=6, stop=True)
        seqs = [x.decode() for x in OSC.findall(r["data"])]
        check(f"CS-4 a later Stop of {label} does not supersede: blocked is written",
              seqs == [want1], repr(seqs))

    # Fail open: when the token cannot be stored, nothing supersedes and the question
    # is still raised (a worse miss than a stale blocked would be a hook that stops working).
    bad = Path(tmp) / "tmpdir" / f"herdr-needs-you-{os.getuid()}"
    shutil.rmtree(bad, ignore_errors=True)
    bad.write_text("a file where the token directory should be")
    r = go(None, wait=6, stop=True)
    seqs = [x.decode() for x in OSC.findall(r["data"])]
    check("CS-4 token directory unusable: the question is still written, exit 0",
          seqs == [want1] and r["rc"] == "0" and r["stdout"] == "", f"{seqs!r} rc={r['rc']}")
    bad.unlink()

    # The check AFTER reading `done` (the order that matters: the next turn's Stop runs
    # before the next turn's `done`), called directly: the supersede appears only
    # between the poll's first check and the read.
    h = load_hook()
    tty = Path(tmp) / "fake-tty"
    for label, flips, want_bytes in [("a token that changes after the read", [False, True], False),
                                     ("control, a token that never changes", [False, False], True)]:
        tty.write_bytes(b"")
        calls = iter(flips + [flips[-1]] * 50)
        h.superseded = lambda terminal, token, _c=calls: next(_c)
        h.find_hc = lambda: "/nonexistent/hc"
        h.state_of = lambda hc, terminal: "done"
        h.watch("t99", str(tty), b64(QUESTION), "tok")
        check(f"CS-4 direct: {label}: " + ("blocked written" if want_bytes else "nothing written"),
              bool(OSC.search(tty.read_bytes())) == want_bytes, repr(tty.read_bytes()))

    # Fail open on the read: a watcher that holds a token but cannot read the token file
    # still writes (a fresh module, the real superseded/leave_token, and a token file kept
    # inside this case's folder, since tempfile caches its directory). The control differs
    # only in the file holding another token, which supersedes.
    h2 = load_hook()
    tokfile = Path(tmp) / "own-token-file"
    h2.token_path = lambda terminal: str(tokfile)
    h2.find_hc = lambda: "/nonexistent/hc"
    h2.state_of = lambda hc, terminal: "done"
    for label, setup, want_bytes in [
            ("the token file is missing", lambda tok: tokfile.unlink(), True),
            ("control, the file holds another token", lambda tok: tokfile.write_text(tok + "-newer"), False)]:
        tokfile.unlink(missing_ok=True)
        tok = h2.leave_token("t99")
        assert tok and tokfile.read_text() == tok, "token not stored"
        setup(tok)
        tty.write_bytes(b"")
        h2.watch("t99", str(tty), b64(QUESTION), tok)
        check(f"CS-4 direct: {label}: " + ("blocked written" if want_bytes else "nothing written"),
              bool(OSC.search(tty.read_bytes())) == want_bytes, repr(tty.read_bytes()))


def test_cs5(tmp):
    """CS-5: the end of a turn of a `claude -p` child of a run writes nothing.

    Besides `CEPA_RUN` and a missing `HC_TERMINAL_ID`, a `claude -p` that is not a run
    (typed in the Bash tool of an interactive session, or started by cepa-prove)
    inherits `HC_TERMINAL_ID` and would retire the real session's watcher and raise
    its own. The hook cannot look at its own stdin (always the payload pipe), so it
    reads the stdin of the Claude Code process that owns the turn: `CLAUDE_PID`
    (exported to hooks) plus `lsof`. `CLAUDE_PID` here is a stand-in process whose
    stdin this test chooses. Every silent case has a control that differs only in the
    thing under test and must write; unknown (no/garbage/dead `CLAUDE_PID`) goes on."""
    print("CS-5: a headless child of a run writes nothing (each with a control)")
    asked = {"last_assistant_message": message(f"1. {QUESTION}\n")}
    want = f"state=blocked:kind=question:app=claude-code:msg={b64(QUESTION)}"
    token = Path(tmp) / "tmpdir" / f"herdr-needs-you-{os.getuid()}"
    helpers, fds = [], []

    def helper(stdin):
        proc = subprocess.Popen(["sleep", "60"], stdin=stdin, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
        helpers.append(proc)
        return proc.pid

    def go(env, drop=(), stop=False, wait=3, **kw):
        shutil.rmtree(token, ignore_errors=True)
        r = run_case(tmp, asked, mode="done_after:0", wait=wait, env_extra=env, drop=drop,
                     stop_after_osc=stop, **kw)
        r["token_written"] = token.exists() and any(token.iterdir())
        return r

    try:
        # What the helpers use as stdin: a pipe, and the slave side of a pty.
        pr, pw = os.pipe()
        m2, s2 = pty.openpty()
        fds += [pr, pw, m2, s2]
        pid_null = helper(subprocess.DEVNULL)
        pid_pipe = helper(pr)
        pid_pty = helper(s2)
        dead = subprocess.Popen(["true"])
        dead.wait()
        silent_cases = [
            ("CEPA_RUN", {"CEPA_RUN": "1"}, ()),
            ("CEPA_UNTIL_RUN (old name)", {"CEPA_UNTIL_RUN": "1"}, ()),
            ("no HC_TERMINAL_ID", {}, ("HC_TERMINAL_ID",)),
            ("CLAUDE_PID with stdin /dev/null", {"CLAUDE_PID": str(pid_null)}, ()),
            ("CLAUDE_PID with stdin a pipe", {"CLAUDE_PID": str(pid_pipe)}, ()),
        ]
        for label, env, drop in silent_cases:
            r = go(env, drop)
            silent(f"CS-5 {label}", r)
            check(f"CS-5 {label}: no token file written", not r["token_written"])
        controls = [
            ("no guard condition", {}),
            ("CLAUDE_PID with stdin a terminal", {"CLAUDE_PID": str(pid_pty)}),
            ("CLAUDE_PID missing (unknown goes on)", {}),
            ("CLAUDE_PID garbage (unknown goes on)", {"CLAUDE_PID": "12; echo x"}),
            ("CLAUDE_PID of a dead process (unknown goes on)", {"CLAUDE_PID": str(dead.pid)}),
        ]
        for label, env in controls:
            r = go(env, stop=True)
            seqs = [x.decode() for x in OSC.findall(r["data"])]
            check(f"CS-5 control, {label}: blocked is written", seqs == [want], repr(seqs))
            check(f"CS-5 control, {label}: token file written", r["token_written"])

        # A headless Stop after an interactive question's Stop on the same terminal
        # does not supersede it: the question is still written.
        nada = {"last_assistant_message": message("Nada pendente.\n")}
        shutil.rmtree(token, ignore_errors=True)
        r = run_case(tmp, asked, mode="done_after_s:2.5", wait=6, stop_after_osc=True,
                     second=(0.8, nada, {"CLAUDE_PID": str(pid_null)}))
        seqs = [x.decode() for x in OSC.findall(r["data"])]
        check("CS-5 a headless Stop after the question's Stop does not supersede it",
              seqs == [want] and r["rc2"] == "0", f"{seqs!r} rc2={r['rc2']}")
        shutil.rmtree(token, ignore_errors=True)
        r = run_case(tmp, asked, mode="done_after_s:2.5", wait=6, stop_after_osc=True,
                     second=(0.8, nada, {"CLAUDE_PID": str(pid_pty)}))
        seqs = [x.decode() for x in OSC.findall(r["data"])]
        check("CS-5 control: the same second Stop from a terminal session does supersede",
              seqs == [] and r["rc2"] == "0", f"{seqs!r} rc2={r['rc2']}")

        # Through the process, with a fake `lsof` first on PATH. An `lsof` that hangs
        # is "unknown" (the 3 s timeout), so the hook goes on even though the stdin is
        # /dev/null; the control prints a terminal for a pty-less pid and is silent,
        # which shows that the fake is the one the hook runs.
        fake_lsof = Path(tmp) / "bin" / "lsof"
        (Path(tmp) / "bin").mkdir(exist_ok=True)
        try:
            fake_lsof.write_text("#!/bin/sh\nexec sleep 10\n")
            fake_lsof.chmod(0o755)
            r = go({"CLAUDE_PID": str(pid_null)}, stop=True, wait=9)
            seqs = [x.decode() for x in OSC.findall(r["data"])]
            check("CS-5 an lsof that hangs (3 s timeout) is unknown: blocked is written",
                  seqs == [want], repr(seqs))
            check("CS-5 an lsof that hangs: token file written", r["token_written"])
            fake_lsof.write_text("#!/bin/sh\nprintf 'p1\\nf0\\ntCHR\\nn/dev/null\\n'\n")
            fake_lsof.chmod(0o755)
            r = go({"CLAUDE_PID": str(pid_pty)})
            silent("CS-5 control: a fake lsof printing /dev/null (pid with a pty stdin)", r)
            check("CS-5 control: a fake lsof printing /dev/null: no token file written",
                  not r["token_written"])
        finally:
            fake_lsof.unlink(missing_ok=True)

        # Called directly: every answer of session_stdin_is_terminal(), with `is`.
        h = load_hook()
        saved_pid = os.environ.get("CLAUDE_PID")
        saved = (shutil.which, os.access, subprocess.run)

        class Out:
            def __init__(self, stdout):
                self.stdout = stdout

        def ask(which, access, run):
            shutil.which, os.access, subprocess.run = which, access, run
            try:
                return h.session_stdin_is_terminal()
            finally:
                shutil.which, os.access, subprocess.run = saved

        calls = []

        def run_out(text):
            def run(argv, **kw):
                calls.append(argv)
                return Out(text)
            return run

        def run_raises(argv, **kw):
            raise OSError("boom")

        try:
            os.environ["CLAUDE_PID"] = "12345"
            found = lambda name: "/fake/lsof"
            nowhere = lambda name: None
            yes = lambda path, mode: True
            no = lambda path, mode: False
            check("CS-5 direct: no lsof anywhere is None",
                  ask(nowhere, no, run_out("n/dev/pts/3\n")) is None)
            check("CS-5 direct: subprocess.run raising OSError is None",
                  ask(found, yes, run_raises) is None)
            calls.clear()
            res = ask(nowhere, lambda p, m: p == "/usr/sbin/lsof", run_out("n/dev/pts/3\n"))
            check("CS-5 direct: no `which` but /usr/sbin/lsof runs that path",
                  res is True and calls and calls[0][0] == "/usr/sbin/lsof"
                  and calls[0][1:] == ["-a", "-p", "12345", "-d", "0", "-Ftn"],
                  f"{res!r} {calls!r}")
            for text, expected in [("n/dev/pts/3\n", True), ("n/dev/ttys014\n", True),
                                   ("p1\nf0\ntCHR\nn/dev/null\n", False),
                                   ("n->0xabc\n", False), ("npipe\n", False),
                                   ("p1\nf0\ntCHR\n", None), ("", None)]:
                res = ask(found, yes, run_out(text))
                check(f"CS-5 direct: lsof output {text!r} is {expected!r}",
                      res is expected, repr(res))
        finally:
            shutil.which, os.access, subprocess.run = saved
            if saved_pid is None:
                os.environ.pop("CLAUDE_PID", None)
            else:
                os.environ["CLAUDE_PID"] = saved_pid
    finally:
        for proc in helpers:
            proc.kill()
            proc.wait(timeout=10)
        for fd in fds:
            try:
                os.close(fd)
            except OSError:
                pass


def test_last_line(tmp):
    print("CS-2: a last line that ends in ? leaves the session under Needs you")
    last = "Topo essa regra?"
    text = "Feito. Mudei a regra.\n\n### Detalhe técnico\n\nTrês arquivos.\n\n" + last + "\n"
    r = run_case(tmp, {"last_assistant_message": text}, mode="done_after:4", wait=12,
                 stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    want = f"state=blocked:kind=question:app=claude-code:msg={b64(last)}"
    check("last line: blocked/question/claude-code with the line as msg",
          bool(seqs) and seqs[-1].decode() == want, f"{seqs!r} want {want}")
    check("last line: written only after done was read",
          r["first"] is not None and r["done_at"] is not None
          and r["first"] >= r["done_at"] - 0.05,
          f"first={r['first']} done_at={r['done_at']}")
    r = run_case(tmp, {"last_assistant_message": "Feito.\n\n**Topo essa regra?**\n\n\n"},
                 mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("last line: bold line, trailing blank lines: msg without the asterisks",
          bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(last)}"), repr(seqs))
    for label, text in [
        ("question in the middle", "Topo essa regra?\n\nFeito, nada mais a dizer.\n"),
        ("plain ending", "Feito.\n\nTopo essa regra.\n"),
        ("Nada pendente", message("Nada pendente.\n")),
        ("question inside an open fence", "Feito.\n\n```\nTopo essa regra?\n"),
        ("message ends with a closing fence", "```\nTopo essa regra?\n```\n"),
    ]:
        silent(f"last line negative, {label}",
               run_case(tmp, {"last_assistant_message": text}, mode="done_after:0"))


def test_last_line_parsing(tmp):
    print("CS-2 parsing: last_line_question and first_question called directly")
    h = load_hook()
    fq = h.first_question
    cases = [
        ("plain", "a\n\nTopo essa regra?\n", "Topo essa regra?"),
        ("trailing blanks", "Topo essa regra?   \t\n\n  \n", "Topo essa regra?"),
        ("bold", "**Topo essa regra?**", "Topo essa regra?"),
        ("underscore emphasis", "__Topo essa regra?__\n", "Topo essa regra?"),
        ("italic then blanks", "*Topo essa regra?*  \n", "Topo essa regra?"),
        ("emphasis closed before the ? is kept", "**Topo essa regra**?", "**Topo essa regra**?"),
        ("emphasis only in the middle is kept", "Mato *isto* agora?", "Mato *isto* agora?"),
        ("bullet", "- Topo essa regra?", "Topo essa regra?"),
        ("star bullet and bold", "* **Topo essa regra?**", "Topo essa regra?"),
        ("quote", "> Topo essa regra?", "Topo essa regra?"),
        ("heading", "## Topo essa regra?", "Topo essa regra?"),
        ("numbered outside the section", "1. Topo essa regra?", "Topo essa regra?"),
        ("quote, bullet, bold", "> - **Topo essa regra?**", "Topo essa regra?"),
        ("the fence closed before the line", "```\ncodigo\n```\nTopo essa regra?", "Topo essa regra?"),
        ("NFC", "Topo essa regra?".replace("o", "o\u0301", 1) + "\n", None),
        ("S3 blank between the ? and the closing emphasis",
         "**Topo essa regra? **", "Topo essa regra?"),
        ("S4 unbalanced closing emphasis", "Topo essa regra?**", "Topo essa regra?"),
        ("S5 seven hashes are not a heading", "####### Topo essa regra?",
         "####### Topo essa regra?"),
        ("S6 a hashtag without a space is not a heading", "#Topo essa regra?",
         "#Topo essa regra?"),
        ("S7 three nested quotes", "> > > Topo essa regra?", "Topo essa regra?"),
        ("S8 indented quote marker", "   > Topo essa regra?", "Topo essa regra?"),
        ("S9 tab after the heading hashes", "#\tTopo essa regra?", "Topo essa regra?"),
    ]
    for name, text, want in cases:
        got = fq(text)
        if want is None:  # decomposed accent: the result is the NFC form
            want = "Topo essa regra?".replace("o", "ó", 1)
        check(f"last line: {name}", got == want, repr(got))
    for name, text in [
        ("a ? in the middle", "Topo essa regra?\nFeito.\n"),
        ("plain ending", "Topo essa regra.\n"),
        ("? followed by text", "Topo? essa regra\n"),
        ("empty", ""),
        ("only blanks", "  \n\n"),
        ("open fence", "```\nTopo essa regra?"),
        ("closing fence", "```\nTopo essa regra?\n```"),
        ("Nada pendente", "### Decisões e próximos passos\n\nNada pendente.\n"),
        ("only emphasis", "***\n"),
        ("S1 a question followed by a bare opening fence", "Topo essa regra?\n```"),
        ("S1 a question followed by an empty fence", "Topo essa regra?\n```\n```"),
        ("S2 an indented fence opens a fence", "   ```\nTopo essa regra?\n"),
    ]:
        check(f"last line negative: {name}", fq(text) is None, repr(fq(text)))
    head = "### Decisões e próximos passos\n\n"
    check("precedence: the numbered item wins over a question on the last line",
          fq(head + "1. Mato X?\n2. Mato Y?\n\nTopo essa regra?\n") == "Mato X?",
          repr(fq(head + "1. Mato X?\n2. Mato Y?\n\nTopo essa regra?\n")))
    check("Nada pendente, then a last line that ends in ?: the last line counts",
          fq(head + "Nada pendente.\n\nTopo essa regra?\n") == "Topo essa regra?",
          repr(fq(head + "Nada pendente.\n\nTopo essa regra?\n")))
    check("a heading after the section hides nothing from the last-line rule",
          fq(head + "Nada pendente.\n\n### Outro\n\nTopo essa regra?\n") == "Topo essa regra?")


def test_last_line_hostile(tmp):
    print("CS-2 hostile: a very long last line costs linear time")
    h = load_hook()
    n = 60000
    lines = {
        "spaces": " " * n + "x",
        "spaces then ?": "a" + " " * n + "?",
        "? then spaces": "?" + " " * n,
        "asterisks": "*" * n,
        "? then asterisks": "?" + "*" * n,
        "asterisks around ?": "*" * n + "?" + "*" * n,
        "underscores": "_" * n,
        "? then underscores": "?" + "_" * n,
        "underscores around ?": "_" * n + " a?" + "_" * n,
        "quotes": ">" * n + "?",
        "hashes": "#" * n + " a?",
        "digits": "1" * n + "?",
        "bullets": "- " * n + "?",
        "mixed": " *_" * (n // 3) + "?" + " *_" * (n // 3),
    }
    for name, line in lines.items():
        t0 = time.time()
        got = h.first_question("Feito.\n\n" + line + "\n")
        took = time.time() - t0
        check(f"hostile last line, {name}: under 1 s", took < 1.0,
              f"{took:.2f}s result {str(got)[:30]!r}")
    # The same through the whole hook: one capped msg, no hang.
    r = run_case(tmp, {"last_assistant_message": "Feito.\n\n" + "*" * n + "a?" + "*" * n},
                 mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("hostile last line: through the hook, one 7501 with a capped msg",
          len(seqs) == 1 and len(base64.b64decode(
              seqs[0].decode().split("msg=", 1)[1])) <= 200, repr(seqs)[:200])


def test_last_line_limits(tmp):
    """The written limits of the CS-2 rule (spec "Decided without asking", where
    each entry says whether the owner confirmed it), one case each. They pin what the hook does today: a
    change that moves one of them has to change the spec entry in the same commit."""
    print("CS-2 limits: what the simple rule does and does not catch, as written")
    h = load_hook()
    fq = h.first_question
    url = "veja https://example.com/a?"
    check("limit: a last line that is a URL ending in ? raises the notice",
          fq("Feito.\n\n" + url + "\n") == url, repr(fq("Feito.\n\n" + url + "\n")))
    r = run_case(tmp, {"last_assistant_message": "Feito.\n\n" + url + "\n"},
                 mode="done_after:0", wait=8, stop_after_osc=True)
    seqs = OSC.findall(r["data"])
    check("limit: the URL line goes through the hook as blocked with the URL as msg",
          bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(url)}"), repr(seqs))
    tilde = "~~~\nTopo essa regra?\n"
    check("limit: a ? line left inside a ~~~ fence is not recognised as code and raises",
          fq(tilde) == "Topo essa regra?", repr(fq(tilde)))
    check("limit: a ? line inside a ``` fence does not (control for the ~~~ case)",
          fq("```\nTopo essa regra?\n") is None)
    for name, text in [
        ("fullwidth ？", "Topo essa regra\uff1f\n"),
        ("zero-width space after ?", "Topo essa regra?\u200b\n"),
        ("zero-width joiner after ?", "Topo essa regra?\u200d\n"),
        ("parentheses (Topo?)", "(Topo?)\n"),
    ]:
        check(f"limit: {name} stays under Done", fq("Feito.\n\n" + text) is None,
              repr(fq("Feito.\n\n" + text)))
        silent(f"limit through the hook, {name}",
               run_case(tmp, {"last_assistant_message": "Feito.\n\n" + text},
                        mode="done_after:0"))
    for name, line in [
        ("a last line that is only ?", "?"),
        ("a last line indented by 4 spaces", "    Topo essa regra?"),
        ("Nada pendente? as the last line", "Nada pendente?"),
        ("Nada pendente? under the Decisões heading", "Nada pendente?"),
    ]:
        text = "Feito.\n\n" + line + "\n"
        if "under the Decisões heading" in name:
            text = "Feito.\n\n### Decisões e próximos passos\n\n" + line + "\n"
        want = line.strip()
        check(f"limit: {name} raises the notice", fq(text) == want, repr(fq(text)))
        r = run_case(tmp, {"last_assistant_message": text}, mode="done_after:0", wait=8,
                     stop_after_osc=True)
        seqs = OSC.findall(r["data"])
        check(f"limit through the hook, {name}: blocked with the line as msg",
              bool(seqs) and seqs[-1].decode().endswith(f"msg={b64(want)}"), repr(seqs))
    for name, line in [
        ("Topo? inside double quotes", '"Topo?"'),
        ("Topo? :)", "Topo? :)"),
        ("a Markdown link", "[Topo?](https://example.com/a)"),
        ("~~Topo?~~", "~~Topo?~~"),
        ("Topo? followed by an emoji", "Topo? \U0001F600"),
        ("Topo?<br>", "Topo?<br>"),
    ]:
        text = "Feito.\n\n" + line + "\n"
        check(f"limit: {name} stays under Done", fq(text) is None, repr(fq(text)))
        silent(f"limit through the hook, {name}",
               run_case(tmp, {"last_assistant_message": text}, mode="done_after:0"))
    check("limit control: the same words ending in a plain ? raise",
          fq("Feito.\n\nTopo essa regra?\n") == "Topo essa regra?")


def test_cs9(tmp):
    """CS-9: a question wins over a background shell still running.

    Measured live 2026-12-13 (claude 2.1.346, Herdr app): a turn that starts a
    `run_in_background` shell and ends with the question never writes `done`; its
    last status is `working` with `msg` "1 shell still running". The watcher only
    wrote after `done`, so it wrote nothing and the question stayed under
    "Working". Now a `working` read whose `msg` is a string ending in "still running"
    (right-stripped) counts like `done`. Plain `working`, `working` with any other
    msg, a non-string msg, and any other state with that msg keep the watcher
    polling. Each silent case differs from a case that writes only in the thing under
    test."""
    print("CS-9: working with a msg ending in 'still running' is a background shell")
    asked = {"last_assistant_message": message(f"1. {QUESTION}\n2. outra coisa?\n")}
    want = f"state=blocked:kind=question:app=claude-code:msg={b64(QUESTION)}"

    def seqs_of(r):
        return [x.decode() for x in OSC.findall(r["data"])]

    for label, msg in [("1 shell", "1 shell still running"),
                       ("2 shells", "2 shells still running"),
                       ("trailing blanks", "1 shell still running  ")]:
        r = run_case(tmp, asked, mode=f"then:6:working:{msg}", wait=12, stop_after_osc=True)
        seqs = seqs_of(r)
        check(f"CS-9 {label}: blocked/question/claude-code with the first item, once",
              seqs == [want], repr(seqs))
        check(f"CS-9 {label}: nothing written before the fake reported the shell",
              r["first"] is not None and r["seen_at"] is not None
              and r["first"] >= r["seen_at"] - 0.05,
              f"first={r['first']} seen_at={r['seen_at']}")
        check(f"CS-9 {label}: plain working was polled first",
              len(r["calls"].splitlines()) >= 7, r["calls"])
        check(f"CS-9 {label}: exit 0, empty stdout", r["rc"] == "0" and r["stdout"] == "",
              f"rc={r['rc']} stdout={r['stdout']!r}")

    # The whole 5 s window, through the process: only the msg tells these apart from
    # the cases above.
    for label, msg in [("a msg that only contains it", "still running tests"),
                       ("a msg that is another word", "Running tests")]:
        r = run_case(tmp, asked, mode=f"then:2:working:{msg}", wait=6.5)
        check(f"CS-9 working with {label}: nothing written",
              not OSC.search(r["data"]), repr(r["data"][-120:]))
        check(f"CS-9 working with {label}: polled over the whole window",
              len(r["calls"].splitlines()) >= 15, str(len(r["calls"].splitlines())))
    r = run_case(tmp, asked, mode="then:2:blocked:1 shell still running", wait=6.5)
    check("CS-9 another state with that msg (blocked): nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))
    r = run_case(tmp, asked, mode="then:2:idle:1 shell still running", wait=6.5)
    check("CS-9 another state with that msg (idle): nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))

    # A msg that is not a string must not break the watcher: done still raises it.
    for label, msg in [("null", "@null"), ("a number", "@int")]:
        r = run_case(tmp, asked, mode=f"msg_then_done:3:{msg}", wait=8, stop_after_osc=True)
        check(f"CS-9 a {label} msg, then done: blocked is written",
              seqs_of(r) == [want], repr(seqs_of(r)))
    r = run_case(tmp, asked, mode="then:2:working:@null", wait=6.5)
    check("CS-9 working with a null msg: nothing written", not OSC.search(r["data"]),
          repr(r["data"][-120:]))
    r = run_case(tmp, asked, mode="then:2:working:@int", wait=6.5)
    check("CS-9 working with a number as msg: nothing written", not OSC.search(r["data"]),
          repr(r["data"][-120:]))

    # A CS-2 question (last line ends in "?", no numbered section) wins the same way,
    # and its own msg is the one written.
    last_q = "Topo essa regra?"
    cs2 = {"last_assistant_message": "Feito. Mudei a regra.\n\n" + last_q + "\n"}
    r = run_case(tmp, cs2, mode="then:6:working:1 shell still running", wait=12,
                 stop_after_osc=True)
    check("CS-9 with a CS-2 question (last line ends in ?): blocked with that line, once",
          seqs_of(r) == [f"state=blocked:kind=question:app=claude-code:msg={b64(last_q)}"],
          repr(seqs_of(r)))
    r = run_case(tmp, cs2, mode="then:2:working:Running tests", wait=6.5)
    check("CS-9 CS-2 question, working with another msg: nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))
    # CS-4 with the shell msg is not what is under test here: a plain `working` with
    # no msg key at all (the owner answered, new turn) stays silent for the whole window.
    r = run_case(tmp, asked, mode="working", wait=6.5)
    check("CS-9 plain working with no msg for the whole window: nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))

    # No pending question: the shell makes no difference, herdr-core is never called.
    nada = {"last_assistant_message": message("Nada pendente.\n")}
    silent("CS-9 no question, shell alive", run_case(tmp, nada, mode="then:0:working:1 shell still running",
                                                    wait=3))

    # Superseded: a later Stop of the terminal before the shell is read. The older
    # watcher must stop polling at once (the check before the poll), and write nothing.
    # 8 polls, not more: the control below needs all of them inside the watcher's 5 s,
    # and at 12 a loaded machine (about 0.4 s a poll) failed it on 2026-12-14.
    mode = "then:8:working:1 shell still running"
    r = run_case(tmp, asked, mode=mode, wait=6.5,
                 second=(0.5, {"last_assistant_message": nada["last_assistant_message"]}, {}))
    check("CS-9 superseded before the shell is read: nothing written",
          not OSC.search(r["data"]), repr(r["data"][-120:]))
    check("CS-9 superseded: the older watcher stopped polling before the shell was reported",
          r["seen_at"] is None and len(r["calls"].splitlines()) <= 8, r["calls"])
    r = run_case(tmp, asked, mode=mode, wait=8, stop_after_osc=True)
    check("CS-9 control, no later Stop: the same fake writes blocked",
          seqs_of(r) == [want], repr(seqs_of(r)))

    # Called directly, with `herdr-core get` answered by a stand-in for subprocess.run.
    class Out:
        def __init__(self, status):
            self.stdout = json.dumps({"id": "t99", "status": status})

    def watch_direct(h, status, flips, seconds=0.5):
        tty = Path(tmp) / "fake-tty9"
        tty.write_bytes(b"")
        calls = iter(flips + [flips[-1]] * 500)
        h.superseded = lambda terminal, token, _c=calls: next(_c)
        h.find_hc = lambda: "/nonexistent/hc"
        h.WATCH_SECONDS, h.POLL_SECONDS = seconds, 0.02
        saved = h.subprocess.run
        h.subprocess.run = lambda argv, **kw: Out(status)
        try:
            h.watch("t99", str(tty), b64(QUESTION), "tok")
        finally:
            h.subprocess.run = saved
        return bool(OSC.search(tty.read_bytes()))

    shell = {"state": "working", "app": "claude-code", "msg": "1 shell still running"}
    check("CS-9 direct: a token that changes AFTER reading the shell: nothing written",
          watch_direct(load_hook(), shell, [False, True]) is False)
    check("CS-9 direct: control, a token that never changes: blocked written",
          watch_direct(load_hook(), shell, [False, False]) is True)
    check("CS-9 direct: a token that changed BEFORE the poll: nothing written",
          watch_direct(load_hook(), shell, [True]) is False)
    for label, status, want_bytes in [
            ("plain working", {"state": "working"}, False),
            ("working, msg null", {"state": "working", "msg": None}, False),
            ("working, msg a list", {"state": "working", "msg": ["still running"]}, False),
            ("working, msg a number", {"state": "working", "msg": 3}, False),
            ("working, empty msg", {"state": "working", "msg": ""}, False),
            ("working, msg 'still running tests'",
             {"state": "working", "msg": "still running tests"}, False),
            ("working, msg 'Running tests'", {"state": "working", "msg": "Running tests"}, False),
            ("working, msg 'still running' alone",
             {"state": "working", "msg": "still running"}, True),
            ("working, msg '3 shells still running\n'",
             {"state": "working", "msg": "3 shells still running\n"}, True),
            ("working, msg '1 shell STILL RUNNING' (case matters)",
             {"state": "working", "msg": "1 shell STILL RUNNING"}, False),
            ("working, msg '1 shell Still running' (case matters)",
             {"state": "working", "msg": "1 shell Still running"}, False),
            ("working, msg '1 shell still running.' (a full stop breaks the end)",
             {"state": "working", "msg": "1 shell still running."}, False),
            ("working, msg 'still  running' (two spaces)",
             {"state": "working", "msg": "still  running"}, False),
            ("working, msg 'a still running b' (in the middle)",
             {"state": "working", "msg": "a still running b"}, False),
            ("working, msg 'still running' then a tab",
             {"state": "working", "msg": "1 shell still running\t"}, True),
            ("working, msg only blanks", {"state": "working", "msg": "   "}, False),
            ("working, msg a dict", {"state": "working", "msg": {"a": "still running"}}, False),
            ("blocked with the msg", {"state": "blocked", "msg": "1 shell still running"}, False),
            ("idle with the msg", {"state": "idle", "msg": "1 shell still running"}, False),
            ("no status", {}, False),
            ("done with another msg", {"state": "done", "msg": "x"}, True)]:
        got = watch_direct(load_hook(), status, [False])
        check(f"CS-9 direct: {label}: " + ("blocked written" if want_bytes else "nothing written"),
              got is want_bytes, repr(status))

# Row shapes measured in 250 real transcripts (claude 2.1.293 to 2.1.347), see CS-10.
def _owner(text="sim", source="typed"):
    row = {"type": "user", "origin": {"kind": "human"},
           "message": {"role": "user", "content": text}}
    if source:
        row["promptSource"] = source
    return row


def _auto(kind="task-notification", text="<task-notification>shell done</task-notification>"):
    row = {"type": "user", "origin": {"kind": kind}, "promptSource": "system",
           "message": {"role": "user", "content": text}}
    if kind == "peer":
        row["isMeta"] = True
    return row


def _said(text, **extra):
    return {"type": "assistant", "message": {"role": "assistant",
            "content": [{"type": "text", "text": text}]}, **extra}


def _tool_use(name="Bash"):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "tool_use", "id": "toolu_1", "name": name, "input": {}}]}}


def _tool_result(**extra):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"}]}, **extra}


def _queued(kind="human"):
    att = {"type": "queued_command", "prompt": "sim", "commandMode": "prompt"}
    if kind:
        att["origin"] = {"kind": kind}
    return {"type": "attachment", "attachment": att}


def test_cs10(tmp):
    """CS-10: an unanswered question stays under "Needs you" after the background shell ends.

    Measured live 2026-12-13: when the shell ends Claude Code opens a turn by itself
    (a row `origin.kind: task-notification`, `promptSource: system`) whose message has
    no question and writes `done` at its end, so the question vanished. The hook now
    walks the transcript BACKWARDS when the current message has no question: an
    automatic opening row is a boundary and the last text before it is how the previous
    turn ended; the owner acting (a human row, an unknown row, an option box answer, a
    queued human prompt) stops the walk. Every silent case has a control that differs
    only in the thing under test and writes."""
    print("CS-10: the question is kept through the turn Claude Code opens by itself")
    h = load_hook()
    check("CS-10 the cap the hook ships with is 32 MB (read before the test reassigns it)",
          getattr(h, "TRANSCRIPT_CAP", None) == 32 * 1024 * 1024, repr(getattr(h, "TRANSCRIPT_CAP", None)))
    q1 = message(f"1. {QUESTION}\n")
    other = "Troco a flag? Recomendo sim: é a segunda pergunta."
    q2 = message(f"1. {other}\n")
    final = "Shell finished."
    ask = [_owner("rode isso em background"), _tool_use(), _tool_result(), _said(q1)]
    n = [0]

    def go(label, rows, expect, mode="done_after:0", payload_extra=None, **kw):
        """`rows` is the transcript (dicts, or raw strings for broken lines); `expect`
        the question that must be written, or None for silence."""
        n[0] += 1
        tp = Path(tmp) / f"t{n[0]}.jsonl"
        tp.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows) + "\n")
        payload = {"transcript_path": str(tp), "last_assistant_message": final}
        payload.update(payload_extra or {})
        if expect is None:
            r = run_case(tmp, payload, mode=mode, wait=1.0, **kw)
            silent(f"CS-10 {label}", r)
        else:
            r = run_case(tmp, payload, mode=mode, wait=8, stop_after_osc=True, **kw)
            seqs = [x.decode() for x in OSC.findall(r["data"])]
            want = f"state=blocked:kind=question:app=claude-code:msg={b64(expect)}"
            check(f"CS-10 {label}: blocked with {expect[:24]!r}", seqs == [want], repr(seqs))
            check(f"CS-10 {label}: exit 0, empty stdout", r["rc"] == "0" and r["stdout"] == "",
                  f"rc={r['rc']} stdout={r['stdout']!r}")
        return r

    # Kept.
    go("one automatic turn, then done", [*ask, _auto(), _said(final)], QUESTION)
    go("one automatic turn, another shell still running", [*ask, _auto(), _said(final)], QUESTION,
       mode="then:0:working:1 shell still running")
    go("two automatic turns", [*ask, _auto(), _said("A done."), _auto(), _said(final)], QUESTION)
    go("a turn that ended with tool calls only in between",
       [*ask, _auto(), _said("A done."), _tool_use(), _tool_result(), _auto(), _said(final)], QUESTION)
    go("a peer turn (subagent hand-back, other session)",
       [*ask, _auto("peer", "hello from a peer"), _said(final)], QUESTION)
    go("no origin but promptSource system",
       [*ask, {"type": "user", "promptSource": "system", "message": {"content": "x"}}, _said(final)],
       QUESTION)
    go("the automatic prompt arrived mid-turn (queued attachment, task-notification)",
       [*ask, _auto(), _said("A done."), _queued("task-notification"), _said(final)], QUESTION)
    go("noise in between: meta, Stop hook feedback, compact summary, sidechain, blank and non-object lines",
       [*ask,
        {"type": "user", "isMeta": True, "message": {"content": "Stop hook feedback: x"}},
        {"type": "user", "isCompactSummary": True, "origin": {"kind": "human"},
         "message": {"content": "This session is being continued"}},
        "", "  ", "[1,2]", "7", '"text"',
        {"type": "user", "isSidechain": True, "origin": {"kind": "human"},
         "message": {"content": "sub"}},
        {"type": "system", "subtype": "x"},
        _auto(),
        {"type": "user", "isMeta": True, "message": {"content": "<system-reminder>x</system-reminder>"}},
        _said("sidechain says no?", isSidechain=True),
        _tool_use(), _tool_result(),
        _said(final)], QUESTION)
    for label, line in [("not JSON", "{not json"), ("a row cut in half", '{"type": "assistant", "mess')]:
        go(f"a line that cannot be read ({label}) after the question: it may be the answer",
           [*ask, line, _auto(), _said(final)], None)
        go(f"control: the same line ({label}) older than the question",
           [line, *ask, _auto(), _said(final)], QUESTION)

    # The newest question wins; when the automatic turn brings none the old one stays.
    # (the automatic turn that brings a question is the hook's normal path)
    go("an automatic turn with a new question: the new one",
       [*ask, _auto(), _said(q2)], other, payload_extra={"last_assistant_message": q2})
    go("a third automatic turn without a question shows the newest",
       [*ask, _auto(), _said(q2), _auto(), _said(final)], other)
    go("the new question is a last line ending in ?",
       [*ask, _auto(), _said("Feito.\n\nTopo essa regra?"), _auto(), _said(final)], "Topo essa regra?")

    # The supersede token still works for a kept question.
    asked_rows = [*ask, _auto(), _said(final)]
    tp = Path(tmp) / "tsup.jsonl"
    tp.write_text("\n".join(json.dumps(r) for r in asked_rows) + "\n")
    payload = {"transcript_path": str(tp), "last_assistant_message": final}
    mode = "then:8:working:1 shell still running"
    r = run_case(tmp, payload, mode=mode, wait=6.5,
                 second=(0.5, {"last_assistant_message": "Nada pendente."}, {}))
    check("CS-10 superseded by a later Stop: nothing written", not OSC.search(r["data"]),
          repr(r["data"][-120:]))
    check("CS-10 superseded: the watcher stopped polling at once",
          r["seen_at"] is None and len(r["calls"].splitlines()) <= 8, r["calls"])
    r = run_case(tmp, payload, mode=mode, wait=8, stop_after_osc=True)
    check("CS-10 control, no later Stop: the same kept question is written",
          [x.decode() for x in OSC.findall(r["data"])]
          == [f"state=blocked:kind=question:app=claude-code:msg={b64(QUESTION)}"])

    # Silent: the owner acted (each differs from a kept case only in the owner row).
    go("owner typed an answer, answered turn, then an automatic turn",
       [*ask, _owner("sim"), _said("Certo."), _auto(), _said(final)], None)
    go("owner typed an answer in the current turn",
       [*ask, _owner("sim")], None, payload_extra={"last_assistant_message": "Certo."})
    go("owner's slash command (human, no promptSource)",
       [*ask, _owner("<command-name>/model</command-name>", source=None), _auto(), _said(final)], None)
    for label, text in [("`!` command, <bash-input>", "<bash-input>ls</bash-input>"),
                        ("`!` command, <bash-stdout>", "<bash-stdout>a</bash-stdout><bash-stderr></bash-stderr>"),
                        ("local command, <command-name>",
                         "<command-name>/model</command-name><command-message>model</command-message>"),
                        ("local command, <local-command-stdout>",
                         "<local-command-stdout>Set model</local-command-stdout>")]:
        go(f"{label}: user row with NO origin (unrecognised)",
           [*ask, {"type": "user", "message": {"role": "user", "content": text}}, _auto(), _said(final)],
           None)
    go("owner's `!` command (human, no promptSource)",
       [*ask, _owner("<bash-input>ls</bash-input>", source=None), _auto(), _said(final)], None)
    go("owner's queued prompt arrived mid-turn (human attachment)",
       [*ask, _auto(), _said("A done."), _queued("human"), _said(final)], None)
    go("a queued prompt with no origin (unknown)",
       [*ask, _auto(), _said("A done."), _queued(None), _said(final)], None)
    box = {"toolUseResult": {"questions": [{"question": "q?"}], "answers": {"q?": "sim"}}}
    go("owner answered the option box",
       [*ask, _auto(), _tool_use("AskUserQuestion"), _tool_result(**box), _said(final)], None)
    go("control of the option box: an ordinary tool result is not the owner",
       [*ask, _auto(), _tool_use("AskUserQuestion"),
        _tool_result(toolUseResult={"questions": [{"question": "q?"}]}), _said(final)], QUESTION)
    go("automatic turn after an owner turn that had no question",
       [_owner("faça X"), _said("Feito."), _auto(), _said(final)], None)
    go("unknown user row (interruption, no origin)",
       [*ask, {"type": "user", "message": {"content": "[Request interrupted by user]"}},
        _auto(), _said(final)], None)
    go("unknown user row (older version, plain prompt)",
       [*ask, {"type": "user", "message": {"role": "user", "content": "sim"}},
        _auto(), _said(final)], None)
    go("unknown origin kind", [*ask, {"type": "user", "origin": {"kind": "weird"},
                                       "message": {"content": "x"}}, _auto(), _said(final)], None)
    go("the question was only in a sidechain",
       [_owner("faça X"), _said(q1, isSidechain=True), _auto(), _said(final)], None)
    go("the current turn's own earlier text with a question is not used",
       [_owner("faça X"), _said(q1), _tool_use(), _tool_result(), _said(final)], None)
    go("control: the same text one turn earlier is kept",
       [_owner("faça X"), _said(q1), _auto(), _said(final)], QUESTION)
    go("an empty transcript", [], None)
    go("a question asked mid-turn, the turn ended with plain text, then an automatic turn",
       [_owner("faca X"), _said(q1), _tool_use(), _tool_result(), _said("Pronto."), _auto(), _said(final)], None)
    go("control: the same turn ending on the question, then an automatic turn",
       [_owner("faca X"), _tool_use(), _tool_result(), _said(q1), _auto(), _said(final)], QUESTION)

    # No usable transcript: silent, exit 0, and never a hang on a FIFO.
    tdir = Path(tmp) / "tr"
    tdir.mkdir(exist_ok=True)
    fifo = tdir / "fifo"
    os.mkfifo(fifo)
    binary = tdir / "bin.jsonl"
    binary.write_bytes(bytes(range(256)) * 400)
    for label, path in [("a missing file", str(tdir / "nope.jsonl")), ("a directory", str(tdir)),
                        ("a FIFO", str(fifo)), ("a binary file", str(binary)),
                        ("an empty path", ""), ("a number", 5)]:
        silent(f"CS-10 transcript_path is {label}",
               run_case(tmp, {"transcript_path": path, "last_assistant_message": final}, wait=1.0))
    silent("CS-10 no transcript_path at all", run_case(tmp, {"last_assistant_message": final}, wait=1.0))
    silent("CS-10 a kept question inside a run (CEPA_RUN)",
           run_case(tmp, payload, mode="done_after:0", env_extra={"CEPA_RUN": "1"}, wait=1.0))

    # Direct: the backwards reader. Big transcripts, the cap, lines split between blocks.
    if not hasattr(h, "pending_question"):
        check("CS-10 the hook has pending_question (the backwards reader)", False)
        return
    def write_rows(path, rows, pad_rows=0, pad_bytes=0):
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows[:1]:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
            filler = json.dumps(_tool_result(blob="x" * 1000)) + "\n"
            for _ in range(pad_rows):
                fh.write(filler)
            if pad_bytes:
                fh.write(json.dumps(_tool_result(blob="é" * pad_bytes), ensure_ascii=False) + "\n")
            for r in rows[1:]:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    base = [*ask, _auto(), _said(final)]
    big = Path(tmp) / "big.jsonl"
    write_rows(big, [_said(q1), _auto(), _said(final)], pad_rows=20000)   # about 22 MB
    size = big.stat().st_size
    t0 = time.time()
    got = h.pending_question(str(big))
    took = time.time() - t0
    check(f"CS-10 a {size // 1000000} MB transcript: the question is found, in under 3 s",
          got == QUESTION and took < 3, f"{got!r} in {took:.2f}s")
    check("CS-10 the reader does not load the whole file in one read",
          h.BLOCK <= 1 << 20, str(h.BLOCK))
    # An owner row at the end: stops at once, however big the file is.
    write_rows(big, [_said(q1), _owner("sim"), _said(final)], pad_rows=20000)
    t0 = time.time()
    got, took = h.pending_question(str(big)), time.time() - t0
    check("CS-10 big transcript, owner row near the end: no question, fast",
          got is None and took < 1, f"{got!r} in {took:.2f}s")
    # The same question beyond the cap is not looked for.
    h.TRANSCRIPT_CAP = 1_000_000
    write_rows(big, [_said(q1), _auto(), _said(final)], pad_rows=1500)    # 1.5 MB of filler
    check("CS-10 past the byte cap: no question", h.pending_question(str(big)) is None)
    h.TRANSCRIPT_CAP = 3_000_000
    check("CS-10 control, same file under the cap: the question", h.pending_question(str(big)) == QUESTION)
    h.TRANSCRIPT_CAP = 32 * 1024 * 1024
    check("CS-10 the default cap is 32 MB", h.TRANSCRIPT_CAP == 32 * 1024 * 1024)
    # One huge line (a 12 MB tool output) between: joined once, not quadratically.
    write_rows(big, [_said(q1), _auto(), _said(final)], pad_bytes=6_000_000)
    t0 = time.time()
    got, took = h.pending_question(str(big)), time.time() - t0
    check("CS-10 one 12 MB line in between: found, in under 3 s", got == QUESTION and took < 3,
          f"{got!r} in {took:.2f}s")
    # A line split between blocks, with accents (2-byte characters cut in half).
    accented = message("1. Mato o hook antigo? Não, é só açaí: coração, ação, ñandú, 日本語, 🙂?\n")
    want_acc = "Mato o hook antigo? Não, é só açaí: coração, ação, ñandú, 日本語, 🙂?"
    rows = [_said(accented), _auto(), _said(final)]
    bad = []
    for block in (1, 2, 3, 5, 7, 64, 100, 4096):
        h.BLOCK = block
        for pad in range(0, 9):
            f = Path(tmp) / "split.jsonl"
            with open(f, "w", encoding="utf-8") as fh:
                fh.write("é" * pad + "\n")
                for r in rows:
                    fh.write(json.dumps(r, ensure_ascii=False) + "\n")
                fh.write('"' + "ç" * pad + '"')   # a last line with no newline, readable
            if h.pending_question(str(f)) != want_acc:
                bad.append((block, pad))
    h.BLOCK = 1 << 16
    check("CS-10 lines split between blocks of 1 to 4096 bytes, with accents: question intact",
          not bad, repr(bad[:5]))
    # A file that ends without a newline, and one whose first line is the opening.
    f = Path(tmp) / "nonl.jsonl"
    f.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in base))
    check("CS-10 no trailing newline: found", h.pending_question(str(f)) == QUESTION)
    f.write_text("\n".join(json.dumps(r) for r in [_auto(), _said(final)]))
    check("CS-10 a file that starts with the automatic row: nothing before it", h.pending_question(str(f)) is None)
    for bad_path in [None, 5, "", str(tdir), str(tdir / "nope"), str(fifo)]:
        check(f"CS-10 direct pending_question({bad_path!r}) is None", h.pending_question(bad_path) is None)

    # Direct: the survivors of the perturbation review (one small transcript each).
    def pq(label, rows, want, raw=None):
        f = Path(tmp) / "pq.jsonl"
        data = b"".join((r.encode() if isinstance(r, str) else json.dumps(r, ensure_ascii=False).encode()) + b"\n"
                        for r in rows)
        f.write_bytes(raw(data) if raw else data)
        got = h.pending_question(str(f))
        check(f"CS-10 direct: {label}", got == want, repr(got))

    pq("control: ask, automatic, final -> the question", [*ask, _auto(), _said(final)], QUESTION)
    pq("mid-turn question, the turn ended with plain text: not brought back",
       [_owner("faca X"), _said(q1), _tool_use(), _tool_result(), _said("Pronto."), _auto(), _said(final)], None)
    pq("a tool result whose toolUseResult is a string with 'answers': question kept",
       [*ask, _auto(), _tool_use(), _tool_result(toolUseResult="Error: no \"answers\" found"), _said(final)],
       QUESTION)
    pq("an attachment of another type, no origin: question kept",
       [*ask, _auto(), _said("A done."), {"type": "attachment", "attachment": {"type": "hook_success"}},
        _said(final)], QUESTION)
    pq("an attachment with no attachment object: question kept",
       [*ask, _auto(), _said("A done."), {"type": "attachment"}, _said(final)], QUESTION)
    for kind in ("task-notification", "peer"):
        pq(f"origin.kind {kind}, no promptSource: automatic, question kept",
           [*ask, {"type": "user", "origin": {"kind": kind}, "message": {"content": "x"}}, _said(final)],
           QUESTION)
        pq(f"queued attachment of kind {kind}: automatic, question kept",
           [*ask, _auto(), _said("A done."), _queued(kind), _said(final)], QUESTION)
    pq("promptSource system with origin human is the owner: nothing pending",
       [*ask, {"type": "user", "origin": {"kind": "human"}, "promptSource": "system",
               "message": {"content": "x"}}, _said(final)], None)
    mixed = {"type": "user", "message": {"role": "user", "content": [
        {"type": "text", "text": "note"},
        {"type": "tool_result", "tool_use_id": "toolu_1", "content": "ok"}]}}
    pq("a row mixing text and tool_result blocks is a tool result: question kept",
       [*ask, _auto(), _said("A done."), mixed, _said(final)], QUESTION)
    pq("a 200000-deep '[' line in between cannot be read: nothing pending",
       [*ask, "[" * 200000, _auto(), _said(final)], None)
    pq("an invalid UTF-8 byte in the question's row: question still found",
       [*ask[:3], _said(q1), _auto(), _said(final)], QUESTION,
       raw=lambda d: d.replace(b"Feito.", b"\xff", 1))
    pq("a whitespace-only string text after the question does not disarm the walk",
       [*ask, {"type": "assistant", "message": {"role": "assistant", "content": "   \n "}},
        _auto(), _said(final)], QUESTION)
    # Corrupt transcripts (spec: "Decided without asking", the CS-10 entry on corrupt rows).
    # ADV-2: a row that parses but is malformed (`message` a string) met before the question
    # makes the walk give up: nothing pending, a notice lost, never a wrong one.
    odd_user = {"type": "user", "message": "not an object"}
    odd_asst = {"type": "assistant", "message": "not an object"}
    pq("control for the malformed rows: a well-formed tool result in the same place, question kept",
       [*ask, _tool_result(), _auto(), _said(final)], QUESTION)
    pq("a user row whose message is a string, between the question and the end: nothing pending",
       [*ask, odd_user, _auto(), _said(final)], None)
    pq("an assistant row whose message is a string, between the question and the end: nothing pending",
       [*ask, odd_asst, _auto(), _said(final)], None)
    pq("a user row whose message is a string, after the boundary: nothing pending",
       [*ask, _auto(), odd_user, _said(final)], None)
    pq("a user row whose message is a string, older than the question: the question is found first",
       [odd_user, *ask, _auto(), _said(final)], QUESTION)

    # ADV-3: an invalid UTF-8 byte outside a JSON string makes that line not parse. It may be
    # the owner's answer, so it ends the walk: a notice can be lost, an answered question is
    # never raised again.
    def corrupt(index):
        def f(data):
            lines = data.split(b"\n")
            lines[index] = b"\xff" + lines[index]
            return b"\n".join(lines)
        return f
    pq("control for the unparseable rows: the question row intact, question found",
       [*ask, _auto(), _said(final)], QUESTION, raw=corrupt(0))
    pq("an unparseable question row (a byte before the JSON): not found, nothing pending",
       [*ask, _auto(), _said(final)], None, raw=corrupt(3))
    pq("control: an owner answer after the question, readable: nothing pending",
       [*ask, _owner("sim"), _auto(), _said(final)], None)
    pq("an unparseable OWNER row after the question: the answered question is not raised",
       [*ask, _owner("sim"), _auto(), _said(final)], None, raw=corrupt(4))
    pq("control: a plain text that ended the previous turn, readable: nothing pending",
       [*ask, _said("Pronto."), _auto(), _said(final)], None)
    pq("an unparseable plain-text row that ended the previous turn: the old question is not raised",
       [*ask, _said("Pronto."), _auto(), _said(final)], None, raw=corrupt(4))
    blank = {"type": "assistant", "message": {"role": "assistant",
             "content": [{"type": "text", "text": "  "}, {"type": "text", "text": "\n"}]}}
    check("CS-10 last_assistant_text skips a last row whose text blocks are all blank",
          h.last_assistant_text([_said("real"), blank]) == "real",
          repr(h.last_assistant_text([_said("real"), blank])))
    check("CS-10 last_assistant_text: a blank string content is returned as is (own rule, control)",
          h.last_assistant_text([_said("real")]) == "real")

    # The cap is exact: a question line cut by the cap is lost even when it lies within
    # one BLOCK past it; the same file with the cap just past the line finds it.
    cutf = Path(tmp) / "cut.jsonl"
    tail = json.dumps(_tool_result(blob="x" * 100000)) + "\n" + json.dumps(_auto()) + "\n" + json.dumps(_said(final)) + "\n"
    qrow = json.dumps(_said(q1), ensure_ascii=False) + "\n"
    cutf.write_bytes((json.dumps(_tool_result(blob="y" * 3000)) + "\n").encode()
                     + qrow.encode() + tail.encode())
    span = len(qrow.encode()) + len(tail.encode())      # bytes from the question line's start to the end
    check("CS-10 cap test setup: the question lies within one block past a cap just short of it",
          -(-(span - 500) // h.BLOCK) * h.BLOCK >= span + 1 and span - 500 > h.BLOCK,
          f"span={span} block={h.BLOCK}")
    for cap, want, label in [(span - 500, None, "500 bytes short of the line's start"),
                             (span - 1, None, "1 byte short of the line's start"),
                             (span, None, "exactly the line (no newline before it in the window)"),
                             (span + 1, QUESTION, "the line plus the newline before it")]:
        h.TRANSCRIPT_CAP = cap
        got = h.pending_question(str(cutf))
        check(f"CS-10 cap {label}: " + ("question found" if want else "no question"),
              got == want, f"cap={cap} got={got!r}")
    h.TRANSCRIPT_CAP = 32 * 1024 * 1024


def test_registered():
    print("plugin.json registers the hook")
    stop = json.loads(PLUGIN.read_text())["hooks"]["Stop"]
    cmds = [h["command"] for g in stop for h in g["hooks"]]
    check("registered under Stop",
          'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/herdr-needs-you.py"' in cmds, str(cmds[-3:]))


def test_process_list_with_invalid_byte():
    """`watcher_pids` reads the command line of every process of the machine. A
    process of someone else with a byte that is not UTF-8 in its arguments (the
    full build of 2026-12-24 met a 0xe7) must not take this suite down."""
    print("a foreign process with a non-UTF-8 byte in its arguments")
    saved = {k: os.environ.get(k) for k in ("LC_ALL", "LANG")}
    # Under a UTF-8 locale `ps` prints the byte raw; under C it escapes it.
    os.environ["LC_ALL"] = os.environ["LANG"] = "en_US.UTF-8"
    proc = subprocess.Popen([sys.executable.encode(), b"-c",
                             b"import time; time.sleep(60)", b"caf\xe7"])
    try:
        raw = b""
        end = time.time() + 5
        while b"caf\xe7" not in raw and time.time() < end:
            time.sleep(0.1)
            raw = subprocess.run(["ps", "-axo", "pid=,command="],
                                 capture_output=True).stdout
        check("ps: the process list carries the raw byte", b"caf\xe7" in raw)
        try:
            pids, error = watcher_pids("ttys-none"), ""
        except UnicodeDecodeError as exc:
            pids, error = None, str(exc)
        check("ps: watcher_pids reads the list anyway", pids == [], error or repr(pids))
    finally:
        proc.kill()
        proc.wait()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


if __name__ == "__main__":
    # One write per line: under tests/run-all.sh stdout is a file (block-buffered) shared
    # with stderr, and a red full build of 2026-12-18 came back with exit 1 and no FAIL
    # line the runner could show.
    sys.stdout.reconfigure(line_buffering=True)
    test_registered()
    test_process_list_with_invalid_byte()
    if not HOOK.exists():
        check("hook file exists", False, str(HOOK))
    with tempfile.TemporaryDirectory() as d:
        for i, fn in enumerate([test_core, test_long_item, test_transcript,
                                test_never_done, test_no_question, test_report_heading, test_cs3, test_guards,
                                test_garbage, test_parsing, test_tty_walk,
                                test_hc_failures, test_window, test_detached,
                                test_hostile, test_cs4, test_cs5, test_last_line,
                                test_last_line_parsing, test_last_line_hostile,
                                test_last_line_limits, test_cs9, test_cs10]):
            sub = Path(d) / str(i)
            sub.mkdir()
            fn(sub)
    if FAILURES:
        # Starts with FAIL so the runner's summary (it keeps the lines that do) names them.
        print(f"\nFAIL  {len(FAILURES)} check(s) failed: {FAILURES}")
        sys.exit(1)
    print("\nall ok")
