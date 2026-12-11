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
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, build_repo, ledger_of,
    run_until)
from test_cepa_until_run_branch import WORKS, VERIFY, plan_of  # noqa: E402
from test_cepa_until_land import land, state, with_origin  # noqa: E402

# The session call only records its arguments: it must not run an item (the
# shared fake already leaves on it; kept so this file does not lean on that).
SESSION_EXITS = ("if any('/common:run-close' in a for a in ARGS):\n"
                 "    sys.exit(0)\n")


def _run(tmp, body, *extra):
    root = build_repo(tmp, [item("a1"), item("a2")])
    binv = fake_claude(tmp, SESSION_EXITS + body)
    run_until(root, binv, plan_of(root),
              ["--for", "2h", "--verify", VERIFY, "--no-analysis", *extra])
    start = [e for e in ledger_of(root) if e.get("evento") == "run_start"]
    return root, binv, start[0]["branch"].split("/", 1)[1]


def _close(root, binv, target, *extra, sub="close", path=None):
    env = dict(os.environ)
    env["PATH"] = path or f"{binv}:{env['PATH']}"
    env["FAKE_PLANO"] = str(plan_of(root))
    env["FAKE_CHAMADAS"] = str(Path(root).parent / "chamadas.jsonl")
    env["CEPA_WORKTREE_HOME"] = str(Path(root).parent / "worktrees")
    calls = Path(root).parent / "chamadas.jsonl"
    if calls.exists():
        calls.unlink()  # only the calls `close` makes
    p = subprocess.run([sys.executable, str(CEPA_UNTIL), sub, target,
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


def test_close_of_an_auto_land_run_does_not_deny_land():
    """CS-5: `auto_land: true` in the run state (the run was started with
    `--auto-land`) lets the closing session run `cepa run land`; `git push`
    stays denied. A state without the field still denies both."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        d = root / ".claude" / "programs" / "fila" / "until"
        path = d / f"{run_id}.estado.json"
        st = json.loads(path.read_text())
        st["auto_land"] = True
        path.write_text(json.dumps(st, ensure_ascii=False))
        p, made = _close(root, binv, f"fila/{run_id}")
        out = p.stdout + p.stderr
        sess = _session(made)
        check("CS-5 close: a sessão abre", len(sess) == 1, f"{made} {out[-800:]}")
        if not sess:
            return
        args = sess[0]
        check("CS-5 close: ...negando git push", "Bash(git push:*)" in args,
              str(args))
        check("CS-5 close: ...sem negar cepa run land",
              "Bash(cepa run land:*)" not in args, str(args))
        st["auto_land"] = False
        path.write_text(json.dumps(st, ensure_ascii=False))
        p, made = _close(root, binv, f"fila/{run_id}")
        sess = _session(made)
        check("CS-5 close: com auto_land falso, nega cepa run land",
              bool(sess) and "Bash(cepa run land:*)" in sess[0], str(made))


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
    own = [l for l in p.stdout.splitlines()
           if l.strip().startswith("close ") and "closing session" in l]
    check("CS-3 ajuda: cepa run --help tem a linha do subcomando close",
          len(own) == 1, p.stdout[-1500:])


def _landed(tmp, body=WORKS, run_args=("--auto-land",), land_by_hand=False):
    """A run of a1 and a2 that ends `aterrissado`: by itself (`--auto-land`) or,
    with a stuck item (the run waits for the owner), by `land --yes`."""
    root = build_repo(tmp, [item("a1"), item("a2")])
    with_origin(root)
    binv = fake_claude(tmp, SESSION_EXITS + body)
    run_until(root, binv, plan_of(root),
              ["--for", "2h", "--verify", VERIFY, "--no-analysis", *run_args])
    if land_by_hand:
        land(root, state(root).get("run"), "--yes")
    st = state(root)
    check("CS-3 cenário: o run termina aterrissado",
          st.get("estado") == "aterrissado", str(st.get("estado")))
    return root, binv, st


def _rewrite_state(root, **fields):
    d = root / ".claude" / "programs" / "fila" / "until"
    path = sorted(d.glob("*.estado.json"))[-1]
    st = json.loads(path.read_text())
    st.update(fields)
    path.write_text(json.dumps(st, ensure_ascii=False))


def test_landed_run_with_only_an_item_left_with_the_owner_opens_the_session():
    """Nothing open in the queue, but the run's record left an item with the
    owner: that alone keeps the run pending."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp)
        _rewrite_state(root, fica_com_voce=[{"id": "a2", "texto": "validar à mão"}])
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        check("CS-3 só fica-com-você: a sessão abre", len(_session(made)) == 1,
              f"{made} {(p.stdout + p.stderr)[-800:]}")


def test_landed_run_with_only_an_item_open_in_the_queue_opens_the_session():
    """Nothing left with the owner in the run's record, but an item of the run
    is still stuck in the queue today: that alone keeps the run pending."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp, STUCK, run_args=(), land_by_hand=True)
        _rewrite_state(root, fica_com_voce=[])
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        check("CS-3 só item aberto na fila: a sessão abre", len(_session(made)) == 1,
              f"{made} {(p.stdout + p.stderr)[-800:]}")


def test_landed_run_whose_stuck_item_was_resolved_after_it_has_nothing_pending():
    """The queue's state today counts, not the run's at its end: once the stuck
    item is done, the landed run has nothing pending."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp, STUCK, run_args=(), land_by_hand=True)
        _rewrite_state(root, fica_com_voce=[])
        plan = yaml.safe_load(plan_of(root).read_text())
        for it in plan["items"]:
            it["status"] = "done"
            it["evidence"] = "resolvido depois do run"
        plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        out = p.stdout + p.stderr
        check("CS-3 travado resolvido depois: sai 0", p.returncode == 0, out[-800:])
        check("CS-3 travado resolvido depois: não abre sessão", not _session(made),
              f"{made} {out[-800:]}")


def test_unreadable_queue_counts_as_pending():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp)
        plan_of(root).write_text("items: [unclosed\n")
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        out = p.stdout + p.stderr
        check("CS-3 fila ilegível: a sessão abre", len(_session(made)) == 1,
              f"{made} {out[-800:]}")
        check("CS-3 fila ilegível: ...e diz que não leu a fila",
              "could not read the queue" in out, out[-800:])


def test_session_opens_in_the_run_worktree():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        tree = state(root).get("arvore")
        # A `claude` of its own, ahead on the PATH, that writes where it opened.
        cwd = Path(tmp) / "cwd.txt"
        where = Path(tmp) / "where"
        where.mkdir()
        (where / "claude").write_text(
            f"#!/bin/sh\npwd -P > '{cwd}'\n", encoding="utf-8")
        (where / "claude").chmod(0o755)
        p, made = _close(root, binv, f"fila/{run_id}",
                         path=f"{where}:{os.environ['PATH']}")
        got = cwd.read_text().strip() if cwd.exists() else None
        check("CS-3 árvore: o cenário tem a árvore do run",
              bool(tree) and Path(tree).exists(), str(tree))
        check("CS-3 árvore: a sessão abre na árvore do run",
              got is not None and Path(got).resolve() == Path(tree).resolve(),
              f"cwd={got} tree={tree} {(p.stdout + p.stderr)[-500:]}")


def test_portuguese_aliases_still_work():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        p, made = _close(root, binv, f"fila/{run_id}", "--com-permissoes",
                         sub="fechar")
        sess = _session(made)
        check("CS-3 apelido: `fechar` abre a sessão", len(sess) == 1,
              f"{made} {(p.stdout + p.stderr)[-800:]}")
        check("CS-3 apelido: `--com-permissoes` vale como --with-permissions",
              bool(sess) and "--dangerously-skip-permissions" not in sess[0],
              str(sess))


def test_close_without_claude_on_the_path_exits_1():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, STUCK)
        only = Path(tmp) / "only-git"
        only.mkdir()
        os.symlink(shutil.which("git"), only / "git")
        p, made = _close(root, binv, f"fila/{run_id}", path=f"{only}:/bin")
        out = p.stdout + p.stderr
        check("CS-3 sem claude: sai 1", p.returncode == 1, out[-800:])
        check("CS-3 sem claude: diz que não abriu", "did not launch" in out,
              out[-800:])


