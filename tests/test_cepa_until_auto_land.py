#!/usr/bin/env python3
"""cepa-until --auto-land — CS-1 of docs/spec/fim-do-until-sem-espera.md.

A clean run (the clone's branch did not move since the start, the last full build
of the run branch is green, nothing stuck or waiting on the owner) launched with
`--auto-land` does by itself what `cepa-run land --yes` does: merge, full build,
push, return point recorded, and the state ends `aterrissado`.

Every case runs a real `cepa-until` against a fake repo with a fake `claude`.
"""

import contextlib
import io
import json
import re
import subprocess
import sys
import tempfile
from datetime import timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until)
from test_cepa_until_run_branch import WORKS, VERIFY, git, plan_of  # noqa: E402
from test_cepa_until_land import state, with_origin  # noqa: E402


def night(root, *extra):
    binv = fake_claude(root.parent, WORKS)
    p, _ = run_until(root, binv, plan_of(root),
                     ["--for", "2h", "--verify", VERIFY, "--no-analysis", *extra])
    start = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]
    return p, start


def test_clean_run_with_auto_land_merges_by_itself():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        remote = with_origin(root)
        before = git(root, "rev-parse", "HEAD")
        p, start = night(root, "--auto-land")
        out = p.stdout + p.stderr
        check("a flag existe (o argparse não sai com 2)", p.returncode != 2, out)
        log = git(root, "log", "--format=%s", "HEAD").splitlines()
        check("o commit do item está na main do clone", "a1" in log, str(log))
        check("...e o ponto de partida da main é ancestral (merge, não reescrita)",
              subprocess.run(["git", "merge-base", "--is-ancestor", before, "HEAD"],
                             cwd=str(root)).returncode == 0)
        pushed = subprocess.run(["git", "--git-dir", str(remote), "log",
                                 "--format=%s", "HEAD"], capture_output=True,
                                text=True).stdout.splitlines()
        check("o push levou o commit do item ao origin", "a1" in pushed,
              str(pushed))
        st = state(root)
        check("o estado termina aterrissado", st.get("estado") == "aterrissado",
              json.dumps(st, ensure_ascii=False)[:600])
        check("...com o ponto de retorno gravado",
              (st.get("aterrissagem") or {}).get("retorno") == before, str(st))
        check("...e auto_land true no estado", st.get("auto_land") is True, str(st))
        check("a branch da run some", not git(root, "branch", "--list",
                                              start["branch"]), out)
        check("o fim não pergunta Land now?", "Land now?" not in out, out)


def test_without_the_flag_nothing_lands_and_state_says_false():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        before = git(root, "rev-parse", "HEAD")
        p, start = night(root)
        st = state(root)
        check("sem a flag a run não faz o merge",
              st.get("estado") == "esperando-dono", str(st))
        check("...o estado grava auto_land false", st.get("auto_land") is False,
              str(st))
        check("...e a branch da run continua", git(root, "branch", "--list",
                                                    start["branch"]))
        # The run records commit lands on main by itself; the item's code does not.
        check("...o código do item não está na main",
              "a1" not in git(root, "log", "--format=%s", "HEAD").splitlines(),
              git(root, "log", "--format=%s", f"{before}..HEAD"))


def test_main_moved_during_the_run_is_not_clean():
    """No fast-forward: the clone's branch moved after the run started. Simulated by
    a fake `claude` that commits on the clone while it works on the item."""
    body = (WORKS + "\nimport subprocess as _sp\n"
            "_r = os.environ['FAKE_CLONE']\n"
            "open(os.path.join(_r, 'andou.txt'), 'w').write('x')\n"
            "_sp.run(['git', 'add', 'andou.txt'], cwd=_r)\n"
            "_sp.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', 'commit',"
            " '-qm', 'main andou'], cwd=_r)\n")
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        binv = fake_claude(root.parent, body)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY, "--no-analysis",
                          "--auto-land"], extra_env={"FAKE_CLONE": str(root)})
        out = p.stdout + p.stderr
        st = state(root)
        check("main andou: a run não faz o merge",
              st.get("estado") == "esperando-dono", out[-2000:])
        check("...e diz que não houve fast-forward",
              "not merged" in out and "fast-forward" in out, out[-2000:])


