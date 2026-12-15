#!/usr/bin/env python3
"""The end of a run on a terminal opens the closing session (CS-1 of
docs/spec/fechamento-do-run-por-sessao.md).

A run that ends with a terminal (stdin and stdout are a tty) calls `claude`
interactively, without `-p`, with `/common:run-close <queue>/<run>` and with the
two denials that keep the session away from `main`: `Bash(git push:*)` and
`Bash(cepa run land:*)`. Without a terminal (nohup, a pipe) nobody is there to
talk to, and the run does not open it.

`claude` is a fake on the PATH that records its arguments, as in the rest of
the suite. Whether `--disallowedTools` holds under `--dangerously-skip-permissions`
was checked once with a real `claude` (evidence of the queue item CS-1); this
file proves the call, not the CLI.
"""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, build_repo, ledger_of,
    run_until)
from test_cepa_until_run_branch import WORKS, plan_of  # noqa: E402
from test_cepa_until_decide import on_tty  # noqa: E402

# The session call must not run the item body: the fake only records it.
BODY = ("if any('/common:run-close' in a for a in ARGS):\n"
        "    sys.exit(0)\n" + WORKS)


def _env(root, binv):
    env = dict(os.environ)
    # These runs are not about Herdr. Run from a Herdr terminal (the supervisor of a
    # `cepa run` is one), the inherited `HC_TERMINAL_ID` would make the run hold for
    # Enter and print the hold line last (run-termina-em-done-no-herdr CS-3), so the
    # last-line checks would depend on where the suite was started.
    for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH", "HC_TERMINAL_ID"):
        env.pop(k, None)
    env["PATH"] = f"{binv}:{env['PATH']}"
    env["FAKE_PLANO"] = str(plan_of(root))
    env["FAKE_CHAMADAS"] = str(Path(root).parent / "chamadas.jsonl")
    env["CEPA_RUN_READER"] = "off"
    env["CEPA_WORKTREE_HOME"] = str(Path(root).parent / "worktrees")
    return env


def _calls(root):
    f = Path(root).parent / "chamadas.jsonl"
    return ([json.loads(l) for l in f.read_text().splitlines() if l.strip()]
            if f.exists() else [])


def _session_calls(calls):
    return [c for c in calls if any("/common:run-close" in a for a in c)]


def _denied(args):
    """The tools after `--disallowedTools` (the flag takes a list)."""
    if "--disallowedTools" not in args:
        return []
    out = []
    for a in args[args.index("--disallowedTools") + 1:]:
        if a.startswith("--"):
            break
        out += [x.strip() for x in a.replace(",", " ").split(" ")
                if x.strip()] if "(" not in a else [a]
    return out


def test_run_on_a_terminal_opens_the_closing_session_with_both_denials():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, BODY)
        cmd = [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
               "--for", "2h", "--no-verify", "--no-analysis", "--no-pre-read",
               "--no-auto-land"]
        rc, out = on_tty(cmd, str(root), env=_env(root, binv), timeout=180)
        start = [e for e in ledger_of(root) if e["evento"] == "run_start"]
        run_id = start[0]["run"] if start and "run" in start[0] else None
        if run_id is None:
            run_id = sorted((root / ".claude" / "programs" / "fila" / "until")
                            .glob("*.jsonl"))[-1].stem
        sess = _session_calls(_calls(root))
        check("CS-1: o fim do run no terminal chama o claude da sessão uma vez",
              len(sess) == 1, f"rc={rc} calls={_calls(root)} out={out[-1500:]}")
        if not sess:
            return
        args = sess[0]
        check("CS-1: ...sem -p (interativo)", "-p" not in args and "--print" not in args,
              str(args))
        check("CS-1: ...com /common:run-close <fila>/<run>",
              f"/common:run-close fila/{run_id}" in args, f"{run_id} {args}")
        denied = _denied(args)
        check("CS-1: ...negando git push", "Bash(git push:*)" in denied, str(args))
        check("CS-1: ...negando cepa run land", "Bash(cepa run land:*)" in denied,
              str(args))
        check("CS-1: ...no modo de permissão do run (skip por padrão)",
              "--dangerously-skip-permissions" in args, str(args))
        check("CS-1: o run sai 0", rc == 0, f"{rc} {out[-800:]}")


