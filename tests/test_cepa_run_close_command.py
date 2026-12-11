#!/usr/bin/env python3
"""`cepa run close <queue>/<run>` (CS-3 of docs/spec/fechamento-do-run-por-sessao.md).

The subcommand opens the same closing session the end of a run opens on a
terminal (CS-1): an interactive `claude "/common:run-close <queue>/<run>"` with
the denials of `git push` and `cepa run land`. It is how the owner reopens the
session, and how a run that ended without a terminal (or an old run) gets one.

Three cases, each with a real run of the fake `claude`:
- a run that left a stuck item: `close` calls `claude` with the skill;
- a run that does not exist: exit 2, naming the run, and no `claude`;
- a run already landed with nothing pending: exit 0, saying there is nothing
  pending, and no `claude`.
"""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, build_repo, ledger_of,
    run_until)
from test_cepa_until_run_branch import WORKS, VERIFY, plan_of  # noqa: E402
from test_cepa_until_land import land, state, with_origin  # noqa: E402

# The session call only records its arguments: it must not run an item.
SESSION_EXITS = ("if any('/common:run-close' in a for a in ARGS):\n"
                 "    sys.exit(0)\n")


def _run(tmp, body, *extra):
    root = build_repo(tmp, [item("a1"), item("a2")])
    binv = fake_claude(tmp, SESSION_EXITS + body)
    run_until(root, binv, plan_of(root),
              ["--for", "2h", "--verify", VERIFY, "--no-analysis", *extra])
    start = [e for e in ledger_of(root) if e.get("evento") == "run_start"]
    return root, binv, start[0]["branch"].split("/", 1)[1]


def _close(root, binv, target, *extra):
    env = dict(os.environ)
    env["PATH"] = f"{binv}:{env['PATH']}"
    env["FAKE_PLANO"] = str(plan_of(root))
    env["FAKE_CHAMADAS"] = str(Path(root).parent / "chamadas.jsonl")
    env["CEPA_WORKTREE_HOME"] = str(Path(root).parent / "worktrees")
    calls = Path(root).parent / "chamadas.jsonl"
    if calls.exists():
        calls.unlink()  # only the calls `close` makes
    p = subprocess.run([sys.executable, str(CEPA_UNTIL), "close", target,
                        "--repo", str(root), *extra],
                       capture_output=True, text=True, env=env, timeout=120)
    made = ([json.loads(l) for l in calls.read_text().splitlines() if l.strip()]
            if calls.exists() else [])
    return p, made


def _session(made):
    return [c for c in made if any("/common:run-close" in a for a in c)]


STUCK = WORKS.replace(
    "marca(ident, status='done', evidence='ok')\n",
    "if ident == 'a2':\n"
    "    marca(ident, status='blocked', evidence='a API de fora caiu')\n"
    "else:\n"
    "    marca(ident, status='done', evidence='ok')\n")


def test_close_of_a_run_with_a_stuck_item_opens_the_session():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        p, made = _close(root, binv, f"fila/{run_id}")
        out = p.stdout + p.stderr
        sess = _session(made)
        check("CS-3 travado: close chama o claude da sessão uma vez",
              len(sess) == 1, f"rc={p.returncode} calls={made} out={out[-1200:]}")
        if not sess:
            return
        args = sess[0]
        check("CS-3 travado: ...com /common:run-close fila/<run>",
              f"/common:run-close fila/{run_id}" in args, str(args))
        check("CS-3 travado: ...sem -p (interativo)",
              "-p" not in args and "--print" not in args, str(args))
        check("CS-3 travado: ...negando git push e cepa run land",
              "Bash(git push:*)" in args and "Bash(cepa run land:*)" in args,
              str(args))
        check("CS-3 travado: ...no modo de permissão padrão (skip)",
              "--dangerously-skip-permissions" in args, str(args))
        check("CS-3 travado: close sai 0", p.returncode == 0, out[-800:])


def test_close_with_permissions_does_not_skip_them():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        p, made = _close(root, binv, f"fila/{run_id}", "--with-permissions")
        sess = _session(made)
        check("CS-3 permissões: a sessão abre", len(sess) == 1,
              f"{made} {(p.stdout + p.stderr)[-800:]}")
        check("CS-3 permissões: ...sem --dangerously-skip-permissions",
              bool(sess) and "--dangerously-skip-permissions" not in sess[0],
              str(sess))


def test_close_of_a_missing_run_exits_2_naming_it():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, _ = _run(tmp, WORKS)
        p, made = _close(root, binv, "fila/1999-01-01-0000")
        out = p.stdout + p.stderr
        check("CS-3 inexistente: sai 2", p.returncode == 2, out[-800:])
        check("CS-3 inexistente: a mensagem cita o run",
              "fila/1999-01-01-0000" in out, out[-800:])
        check("CS-3 inexistente: não chama o claude", not _session(made), str(made))


def test_close_of_a_target_without_slash_exits_2():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, _ = _run(tmp, WORKS)
        p, made = _close(root, binv, "fila")
        check("CS-3 alvo sem /: sai 2", p.returncode == 2,
              (p.stdout + p.stderr)[-800:])
        check("CS-3 alvo sem /: não chama o claude", not _session(made), str(made))


def test_close_of_a_landed_run_with_nothing_pending_exits_0_without_session():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        with_origin(root)
        binv = fake_claude(tmp, SESSION_EXITS + WORKS)
        run_until(root, binv, plan_of(root),
                  ["--for", "2h", "--verify", VERIFY, "--no-analysis",
                   "--auto-land"])
        st = state(root)
        check("CS-3 aterrissado: o cenário termina aterrissado",
              st.get("estado") == "aterrissado",
              json.dumps(st, ensure_ascii=False)[:600])
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        out = p.stdout + p.stderr
        check("CS-3 aterrissado: sai 0", p.returncode == 0, out[-800:])
        check("CS-3 aterrissado: diz que não há pendência",
              "nothing pending" in out.lower(), out[-800:])
        check("CS-3 aterrissado: não chama o claude", not _session(made), str(made))


def test_close_of_a_landed_run_whose_item_is_still_stuck_opens_the_session():
    """Landed is not enough: an item of the run still stuck in the queue is
    pending, and the session is where the owner resolves it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        with_origin(root)
        binv = fake_claude(tmp, SESSION_EXITS + STUCK)
        run_until(root, binv, plan_of(root),
                  ["--for", "2h", "--verify", VERIFY, "--no-analysis"])
        # A stuck item keeps the run waiting for the owner; the owner lands it.
        land(root, state(root).get("run"), "--yes")
        st = state(root)
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        check("CS-3 aterrissado com travado: o cenário termina aterrissado",
              st.get("estado") == "aterrissado", str(st.get("estado")))
        check("CS-3 aterrissado com travado: a sessão abre", len(_session(made)) == 1,
              f"{made} {(p.stdout + p.stderr)[-800:]}")


def test_close_is_listed_in_the_help():
    p = subprocess.run([sys.executable, str(CEPA_UNTIL), "--help"],
                       capture_output=True, text=True, timeout=30)
    check("CS-3 ajuda: cepa run --help lista o subcomando close",
          "close " in p.stdout and "closing session" in p.stdout, p.stdout[-1500:])


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