def test_stuck_item_is_not_clean():
    """One item delivers green, the other ends `blocked`: the run does not merge,
    `main` stays as it was, and the line names the item (spec CS-2, red test)."""
    body = ("ident = primeiro_pendente()\n"
            "if ident == 'a2':\n"
            "    marca(ident, status='blocked', evidence='falta credencial')\n"
            "    sys.exit(0)\n" + WORKS)
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        remote = with_origin(root)
        binv = fake_claude(root.parent, body)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY, "--no-analysis",
                          "--auto-land"])
        out = p.stdout + p.stderr
        start = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]
        st = state(root)
        check("item travado: a run termina esperando-dono",
              st.get("estado") == "esperando-dono", out[-2000:])
        check("...o código do item entregue não está na main do clone",
              "a1" not in git(root, "log", "--format=%s", "HEAD").splitlines())
        pushed = subprocess.run(["git", "--git-dir", str(remote), "log",
                                 "--format=%s", "HEAD"], capture_output=True,
                                text=True).stdout.splitlines()
        check("...nem no origin", "a1" not in pushed, str(pushed))
        check("...e a branch da run continua", git(root, "branch", "--list",
                                                    start["branch"]), out[-800:])
        check("...e a linha nomeia o item travado",
              "not merged: a2 is stuck" in out, out[-2000:])


def test_red_last_build_is_not_clean():
    """The last full build went red (its commits were taken off): not clean."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        with_origin(root)
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY, "--no-analysis",
                          "--auto-land", "--attempts-per-item", "1"],
                         extra_env={"FAKE_QUEBRA": "a2"})
        out = p.stdout + p.stderr
        st = state(root)
        check("build vermelho por último: a run não faz o merge",
              st.get("estado") != "aterrissado", out[-2000:])
        check("...e diz a condição: o último build não está verde",
              "not merged: the last full build of the run branch is not green"
              in out, out[-2000:])


def _module():
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    from test_cepa_until import CEPA_UNTIL
    loader = SourceFileLoader("cepa_until", str(CEPA_UNTIL))
    mod = module_from_spec(spec_from_loader("cepa_until", loader))
    loader.exec_module(mod)
    return mod


def test_old_state_without_the_field_reads_as_no():
    """Spec, "Estado e migração": a state written before `auto_land` existed reads
    as false, and the automatic merge never starts from it, even if the run is
    otherwise clean."""
    mod = _module()
    check("estado sem o campo vale não", mod.state_auto_land({"estado":
                                                               "esperando-dono"})
          is False)
    check("estado com true vale sim", mod.state_auto_land({"auto_land": True}))
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "r.estado.json"
        path.write_text(json.dumps({"estado": "esperando-dono", "acoes": [
            {"id": "aterrissar", "destino": "main", "sha": "x"}]}))
        called = []
        mod.cmd_land = lambda argv: called.append(argv) or 0
        mod.not_clean_reason = lambda *a: None  # clean on every other condition
        r = mod.auto_land(Path(tmp), "fila", "r", path, Path(tmp) / "r.jsonl")
        check("...e o merge automático não começa a partir dele",
              r is None and not called, str(called))


def _clean_world(mod, tmp, verdes=(True,), deferred=(), itens=None):
    """`not_clean_reason` over a run that is clean on every condition but the one
    under test: git says fast-forward, the clone is on `main`, every item delivered,
    and the queue holds `deferred`. The ledger's `verify` events are `verdes`."""
    mod.current_branch = lambda repo: "main"
    mod.git = lambda args, cwd, timeout=120: (0, "")
    mod.is_all_run = lambda repo, queue: False
    mod.query_queue = lambda name, repo, max_items=1: (
        {"deferred": list(deferred)}, None)
    ledger = Path(tmp) / "r.jsonl"
    ledger.write_text("".join(json.dumps({"evento": "verify", "verde": v}) + "\n"
                              for v in verdes))
    st = {"estado": "esperando-dono", "verify": "true",
          "acoes": [{"id": "aterrissar", "destino": "main", "sha": "x"}],
          "itens": itens or [{"id": "a1", "desfecho": "entregue",
                              "texto": "ok"}],
          "fica_com_voce": []}
    return mod.not_clean_reason(Path(tmp), "fila", st, ledger)


def test_clean_reference_has_no_reason():
    with tempfile.TemporaryDirectory() as tmp:
        r = _clean_world(_module(), tmp)
        check("referência limpa: nenhum motivo para não fazer o merge", r is None,
              str(r))


