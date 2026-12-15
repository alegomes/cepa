#!/usr/bin/env python3
"""In the real Herdr desktop app, the finished run stays in the Agents panel
(CS-6 of docs/spec/run-termina-em-done-no-herdr.md).

Why: herdr-core drops a terminal's status as soon as the program that wrote it leaves
the foreground, so a run that exits right after `state=done` reads `null` about 1 s
later. The other tests use a pseudo-terminal with `HC_TERMINAL_ID` faked; this one opens
a throwaway terminal in the owner's desktop app (`hc run --bg zsh`), types the run's
command in it and reads what the app itself says with `hc get <terminal> --json`.

It opens terminals in the owner's app, so it is NOT named test_*.py: tests/run-all.sh
only claims what matches that glob, and a test that does not run must not read as `ok`.
Running the file by hand is the opt-in:

    python3 tests/real_herdr_done_hold.py

With Herdr unreachable it FAILS (exit 1), never skips. It only ever touches the
terminal it created: that one is killed and removed in `finally`.
If someone focuses the throwaway terminal during the ~30 s, the app turns Done into
Idle and case A goes red.
"""

import json
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, fake_claude, CEPA_UNTIL  # noqa: E402
from test_cepa_until_run_branch import WORKS, VERIFY  # noqa: E402
from test_cepa_until_done_hold import build_queue, HOLD_LINE, SUMMARY, CLOSING  # noqa: E402

HARD_TIMEOUT = 120


def find_hc():
    """`hc` is a shell alias; the binary behind it is `herdr-core`."""
    for name in ("herdr-core", "hc"):
        found = shutil.which(name)
        if found:
            return found
    fallback = Path.home() / ".local" / "bin" / "herdr-core"
    return str(fallback) if fallback.exists() else None


HC = None


def hc(*args, timeout=30):
    """Runs `hc` and returns (exit code, stdout)."""
    p = subprocess.run([HC, *args], capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout


def hc_json(*args):
    code, out = hc(*args)
    try:
        return json.loads(out)
    except ValueError:
        return {"_unreadable": out[-300:], "_code": code}


def screen(t):
    return hc("read", t)[1]


def wait_for(t, needles, timeout=HARD_TIMEOUT):
    """Polls the terminal's screen until one of `needles` shows; returns it or None."""
    end = time.time() + timeout
    while time.time() < end:
        text = screen(t)
        for needle in needles:
            if needle in text:
                return needle
        time.sleep(1)
    return None


def write_launcher(tmp, extra_args):
    """A script that sets the run's environment (not HC_TERMINAL_ID: the app gives it)
    and runs `cepa-run`, writing its exit code to a file."""
    root, plan = build_queue(tmp)
    binv = fake_claude(tmp, WORKS)
    code_file = Path(tmp) / "exit-code.txt"
    argv = [sys.executable, str(CEPA_UNTIL), "q", "--repo", str(root), "--for", "2h",
            "--verify", VERIFY, "--no-analysis", *extra_args]
    lines = [
        "unset HERDR_ENV HERDR_PANE_ID HERDR_BIN_PATH",
        f"export PATH={shlex.quote(str(binv))}:\"$PATH\"",
        f"export FAKE_PLANO={shlex.quote(str(plan))}",
        f"export FAKE_CHAMADAS={shlex.quote(str(Path(tmp) / 'chamadas.jsonl'))}",
        f"export CEPA_WORKTREE_HOME={shlex.quote(str(Path(tmp) / 'worktrees'))}",
        "export CEPA_RUN_READER=off",
        " ".join(shlex.quote(a) for a in argv),
        f"echo $? > {shlex.quote(str(code_file))}",
    ]
    launcher = Path(tmp) / "launch.sh"
    launcher.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return launcher, code_file


def one_case(label, extra_args, anchors, want_state, want_title):
    with tempfile.TemporaryDirectory() as tmp:
        created = hc_json("run", "--bg", "--json", "--no-parent", "--no-notify",
                          "--cwd", tmp, "--name", f"cs6-{uuid.uuid4().hex[:8]}", "zsh")
        t = created.get("address")
        check(f"{label}: o Herdr abriu o terminal descartável", bool(t), repr(created))
        if not t:
            return
        try:
            launcher, code_file = write_launcher(tmp, extra_args)
            # The launcher does not set HC_TERMINAL_ID: the app's own shell provides it.
            hc("send", t, f"sh {shlex.quote(str(launcher))}")
            # The hold line when the production holds; otherwise the summary itself, so
            # a production without the hold fails the status check below, not a timeout.
            seen = wait_for(t, [HOLD_LINE, *anchors])
            check(f"{label}: a run chegou ao fim (linha da espera ou resumo na tela)",
                  seen is not None, repr(screen(t)[-600:]))
            time.sleep(10)
            info = hc_json("get", t, "--json")
            status = info.get("status")
            print(f"  [{label}] status lido do app: {json.dumps(status)}; "
                  f"title: {json.dumps(info.get('title'))}")
            state = status.get("state") if isinstance(status, dict) else None
            check(f"{label}: 10 s depois do resumo o status é {want_state}",
                  state == want_state, repr(status))
            if isinstance(status, dict):
                check(f"{label}: o app do status é cepa-until",
                      status.get("app") == "cepa-until", repr(status))
            # The title is a field of the terminal, beside `status`, not inside it.
            check(f"{label}: o título do terminal é `{want_title}`",
                  info.get("title") == want_title, repr(info.get("title")))
            check(f"{label}: a linha da espera está na tela", HOLD_LINE in screen(t),
                  repr(screen(t)[-400:]))
            check(f"{label}: a run ainda não escreveu o código de saída",
                  not code_file.exists(), code_file.read_text() if code_file.exists()
                  else "")

            hc("keys", t, "enter")
            end = time.time() + 8
            while time.time() < end:
                info = hc_json("get", t, "--json")
                if (info.get("status") is None
                        and (info.get("foreground") or {}).get("name") == "zsh"
                        and code_file.exists() and code_file.read_text().strip()):
                    break
                time.sleep(0.5)
            check(f"{label}: depois do Enter o status é null", info.get("status") is None,
                  repr(info.get("status")))
            code = code_file.read_text().strip() if code_file.exists() else None
            check(f"{label}: depois do Enter a run sai com código 0", code == "0",
                  repr(code))
            fg = (info.get("foreground") or {}).get("name")
            check(f"{label}: depois do Enter o shell volta ao primeiro plano", fg == "zsh",
                  repr(info.get("foreground")))
        finally:
            hc("kill", t)
            hc("rm", t)


def test_a_run_with_nothing_for_the_owner_stays_in_done():
    one_case("A nada para o dono", ["--auto-land"], [SUMMARY], "done", "q: finished")


def test_a_run_with_a_branch_to_land_stays_in_needs_you():
    one_case("B branch esperando", ["--no-auto-land"], [CLOSING], "blocked",
             "q: finished, waiting for you")


if __name__ == "__main__":
    HC = find_hc()
    if not HC or hc("ls")[0] != 0:
        print("FAIL: Herdr is not reachable "
              f"(herdr-core: {HC!r})")
        sys.exit(1)
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print(f"{len(FAILURES)} failure(s)" if FAILURES else "all ok")
    sys.exit(1 if FAILURES else 0)
