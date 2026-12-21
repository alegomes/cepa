#!/usr/bin/env python3
"""`cepa run --to-the-end` (spec `run-ate-esgotar-a-fila`, CS-12): the paths of a
run with no deadline that read the window through a None-guard.

In a run with no deadline `window_left()` and `item_limit_sec()` return None, and
every "does it fit in the window?" check must pass. Four paths have such a guard
and, until this file, no test that broke when the guard did (proof CS-2,
perturbations K, Y, Q, R, V, V2, R2, W, all survived):

  - the panel before closing (`ask_mid_run`, K) and the `retomada_pelo_dono`
    event's `janela_restante_min`, which must be null (Y);
  - the second run of a red build (Q) and the deferral of a build to the next
    item (R): with no deadline a red build is retried and the pair rule applies;
  - the plugin reinstall after a green build in the cepa repo (V, R2) and its
    rollback (V2): they run, with no time limit, instead of being postponed;
  - the automatic landing (W): `left=window_left()` must reach `auto_land` as
    None, not a subtraction from a deadline that does not exist.

Every case is a real `cepa-run <queue> --to-the-end` (legacy `fila` program
queue, the same fixtures as the sibling suites) with a fake `claude`.

Run with `python3 tests/test_cepa_run_to_the_end_paths.py` (or pytest). A failed
check makes both exit non-zero: `check()` only records, so under pytest an
autouse fixture turns a recorded failure into a test failure.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, fake_claude, item, ledger_of, build_repo,
    run_until)
from test_cepa_until_decide import env_do_run, on_tty  # noqa: E402
from test_cepa_until_resume_on_answer import (  # noqa: E402
    BLOCKS_THEN_CLOSES, QUESTION, items_of, times_asked, times_recorded)
from test_cepa_until_run_branch import WORKS, VERIFY, git, plan_of  # noqa: E402
from test_cepa_until_land import state, with_origin  # noqa: E402
from test_cepa_until_hook_reinstall import (  # noqa: E402
    WORKS as WORKS_FILES, as_cepa, install_calls, of_kind, with_plugin, state_of)
from test_cepa_run_pair_verify import WORKS_HOOK, FAKE_SUITE, SUITE, ev  # noqa: E402
from test_cepa_until_run_branch import _commits  # noqa: E402

try:  # under pytest a recorded check failure must fail the test
    import pytest

    @pytest.fixture(autouse=True)
    def _recorded_failures_fail_the_test():
        before = len(FAILURES)
        yield
        assert len(FAILURES) == before, FAILURES[before:]
except ImportError:  # pragma: no cover
    pass

END = "--to-the-end"


def ev_of(root, kind):
    return [e for e in ledger_of(root) if e.get("evento") == kind]


# ── K, Y: the owner panel before closing, with no deadline ──────────────────

def test_owner_panel_before_closing_runs_with_no_deadline_and_records_null():
    """a1 blocks with a question, a2 closes; the queue runs dry with a question
    waiting. In a terminal and with no deadline the run still asks BEFORE closing
    (K: `remaining is None or ...`), a yes puts a1 back into the same run, and
    the resume event records `janela_restante_min` as null (Y)."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, BLOCKS_THEN_CLOSES)
        rc, out = on_tty(
            [sys.executable, str(CEPA_UNTIL), "fila", "--repo", str(root), END,
             "--no-verify", "--no-analysis"], str(root),
            inputs=[("[y] yes", "y"), ("Anything to add", "")],
            env=env_do_run(tmp, root, binv), timeout=120)
        check("sem prazo: o run sai 0", rc == 0, out[-2000:])
        check("sem Traceback", "Traceback" not in out, out[-2000:])
        panel = ev_of(root, "painel_antes_de_fechar")
        check("o painel antes de fechar abriu, com o a1",
              len(panel) == 1 and panel[0].get("itens") == ["a1"],
              f"{panel} {out[-1500:]}")
        # The closing of the panel repeats the question once on its `asked:` line,
        # beside the answer (decide-fecha-com-respostas): a record, not a second ask.
        check("a pergunta é feita uma vez", times_asked(out) == 1,
              (times_asked(out), out.count(QUESTION)))
        check("o fecho repete a pergunta uma vez, ao lado da resposta",
              times_recorded(out) == 1, times_recorded(out))
        resumed = ev_of(root, "retomada_pelo_dono")
        check("a resposta devolve o a1 ao mesmo run",
              len(resumed) == 1 and resumed[0].get("proximo") == "a1", str(resumed))
        check("janela_restante_min existe e é nulo (não um número, não ausente)",
              resumed and "janela_restante_min" in resumed[0]
              and resumed[0]["janela_restante_min"] is None, str(resumed))
        check("o a1 fecha done no mesmo run", items_of(root)["a1"]["status"] == "done",
              str(items_of(root)["a1"]))
        kinds = [e.get("evento") for e in ledger_of(root)]
        check("um run_start e um run_end",
              kinds.count("run_start") == 1 and kinds.count("run_end") == 1, kinds)