def test_run_with_permissions_opens_the_session_without_skipping_them():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, BODY)
        cmd = [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
               "--for", "2h", "--no-verify", "--no-analysis", "--no-pre-read",
               "--no-auto-land", "--with-permissions"]
        on_tty(cmd, str(root), env=_env(root, binv), timeout=180)
        sess = _session_calls(_calls(root))
        check("CS-1 permissões: a sessão abre", len(sess) == 1, str(_calls(root)))
        check("CS-1 permissões: ...sem --dangerously-skip-permissions",
              bool(sess) and "--dangerously-skip-permissions" not in sess[0],
              str(sess))


def test_run_without_a_terminal_does_not_open_the_session():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, BODY)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"])
        check("CS-1 sem terminal: nenhuma chamada da sessão",
              not _session_calls(calls), str(calls))
        check("CS-1 sem terminal: o run sai 0", p.returncode == 0,
              (p.stdout + p.stderr)[-800:])


def test_run_with_auto_land_opens_the_session_without_the_land_denial():
    """CS-5: a run started with `--auto-land` was pre-authorized to take its
    branch to the destination, so its closing session may run `cepa run land`;
    `git push` stays denied."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, BODY)
        cmd = [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
               "--for", "2h", "--no-verify", "--no-analysis", "--no-pre-read",
               "--auto-land"]
        rc, out = on_tty(cmd, str(root), env=_env(root, binv), timeout=180)
        sess = _session_calls(_calls(root))
        check("CS-5: o run com --auto-land abre a sessão uma vez",
              len(sess) == 1, f"rc={rc} calls={_calls(root)} out={out[-1500:]}")
        if not sess:
            return
        denied = _denied(sess[0])
        check("CS-5: ...negando git push", "Bash(git push:*)" in denied,
              str(sess[0]))
        check("CS-5: ...sem negar cepa run land",
              "Bash(cepa run land:*)" not in denied, str(sess[0]))
        check("CS-5: ...e o aviso não diz que cepa run land está negado",
              "cepa run land are denied" not in out, out[-1200:])


# CS-4: the fake's item call hits the weekly cap (the session call still only
# records itself and leaves).
WEEKLY_TEXT = "You've hit your weekly limit · resets Nov 30, 4pm"
WEEKLY_BODY = ("if any('/common:run-close' in a for a in ARGS):\n"
               "    sys.exit(0)\n"
               f"print({WEEKLY_TEXT!r})\nsys.exit(1)\n")


def _last_line(out):
    """The last non-blank line the run printed, without the terminal's colors."""
    import re
    # Terminal escapes are not output the owner reads: colors (CSI) and the
    # title/status sequences (OSC, ended by BEL or ESC \\).
    plain = re.sub(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)", "", out)
    plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", plain).replace("\r", "")
    lines = [l.strip() for l in plain.split("\n") if l.strip()]
    return lines[-1] if lines else ""


def test_run_ending_on_the_weekly_cap_does_not_open_the_session():
    """CS-4: with the weekly cap hit the session would have nothing to work
    with; on a terminal the run does not open it and its last line is the
    command that opens it once the cap resets."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, WEEKLY_BODY)
        cmd = [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
               "--to-the-end", "--no-verify", "--no-pre-read", "--no-auto-land"]
        rc, out = on_tty(cmd, str(root), env=_env(root, binv), timeout=180)
        ends = [e for e in ledger_of(root) if e["evento"] == "run_end"]
        check("CS-4: o run termina por limite-semanal",
              len(ends) == 1 and ends[0].get("motivo") == "limite-semanal",
              f"{ends} {out[-1500:]}")
        run_id = sorted((root / ".claude" / "programs" / "fila" / "until")
                        .glob("*.jsonl"))[-1].stem
        check("CS-4: o claude da sessão não é chamado",
              not _session_calls(_calls(root)), str(_calls(root)))
        last = _last_line(out)
        check("CS-4: a saída termina com cepa run close <fila>/<run>",
              last.endswith(f"cepa run close fila/{run_id}"),
              f"last={last!r} out={out[-1200:]}")
        check("CS-4: ...e não diz que a sessão está abrindo",
              "opening now" not in out and "closing session: opening" not in out,
              out[-1200:])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
