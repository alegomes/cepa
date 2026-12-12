#!/usr/bin/env python3
"""The `herdr-needs-you.py` Stop hook puts a session that ends its turn with a
pending question under "Needs you" in the Herdr desktop app
(docs/spec/pergunta-do-cepa-aparece-no-herdr.md, CS-1).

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
import json
import os
import pty
import re
import select
import subprocess
import sys
import tempfile
import termios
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
n = len(open(d + "/calls.log").read().splitlines())
mode = os.environ.get("FAKE_MODE", "working")
done_after = int(mode.split(":")[1]) if mode.startswith("done_after:") else None
state = "done" if done_after is not None and n > done_after else "working"
if state == "done" and not os.path.exists(d + "/done_at"):
    open(d + "/done_at", "w").write(repr(time.time()))
print('{"id": "t99", "status": {"state": "%s", "app": "claude-code"}}' % state)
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


def run_case(tmp, payload, *, mode="working", wait=1.5, env_extra=None,
             drop=(), stop_after_osc=False, raw_stdin=None):
    """Run the hook under a shell with a pty as controlling terminal."""
    tmp = Path(tmp)
    fake = tmp / "bin"
    fake.mkdir(exist_ok=True)
    hc = fake / "herdr-core"
    hc.write_text(FAKE_HC)
    hc.chmod(0o755)
    for f in ("calls.log", "done_at", "stdout", "rc"):
        (tmp / f).unlink(missing_ok=True)
    (tmp / "calls.log").write_text("")
    stdin = tmp / "stdin"
    stdin.write_text(raw_stdin if raw_stdin is not None else json.dumps(payload))
    env = {"PATH": f"{fake}:{Path(sys.executable).parent}:/usr/bin:/bin:/usr/sbin:/sbin",
           "HOME": str(tmp), "HC_TERMINAL_ID": "t99", "FAKE_DIR": str(tmp),
           "FAKE_MODE": mode, "LANG": "en_US.UTF-8"}
    env.update(env_extra or {})
    for k in drop:
        env.pop(k, None)
    script = (f'python3 "{HOOK}" < "{stdin}" > "{tmp}/stdout"; '
              f'echo $? > "{tmp}/rc"; exec sleep 60')
    # The shell stays alive (`sleep`) until the case is over, like the Claude Code
    # process that owns the terminal: macOS hangs the terminal up when its session
    # leader exits, and the detached watcher still has to write to it.
    master, slave = pty.openpty()
    proc = subprocess.Popen(
        ["/bin/sh", "-c", script], env=env, stdin=slave, stdout=slave, stderr=slave,
        start_new_session=True,
        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
    try:
        data, first = read_until(master, wait, stop_after_osc)
    finally:
        proc.kill()
        proc.wait(timeout=10)
        os.close(master)
        os.close(slave)
    rc = (tmp / "rc").read_text().strip() if (tmp / "rc").exists() else None
    out = (tmp / "stdout").read_text() if (tmp / "stdout").exists() else None
    done_at = (float((tmp / "done_at").read_text())
               if (tmp / "done_at").exists() else None)
    return {"data": data, "first": first, "rc": rc, "stdout": out,
            "calls": (tmp / "calls.log").read_text(), "done_at": done_at}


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


def test_registered():
    print("plugin.json registers the hook")
    stop = json.loads(PLUGIN.read_text())["hooks"]["Stop"]
    cmds = [h["command"] for g in stop for h in g["hooks"]]
    check("registered under Stop",
          'python3 "${CLAUDE_PLUGIN_ROOT}/hooks/herdr-needs-you.py"' in cmds, str(cmds[-3:]))


if __name__ == "__main__":
    test_registered()
    if not HOOK.exists():
        check("hook file exists", False, str(HOOK))
    with tempfile.TemporaryDirectory() as d:
        for i, fn in enumerate([test_core, test_long_item, test_transcript,
                                test_never_done, test_no_question, test_guards,
                                test_garbage]):
            sub = Path(d) / str(i)
            sub.mkdir()
            fn(sub)
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILED: {FAILURES}")
        sys.exit(1)
    print("\nall ok")