# ── Q: the red build is run again ───────────────────────────────────────────

def test_red_build_is_run_again_with_no_deadline():
    """The build is red the first time and green the second (a marker file in the
    tmp, outside the repo). With no deadline the supervisor runs it again (Q:
    `left is None or ...`): a `verify` event with `repeticao` 2, green, and a1
    stays `done` with no red return."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        mark = Path(tmp) / "ja-rodou"
        verify = f"if [ -f {mark} ]; then exit 0; fi; touch {mark}; exit 1"
        binv = fake_claude(tmp, WORKS)
        p, _ = run_until(root, binv, plan_of(root), [END, "--verify", verify])
        out = p.stdout + p.stderr
        check("sem prazo, build vermelho: o run sai 0", p.returncode == 0, out[-1500:])
        verifies = ev_of(root, "verify")
        check("o 1º verify é vermelho",
              verifies and verifies[0]["verde"] is False, str(verifies))
        again = [e for e in verifies if e.get("repeticao") == 2]
        check("o build roda de novo (repeticao 2) e fica verde",
              len(again) == 1 and again[0]["verde"] is True, str(verifies))
        check("a tela diz que roda de novo, no mesmo código",
              "running the full build again, on the same code" in out
              or "again, on the same code" in out, out[-1500:])
        import yaml
        states = [i["status"] for i in yaml.safe_load(plan_of(root).read_text())["items"]]
        check("a1 fica done, sem volta vermelha",
              not ev_of(root, "volta_vermelha") and states == ["done"], f"{states} {out[-800:]}")


# ── R: the build is deferred to the pair, with no deadline ──────────────────

def test_build_is_deferred_to_the_next_item_with_no_deadline():
    """Three green items and `tests/run-all.sh` as the build: the first is checked
    alone (its time sizes the window), the second is deferred and checked together
    with the third. With no deadline (R: `item_limit_sec() is None or ...`) the
    deferral happens: a `verify_adiado` for a2, two suite runs for three items."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item(i) for i in ("a1", "a2", "a3")])
        calls = Path(tmp) / "suite-calls"
        (root / "tests").mkdir(exist_ok=True)
        suite = root / "tests" / "run-all.sh"
        suite.write_text(FAKE_SUITE.format(calls=str(calls)))
        suite.chmod(0o755)
        _commits(root, "suite")
        binv = fake_claude(tmp, WORKS_HOOK)
        p, _ = run_until(root, binv, plan_of(root), [END, "--verify", SUITE],
                         extra_env={"FAKE_QUEBRA": "", "FAKE_HOOK": ""})
        out = p.stdout + p.stderr
        seen = ([json.loads(l) for l in calls.read_text().splitlines()]
                if calls.exists() else [])
        led = ledger_of(root)
        check("sem prazo: o run sai 0", p.returncode == 0, out[-1500:])
        check("sem Traceback", "Traceback" not in out, out[-1500:])
        check("a2 é adiado (verify_adiado)", len(ev(led, "verify_adiado", id="a2")) == 1,
              str([e["evento"] for e in led]))
        check("a suíte roda 2 vezes para 3 itens", len(seen) == 2, str(seen))
        check("o registro dá a2 verde junto com a3",
              ev(led, "verify", id="a2", verde=True, par="a3"), str(led))


# ── V, V2, R2: the plugin reinstall, with no deadline ───────────────────────

def cepa_to_the_end(tmp, items, files, extra=None):
    """The `cepa_run` of the reinstall suite with `--to-the-end` in place of `--for`."""
    root = with_plugin(build_repo(tmp, items))
    env = as_cepa(root, Path(tmp) / "cache")
    env["FAKE_ARQUIVOS"] = files
    env.update(extra or {})
    binv = fake_claude(tmp, WORKS_FILES)
    p, _ = run_until(root, binv, plan_of(root), [END, "--verify", VERIFY],
                     extra_env=env)
    return root, p, env