def test_red_last_build_alone_is_not_clean():
    """Every item delivered, and the LAST full build went red (an earlier one was
    green): not clean, and the reason is the build."""
    with tempfile.TemporaryDirectory() as tmp:
        r = _clean_world(_module(), tmp, verdes=(True, False))
        check("último build vermelho, tudo entregue: não está limpa",
              r is not None and "not green" in r, str(r))


def test_owner_question_alone_is_not_clean():
    """Every item delivered and the build green, but the queue holds an item
    waiting on the owner: not clean, and the reason names that item."""
    with tempfile.TemporaryDirectory() as tmp:
        r = _clean_world(_module(), tmp, deferred=[
            {"id": "b9", "reason": "human_pending", "detail": "credencial"}])
        check("pergunta pendente com o dono: não está limpa",
              r is not None and "b9" in r and "waiting on you" in r, str(r))


def test_explicit_false_in_the_state_reads_as_no():
    mod = _module()
    check("auto_land false no estado vale não",
          mod.state_auto_land({"auto_land": False}) is False)
    check("auto_land com valor que não é true vale não",
          mod.state_auto_land({"auto_land": "yes"}) is False)


def test_unfinished_outcomes_are_named_in_english():
    """Each outcome that is not a delivery names the condition in English, never the
    id stored in the state; an outcome this version does not know still refuses."""
    expected = {
        "volta-vermelha": "a2 went back to the queue after a red build or item check",
        "sem-rede": "a2 was cut by a network drop",
        "limite-de-uso": "a2 stopped on the usage limit",
        "em-andamento": "a2 was still running",
    }
    for kind, phrase in expected.items():
        with tempfile.TemporaryDirectory() as tmp:
            r = _clean_world(_module(), tmp, itens=[
                {"id": "a1", "desfecho": "entregue", "texto": "ok"},
                {"id": "a2", "desfecho": kind, "texto": "x"}])
            check(f"desfecho {kind}: o motivo é a frase em inglês", r == phrase,
                  str(r))
            check(f"...e o id {kind} não aparece na tela", kind not in (r or ""),
                  str(r))
    with tempfile.TemporaryDirectory() as tmp:
        r = _clean_world(_module(), tmp, itens=[
            {"id": "a2", "desfecho": "inventado-depois", "texto": "x"}])
        check("desfecho desconhecido ainda recusa o merge, nomeando o item",
              r is not None and "a2" in r, str(r))
        check("...sem imprimir o id cru do desfecho",
              "inventado-depois" not in (r or ""), str(r))


def _ledger_with_build(tmp, seconds):
    ledger = Path(tmp) / "r.jsonl"
    ledger.write_text(
        json.dumps({"evento": "verify", "verde": True, "segundos": 5}) + "\n"
        + json.dumps({"evento": "verify", "verde": True, "segundos": seconds})
        + "\n")
    return ledger


def test_window_shorter_than_the_last_build_refuses():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        r = mod.window_reason(timedelta(minutes=4),
                              _ledger_with_build(tmp, 15 * 60))
        check("janela de 4min e build de 15min: recusa nomeando as duas durações",
              r == "the window ends in 4min and the last full build took 15min",
              str(r))
        # The slack is for an item already running, so it never counts here.
        called = []
        mod.cmd_land = lambda argv: called.append(argv) or 0
        mod.not_clean_reason = lambda *a: None
        path = Path(tmp) / "r.estado.json"
        path.write_text(json.dumps({"auto_land": True, "estado":
                                    "esperando-dono", "acoes": [
            {"id": "aterrissar", "destino": "main", "sha": "x"}]}))
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            ret = mod.auto_land(Path(tmp), "fila", "r", path,
                                _ledger_with_build(tmp, 15 * 60),
                                left=timedelta(minutes=4))
        check("auto_land: o merge não começa", ret is None and not called,
              str(called))
        check("...e a linha not merged diz a janela",
              "not merged: the window ends in 4min and the last full build "
              "took 15min" in buf.getvalue(), buf.getvalue())