def _set_items(root, change):
    plan = yaml.safe_load(plan_of(root).read_text())
    change(plan["items"])
    plan_of(root).write_text(yaml.safe_dump(plan, allow_unicode=True))


def test_stuck_item_of_another_run_does_not_keep_a_landed_run_pending():
    """Only the run's own items count: a stuck item the run never touched is the
    queue's business, not this run's closing."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp)
        _set_items(root, lambda items: items.append(
            dict(item("z9", status="blocked"), evidence="travado por outro run")))
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        out = p.stdout + p.stderr
        check("CS-3 travado de outro run: sai 0", p.returncode == 0, out[-800:])
        check("CS-3 travado de outro run: não abre sessão", not _session(made),
              f"{made} {out[-800:]}")


def test_run_waiting_to_land_with_nothing_else_opens_the_session():
    """Every item delivered, nothing left with the owner, but the branch is not
    landed yet: the merge itself is what the session is for."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, WORKS)
        st = state(root)
        check("CS-3 esperando-dono limpo: cenário sem fica-com-você",
              st.get("estado") == "esperando-dono" and not st.get("fica_com_voce"),
              str({k: st.get(k) for k in ("estado", "fica_com_voce")}))
        p, made = _close(root, binv, f"fila/{run_id}")
        out = p.stdout + p.stderr
        check("CS-3 esperando-dono limpo: a sessão abre", len(_session(made)) == 1,
              f"{made} {out[-800:]}")
        check("CS-3 esperando-dono limpo: ...dizendo o estado do run",
              "esperando-dono" in out, out[-800:])


def test_delivered_item_with_a_leftover_task_keeps_a_landed_run_pending():
    """A delivered item that still carries a task only the owner does (validate
    by hand) is pending, though it is `done` in the queue."""
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, st = _landed(tmp)

        def leftover(items):
            for it in items:
                if it["id"] == "a1":
                    it["human_pending"] = "validar a tela à mão"
        _set_items(root, leftover)
        p, made = _close(root, binv, f"fila/{st.get('run')}")
        out = p.stdout + p.stderr
        check("CS-3 resíduo de entregue: a sessão abre", len(_session(made)) == 1,
              f"{made} {out[-800:]}")
        check("CS-3 resíduo de entregue: ...nomeando o item", "a1" in out,
              out[-800:])


def test_unreadable_run_state_exits_2_naming_the_run():
    with tempfile.TemporaryDirectory() as tmp:
        root, binv, run_id = _run(tmp, WORKS)
        d = root / ".claude" / "programs" / "fila" / "until"
        (d / f"{run_id}.estado.json").write_text("{not json")
        p, made = _close(root, binv, f"fila/{run_id}")
        out = p.stdout + p.stderr
        check("CS-3 estado ilegível: sai 2", p.returncode == 2, out[-800:])
        check("CS-3 estado ilegível: cita o run", f"fila/{run_id}" in out,
              out[-800:])
        check("CS-3 estado ilegível: não abre sessão", not _session(made), str(made))

if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