def test_plugin_reinstall_runs_after_a_green_build_with_no_deadline():
    """V (`left is not None and left < floor`) and R2 (`left = item_limit_sec()`):
    with no deadline the reinstall is not postponed, runs `install.sh --clean`
    once, with no time limit, and records the new sha."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, env = cepa_to_the_end(tmp, [item("a1"), item("a2")],
                                       "a1=meuplug/hooks/trava.py")
        out = p.stdout + p.stderr
        check("sem prazo: o run sai 0 e sem Traceback",
              p.returncode == 0 and "Traceback" not in out, out[-1500:])
        check("a reinstalação não é adiada",
              not of_kind(root, "reinstalacao_adiada"),
              str(of_kind(root, "reinstalacao_adiada")))
        check("o install.sh rodou uma vez, com --clean",
              install_calls(env) == ["--clean"], str(install_calls(env)))
        rei = of_kind(root, "hooks_reinstalados")
        check("hooks_reinstalados do a1, ok, com sha antes e depois diferentes",
              len(rei) == 1 and rei[0]["id"] == "a1" and rei[0]["ok"] is True
              and rei[0]["sha_antes"] != rei[0]["sha_depois"], str(rei))
        check("o aviso de 'só após reinstalar' não dispara",
              not of_kind(root, "hook_so_apos_reinstalar"), out[-800:])
        stays = {f["id"]: f["texto"] for f in state_of(root).get("fica_com_voce", [])}
        check("o fim diz que o plugin já foi instalado",
              "were already installed" in stays.get("reinstalar-plugin", ""), str(stays))
        starts = {e["id"]: e for e in of_kind(root, "item_start")}
        check("o a2 começa com o sha dos hooks já reinstalados",
              rei and starts["a2"]["hooks_sha"] == rei[0]["sha_depois"], str(starts))


def test_failed_plugin_reinstall_is_rolled_back_with_no_deadline():
    """V2 (`None if left is None else max(left, floor)`): a failed install with no
    deadline still runs `install.sh --rollback` (no time limit on it) and the
    cache goes back to the sha from before."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, env = cepa_to_the_end(tmp, [item("a1"), item("a2")],
                                       "a1=meuplug/hooks/trava.py",
                                       extra={"FAKE_INSTALL_FALHA": "1"})
        out = p.stdout + p.stderr
        check("sem prazo: o run sai 0 e sem Traceback",
              p.returncode == 0 and "Traceback" not in out, out[-1500:])
        rei = of_kind(root, "hooks_reinstalados")
        check("hooks_reinstalados com ok falso",
              len(rei) == 1 and rei[0]["ok"] is False, str(rei))
        check("install.sh rodou --clean e depois --rollback",
              install_calls(env) == ["--clean", "--rollback"], str(install_calls(env)))
        undone = of_kind(root, "reinstalacao_desfeita")
        check("reinstalacao_desfeita ok: o cache voltou ao sha de antes",
              len(undone) == 1 and undone[0]["ok"] is True
              and rei and undone[0]["sha"] == rei[0]["sha_antes"], str(undone))
        check("o a2 ainda rodou", any(e["id"] == "a2" for e in of_kind(root, "item_start")))


def test_slow_rollback_is_not_cut_with_no_deadline():
    """V2, stronger form (`max(left or 0, floor)`): with no deadline the rollback
    has no time limit at all, not the reinstall floor. With the floor at 2s and a
    rollback that takes 4s, the rollback still finishes and restores the cache."""
    with tempfile.TemporaryDirectory() as tmp:
        root, p, env = cepa_to_the_end(tmp, [item("a1"), item("a2")],
                                       "a1=meuplug/hooks/trava.py",
                                       extra={"FAKE_INSTALL_FALHA": "1",
                                              "FAKE_ROLLBACK_SLEEP": "4",
                                              "CEPA_REINSTALL_MIN_SEC": "2"})
        out = p.stdout + p.stderr
        check("sem prazo, rollback lento: o run sai 0 e sem Traceback",
              p.returncode == 0 and "Traceback" not in out, out[-1500:])
        undone = of_kind(root, "reinstalacao_desfeita")
        check("o rollback lento não é cortado pelo piso de 2s",
              len(undone) == 1 and undone[0]["ok"] is True
              and "did not finish" not in str(undone[0].get("motivo") or ""),
              str(undone))


# ── W: the automatic landing, with no deadline ──────────────────────────────

def test_auto_land_reaches_the_landing_with_no_deadline():
    """W: `auto_land(..., left=window_left())` gets None and the window guard is
    skipped. With `deadline - datetime.now()` the call would raise (caught: "the
    automatic merge failed") and nothing would land."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        remote = with_origin(root)
        before = git(root, "rev-parse", "HEAD")
        binv = fake_claude(root.parent, WORKS)
        p, _ = run_until(root, binv, plan_of(root),
                         [END, "--verify", VERIFY, "--no-analysis", "--auto-land"])
        out = p.stdout + p.stderr
        check("sem prazo, --auto-land: o run sai 0", p.returncode == 0, out[-1500:])
        check("a aterrissagem automática não falha",
              "the automatic merge failed" not in out and "Traceback" not in out,
              out[-1500:])
        check("a tela diz que a run está limpa e vai fazer o merge",
              "the run is clean and --auto-land is on" in out, out[-1500:])
        log = git(root, "log", "--format=%s", "HEAD").splitlines()
        check("o commit do item está na main do clone", "a1" in log, str(log))
        pushed = subprocess.run(["git", "--git-dir", str(remote), "log",
                                 "--format=%s", "HEAD"], capture_output=True,
                                text=True).stdout.splitlines()
        check("o push levou o commit do item ao origin", "a1" in pushed, str(pushed))
        st = state(root)
        check("o estado termina aterrissado, com o ponto de retorno",
              st.get("estado") == "aterrissado"
              and (st.get("aterrissagem") or {}).get("retorno") == before, str(st))


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAIL")
        sys.exit(1)
    print("\nall ok")