def test_expired_window_refuses():
    """A window already at zero, or past the deadline (a run that ended on it),
    is shorter than any build and must refuse without starting the merge."""
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        ledger = _ledger_with_build(tmp, 15 * 60)
        for label, left in (("zerada", timedelta(0)),
                            ("negativa (run terminou no prazo)",
                             timedelta(minutes=-3))):
            r = mod.window_reason(left, ledger)
            check(f"janela {label}: window_reason recusa", r is not None, str(r))
            called = []
            mod.cmd_land = lambda argv, called=called: called.append(argv) or 0
            mod.not_clean_reason = lambda *a: None
            path = Path(tmp) / "r.estado.json"
            path.write_text(json.dumps({"auto_land": True, "estado":
                                        "esperando-dono", "acoes": [
                {"id": "aterrissar", "destino": "main", "sha": "x"}]}))
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                ret = mod.auto_land(Path(tmp), "fila", "r", path, ledger,
                                    left=left)
            check(f"janela {label}: auto_land não chama cmd_land",
                  ret is None and not called, str(called))
            check(f"janela {label}: a linha not merged é impressa",
                  "not merged:" in buf.getvalue(), buf.getvalue())


def test_window_that_fits_the_last_build_has_no_reason():
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        ledger = _ledger_with_build(tmp, 15 * 60)
        check("janela de 20min e build de 15min: nenhum motivo",
              mod.window_reason(timedelta(minutes=20), ledger) is None)
        check("janela exatamente igual ao build: cabe",
              mod.window_reason(timedelta(minutes=15), ledger) is None)
        check("sem build no ledger a janela não recusa (o outro motivo já cobre)",
              mod.window_reason(timedelta(minutes=1),
                                Path(tmp) / "nao-existe.jsonl") is None)
        called = []
        mod.cmd_land = lambda argv: called.append(argv) or 0
        mod.not_clean_reason = lambda *a: None
        path = Path(tmp) / "r.estado.json"
        path.write_text(json.dumps({"auto_land": True, "estado":
                                    "esperando-dono", "acoes": [
            {"id": "aterrissar", "destino": "main", "sha": "x"}]}))
        with contextlib.redirect_stdout(io.StringIO()):
            mod.auto_land(Path(tmp), "fila", "r", path, ledger,
                          left=timedelta(minutes=20))
        check("auto_land com a janela folgada: o merge começa", len(called) == 1,
              str(called))


def test_run_whose_window_ended_before_the_build_did_not_merge():
    """End to end: a run clean on every other condition, but its last full build
    (a `sleep 12`) took longer than the whole window (`--for 0.15m`, 9 s), so when
    the run closes the window left is negative. The build is the clock: 12 s of
    build against 9 s of window holds whatever the machine's speed. The wiring in
    `commit_records` (`left=deadline - now`) is what this pins."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        remote = with_origin(root)
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "0.15m", "--min-reserve", "0.01m",
                          "--verify", "sleep 12; " + VERIFY, "--no-analysis",
                          "--auto-land"], timeout=90)
        out = p.stdout + p.stderr
        start = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]
        built = [e for e in ledger_of(root) if e["evento"] == "verify"]
        check("o item foi entregue e o build completo (>= 12s) rodou e ficou verde",
              len(built) == 1 and built[0]["verde"] and built[0]["segundos"] >= 12,
              str(built))
        st = state(root)
        check("a linha diz que a janela acaba antes do build",
              "not merged: the window ends in" in out, out[-2000:])
        check("o estado é esperando-dono, não aterrissado",
              st.get("estado") == "esperando-dono", str(st.get("estado")))
        check("o commit do item não está na main do clone",
              "a1" not in git(root, "log", "--format=%s", "HEAD").splitlines())
        pushed = subprocess.run(["git", "--git-dir", str(remote), "log",
                                 "--format=%s", "HEAD"], capture_output=True,
                                text=True).stdout.splitlines()
        check("...nem no origin", "a1" not in pushed, str(pushed))
        check("...e a branch da run continua", git(root, "branch", "--list",
                                                    start["branch"]), out[-800:])


def test_run_with_a_slow_build_that_fits_the_window_merges():
    """The other side: the build takes a measurable time (>= 2 s) and the window
    (2h) comfortably holds it, so the run still merges. A `commit_records` that
    passed a zero window would refuse here."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        remote = with_origin(root)
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", "sleep 2; " + VERIFY,
                          "--no-analysis", "--auto-land"])
        out = p.stdout + p.stderr
        built = [e for e in ledger_of(root) if e["evento"] == "verify"]
        check("o build completo da run levou >= 2s",
              bool(built) and built[0]["segundos"] >= 2, str(built))
        check("a janela folgada não recusa", "not merged" not in out, out[-2000:])
        check("o estado termina aterrissado", state(root).get("estado") ==
              "aterrissado", str(state(root).get("estado")))
        pushed = subprocess.run(["git", "--git-dir", str(remote), "log",
                                 "--format=%s", "HEAD"], capture_output=True,
                                text=True).stdout.splitlines()
        check("o commit do item chegou ao origin", "a1" in pushed, str(pushed))


def test_left_none_skips_the_window_guard():
    """Contract: `left=None` (no deadline known) skips the window guard, even over
    a ledger whose last full build was long."""
    mod = _module()
    with tempfile.TemporaryDirectory() as tmp:
        called = []
        mod.cmd_land = lambda argv: called.append(argv) or 0
        mod.not_clean_reason = lambda *a: None
        path = Path(tmp) / "r.estado.json"
        path.write_text(json.dumps({"auto_land": True, "estado":
                                    "esperando-dono", "acoes": [
            {"id": "aterrissar", "destino": "main", "sha": "x"}]}))
        buf = io.StringIO()
        error = None
        try:
            with contextlib.redirect_stdout(buf):
                mod.auto_land(Path(tmp), "fila", "r", path,
                              _ledger_with_build(tmp, 15 * 60), left=None)
        except Exception as e:  # noqa: BLE001
            error = e
        check("left=None não levanta erro", error is None, repr(error))
        check("left=None: o merge começa apesar do build longo no ledger",
              len(called) == 1, str(called))
        check("...e nenhuma linha not merged", "not merged" not in buf.getvalue(),
              buf.getvalue())


QUESTION = ("If the run ends clean (fast-forward, green build, nothing waiting on "
            "you), merge into `main` and push without asking?")


def launch_on_tty(root, answers, *extra, wait="20"):
    """A real `cepa-until` in a pseudo-terminal; `answers` is a list of (excerpt the
    screen shows, reply). Returns (exit code, screen text)."""
    from test_cepa_until_decide import on_tty, env_do_run, CEPA_UNTIL
    tmp = str(root.parent)
    env = env_do_run(tmp, root, fake_claude(root.parent, WORKS))
    env["CEPA_RUN_ANSWER_WAIT"] = wait
    return on_tty([sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
                   "--for", "2h", "--verify", VERIFY, "--no-analysis", *extra],
                  str(root), inputs=answers, env=env, timeout=240)


def test_launch_on_terminal_asks_the_pre_authorization_and_y_records_it():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        rc, out = launch_on_tty(root, [("Enter means no]:", "y")])
        flat = " ".join(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out).split())
        check("a pergunta aparece na largada", QUESTION in flat, out[-1500:])
        # `▶ claude rodando` is the live line cepa-until prints while the item runs;
        # it must be on screen AFTER the question (so the check cannot pass vacuously).
        marker = "▶ claude rodando"
        check("...antes do primeiro item: a linha do item aparece depois da pergunta",
              QUESTION in flat and marker in flat
              and flat.index(QUESTION) < flat.index(marker)
              and marker not in flat.split(QUESTION)[0], flat[:1500])
        check("responder y grava auto_land true no estado",
              state(root).get("auto_land") is True, str(state(root)))
        check("...e a run limpa aterrissa sozinha",
              state(root).get("estado") == "aterrissado", out[-1200:])


def test_launch_on_terminal_enter_n_s_or_sim_keeps_auto_land_false():
    # `s` and `sim` count as no at a [y/N] confirmation (CS-4 of
    # docs/spec/teclas-em-ingles.md).
    for reply in ("", "n", "s", "sim"):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1")])
            with_origin(root)
            rc, out = launch_on_tty(root, [("Enter means no]:", reply)])
            check(f"resposta {reply!r}: a pergunta foi feita",
                  "without asking?" in out, out[-1200:])
            check(f"resposta {reply!r}: auto_land fica false",
                  state(root).get("auto_land") is False, str(state(root)))
            check(f"resposta {reply!r}: nada aterrissa sozinho",
                  state(root).get("estado") != "aterrissado", str(state(root)))


def test_launch_with_the_flag_or_without_terminal_never_asks():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        rc, out = launch_on_tty(root, [], "--auto-land")
        check("com --auto-land a pergunta não aparece", "without asking?" not in out,
              out[-1200:])
        check("...e o estado grava true", state(root).get("auto_land") is True,
              str(state(root)))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        p, _ = night(root)
        check("sem terminal a pergunta não aparece",
              "without asking?" not in p.stdout + p.stderr, p.stdout[-800:])
        check("...e vale não", state(root).get("auto_land") is False, str(state(root)))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        rc, out = launch_on_tty(root, [], "--no-auto-land")
        check("com --no-auto-land a pergunta não aparece", "without asking?" not in out,
              out[-1200:])
        check("...e vale não", state(root).get("auto_land") is False, str(state(root)))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        rc, out = launch_on_tty(root, [], "--no-pre-read")
        check("com --no-pre-read a pergunta não aparece (CS-9: como sem terminal)",
              "without asking?" not in out, out[-1200:])
        check("...e vale não", state(root).get("auto_land") is False, str(state(root)))


def test_end_of_run_on_terminal_never_asks_land_now_and_prints_the_command():
    """CS-4: a clean run without pre-authorization, on a terminal, ends right after
    the report: no `Land now?`, no merge command on the run screen (the closing
    session resolves it; the screen has the `cepa run close` command), nothing waiting.
    The wait is set far above the bound, so a question would blow it."""
    import time
    for label, extra in (("no to the launch question", ()),
                         ("--no-auto-land", ("--no-auto-land",))):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1")])
            remote = with_origin(root)
            origin_before = git(remote, "rev-parse", "main")
            main_before = git(root, "rev-parse", "HEAD")
            t0 = time.time()
            rc, out = launch_on_tty(root, [], *extra, wait="1000")
            took = time.time() - t0
            plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out)
            st = state(root)
            check(f"{label}: sai 0", rc == 0, out[-1500:])
            check(f"{label}: termina bem antes da espera (<150s, espera=1000s)",
                  took < 150, f"{took:.0f}s")
            check(f"{label}: a tela não pergunta Land now?",
                  "Land now?" not in plain, plain[-1500:])
            check(f"{label}: a tela não diz que nada espera pelo dono (o merge espera)",
                  "nothing is waiting on you" not in plain, plain[-1500:])
            check(f"{label}: a tela traz o comando que reabre a sessão de fechamento "
                  "(o merge sai do fim do run, CS-2)",
                  re.search(r"Closing session: opening now; to reopen it later: "
                            r"cepa run close fila/\S+", plain) is not None
                  and "cepa run land fila/" not in plain, plain[-1500:])
            check(f"{label}: o estado fica esperando-dono",
                  st.get("estado") == "esperando-dono", str(st))
            check(f"{label}: a main e o origin não mexeram",
                  "a1" not in git(root, "log", "--format=%s", "HEAD").splitlines()
                  and git(remote, "rev-parse", "main") == origin_before, plain[-800:])


def test_end_of_run_with_an_owner_item_still_asks_it_but_not_the_landing():
    from test_cepa_until_resume_on_answer import (
        BLOCKS_A1_COMMITS_A2, QUESTION as OWNER_Q)
    from test_cepa_until_decide import on_tty, env_do_run, CEPA_UNTIL
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        with_origin(root)
        env = env_do_run(tmp, root, fake_claude(tmp, BLOCKS_A1_COMMITS_A2))
        env["CEPA_RUN_ANSWER_WAIT"] = "1000"
        rc, out = on_tty(
            [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root),
             "--for", "2h", "--no-verify", "--no-analysis", "--no-resume-on-answer"],
            str(root), inputs=[("[y] yes", "n"), ("Anything to add", "")],
            env=env, timeout=180)
        plain = re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out)
        check("com item do dono: sai 0", rc == 0, plain[-1500:])
        check("a pergunta do dono continua aparecendo", OWNER_Q in plain, plain[-1500:])
        check("...e o fim não pergunta Land now?", "Land now?" not in plain,
              plain[-1500:])
        check("...e o fim traz o comando que reabre a sessão de fechamento, não o do merge",
              "cepa run close fila/" in plain and "cepa run land fila/" not in plain
              and "── Next" not in plain, plain[-1500:])
        check("...com a questão numerada como 1/1 (o merge não conta)",
              "── 1 question(s) for you" in plain and "┌─ 1/1 · a1" in plain,
              plain[-1500:])


def test_auto_land_clean_run_merges_and_prints_no_merge_command():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        p, _ = night(root, "--auto-land")
        out = p.stdout + p.stderr
        check("--auto-land: o estado é aterrissado",
              state(root).get("estado") == "aterrissado", out[-1200:])
        check("--auto-land: a tela não traz a linha 'to merge into'",
              "to merge into" not in out, out[-1500:])


def test_decide_by_hand_still_asks_land_now():
    from test_cepa_until_decide import on_tty, env_do_run, CEPA_UNTIL
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        night(root)
        run_id = Path(next((root / ".claude/programs/fila/until").glob(
            "*.estado.json"))).name.removesuffix(".estado.json")
        env = env_do_run(tmp, root, fake_claude(tmp, WORKS))
        rc, out = on_tty([sys.executable, str(CEPA_UNTIL), "decide",
                          f"fila/{run_id}", "--repo", str(root)], str(root),
                         inputs=[("Land now?", "n")], env=env, timeout=120)
        check("decide à mão: ainda pergunta Land now?", "Land now?" in out, out[-1200:])


NO_ANSWER_LINE = "no answer: the run will not merge by itself"


def test_no_answer_to_the_pre_authorization_means_no():
    """Nobody answers, EOF and Ctrl-C all end in the same place: the one line, the run
    goes on to its first item, `auto_land` false and nothing lands."""
    cases = (("nobody answers", None, "2"), ("EOF", "\x04", "20"),
             ("Ctrl-C", "\x03", "20"))
    for label, reply, wait in cases:
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp, [item("a1")])
            remote = with_origin(root)
            origin_before = git(remote, "rev-parse", "main")
            rc, out = launch_on_tty(root, [("Enter means no]:", reply)], wait=wait)
            flat = " ".join(re.sub(r"\x1b\[[0-9;?]*[A-Za-z]", "", out).split())
            check(f"{label}: a pergunta apareceu", QUESTION in flat, out[-1200:])
            check(f"{label}: a tela diz que sem resposta a run não funde sozinha",
                  NO_ANSWER_LINE in flat, out[-1200:])
            marker = "▶ claude rodando"
            check(f"{label}: a run segue para o primeiro item, depois da linha",
                  NO_ANSWER_LINE in flat and marker in flat
                  and flat.index(NO_ANSWER_LINE) < flat.index(marker), flat[:1500])
            events = ledger_of(root)
            check(f"{label}: o primeiro item começou",
                  any(e.get("evento") == "item_start" and e.get("id") == "a1"
                      for e in events), str(events)[-800:])
            check(f"{label}: o estado grava auto_land false",
                  state(root).get("auto_land") is False, str(state(root)))
            check(f"{label}: nada aterrissou (o branch da run não está em main, origin igual)",
                  state(root).get("estado") != "aterrissado"
                  and subprocess.run(["git", "merge-base", "--is-ancestor",
                                      f"until/{state(root)['run']}", "main"], cwd=root
                                     ).returncode != 0
                  and git(remote, "rev-parse", "main") == origin_before,
                  f"{state(root)} {out[-600:]}")


def test_the_question_comes_once_after_the_other_launch_questions():
    """A launch with a pre-read preference question: the owner answers it first, then
    the pre-authorization is asked once, and only then does the first item run."""
    from test_cepa_until_decide import _pref_launch
    out, events, reqs = _pref_launch(
        tty_inputs=[("Your choice, in one line", ""), ("Enter means no]:", "n")],
        wait="20")
    flat = " ".join(out.split())
    other = flat.find("Posso usar o formato curto?")
    ask = flat.find(QUESTION)
    item_line = flat.find("▶ claude rodando")
    check("a pergunta da pre-leitura apareceu", other >= 0, out[-1500:])
    check("a pergunta do auto-land aparece depois da outra", other >= 0 and ask > other,
          out[-1500:])
    check("...e antes da linha do primeiro item", ask >= 0 and item_line > ask,
          out[-1500:])
    check("...e o texto da pergunta ocorre uma vez só na tela", flat.count(QUESTION) == 1,
          str(flat.count(QUESTION)))


def test_auto_land_together_with_no_auto_land_is_refused():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         ["--for", "2h", "--verify", VERIFY, "--no-analysis",
                          "--auto-land", "--no-auto-land"])
        check("o par sai com 2", p.returncode == 2, f"{p.returncode} {p.stderr[-500:]}")
        check("...dizendo que um exclui o outro",
              "--auto-land" in p.stderr and "--no-auto-land" in p.stderr
              and "not both" in p.stderr, p.stderr[-500:])
        check("...e nenhum run comecou", not ledger_of(root), str(ledger_of(root)))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"\n{name}")
            fn()
    sys.exit(1 if FAILURES else 0)
