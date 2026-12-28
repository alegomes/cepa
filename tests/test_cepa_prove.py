#!/usr/bin/env python3
"""Tests of `common/bin/cepa-prove` — the Review-column window supervisor — and of
the `cepa <subcommand>` door in the launcher.

Run with `python3 tests/test_cepa_prove.py`.

As in test_cepa_until.py, `claude` is replaced by a fake on the PATH. The fake
does what one `/board-flow:prove-drain --max 1` round would leave behind: a
`docs/proof/<KEY>.yaml` with a verdict, or nothing, or the text "Nothing in
Review". That measures the supervisor's decisions and nothing else:

  - the truth of a round is the ARTIFACT on disk, not the exit code;
  - keys already handled travel in `--skip`, round after round;
  - a round without artifact counts for the circuit breaker; "Nothing in
    Review" ends the run cleanly;
  - artifacts are committed on the current branch after each round;
  - the deadline is respected BEFORE a round, never in the middle.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CEPA_PROVE = REPO / "common" / "bin" / "cepa-prove"
CEPA = REPO / "common" / "bin" / "cepa"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def build_repo(tmp):
    root = Path(tmp) / "repo"
    root.mkdir(parents=True)
    (root / "board-flow.yaml").write_text("defaults:\n  status_map:\n    in_review: Review\n")
    (root / "docs" / "proof").mkdir(parents=True)
    (root / "docs" / "proof" / ".keep").write_text("")
    subprocess.run(["git", "init", "-q", "."], cwd=root, check=True)
    subprocess.run(["git", "add", "-A"], cwd=root, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "base"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.email", "t@t"], cwd=root, check=True)
    subprocess.run(["git", "config", "user.name", "t"], cwd=root, check=True)
    return root


def fake_claude(tmp, rounds):
    """`rounds` is a list; round i does rounds[i]: ("proof", KEY, verdict),
    ("text", "..."), ("nothing",), or ("wait",) (writes `round.pid`, then waits up
    to 60 s for a `go` file). Past the list: ("text", "Nothing in Review")."""
    binv = Path(tmp) / "bin"
    binv.mkdir(exist_ok=True)
    (Path(tmp) / "rounds.json").write_text(json.dumps(rounds))
    script = binv / "claude"
    script.write_text(
        f"#!{sys.executable}\n"
        "import os, sys, json\n"
        "tmp = os.environ['FAKE_TMP']\n"
        "with open(os.path.join(tmp, 'chamadas.jsonl'), 'a') as f:\n"
        "    f.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "n_path = os.path.join(tmp, 'n')\n"
        "n = int(open(n_path).read()) if os.path.exists(n_path) else 0\n"
        "open(n_path, 'w').write(str(n + 1))\n"
        "rounds = json.load(open(os.path.join(tmp, 'rounds.json')))\n"
        "r = rounds[n] if n < len(rounds) else ['text', 'Nothing in Review (scope: none).']\n"
        "text = ''\n"
        "if r[0] == 'proof':\n"
        "    p = os.path.join(os.getcwd(), 'docs', 'proof', r[1] + '.yaml')\n"
        "    open(p, 'w').write('schema_version: 2\\ncard: ' + r[1] + '\\nverdict: ' + r[2] + '\\n')\n"
        "    text = 'Proved from Review: ' + r[1] + ' ' + r[2]\n"
        "elif r[0] == 'text':\n"
        "    text = r[1]\n"
        "elif r[0] == 'wait':\n"
        "    import time\n"
        "    open(os.path.join(tmp, 'round.pid'), 'w').write(str(os.getpid()))\n"
        "    for _ in range(600):\n"
        "        if os.path.exists(os.path.join(tmp, 'go')):\n"
        "            break\n"
        "        time.sleep(0.1)\n"
        "print(json.dumps({'type': 'result', 'result': text, 'session_id': 's' + str(n), 'total_cost_usd': 1.5}))\n",
        encoding="utf-8")
    script.chmod(0o755)
    return binv


def run_prove(root, binv, tmp, args, timeout=120, path=None, extra_env=None):
    env = dict(os.environ)
    for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH"):
        env.pop(k, None)    # the suite may itself run inside herdr
    env.update(extra_env or {})
    env["PATH"] = path if path is not None else f"{binv}:{env['PATH']}"
    env["FAKE_TMP"] = str(tmp)
    env["CEPA_RUN_SIGTERM_GRACE"] = "2"
    p = subprocess.run([sys.executable, str(CEPA_PROVE), "--repo", str(root)] + list(args),
                       capture_output=True, text=True, env=env, timeout=timeout)
    calls_path = Path(tmp) / "chamadas.jsonl"
    calls = []
    if calls_path.exists():
        calls = [json.loads(l) for l in calls_path.read_text().splitlines() if l.strip()]
    return p, calls


def ledger_of(root):
    events = []
    for f in sorted((root / ".claude" / "prove").glob("*.jsonl")):
        events += [json.loads(l) for l in f.read_text().splitlines() if l.strip()]
    return events


def git_log(root):
    return subprocess.run(["git", "log", "--format=%s", "--name-only"], cwd=root,
                          capture_output=True, text=True).stdout


# ── 1. the happy run ────────────────────────────────────────────────────────

def test_rounds_skip_handled_keys_and_end_on_empty_review():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven"),
                                 ("proof", "WEGO-2", "needs-human")])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        check("o run termina 0", p.returncode == 0, p.stderr[-500:])
        check("três rodadas: duas com prova, a terceira acha a Review vazia",
              len(calls) == 3, f"{len(calls)}: {calls}")
        req = [c[1] for c in calls]
        check("1ª rodada sem --skip", "--skip" not in req[0], req[0])
        check("2ª rodada pula WEGO-1", "--skip WEGO-1" in req[1], req[1])
        check("3ª rodada pula WEGO-1,WEGO-2", "--skip WEGO-1,WEGO-2" in req[2], req[2])
        check("cada rodada é `--max 1` em modo não interativo",
              all(c[0] == "-p" and "--max 1" in c[1] and "--dangerously-skip-permissions" in c
                  for c in calls), str(calls))
        ev = ledger_of(root)
        end = [e for e in ev if e.get("evento") == "run_end"]
        check("run_end por `review-vazia`", end and end[0]["motivo"] == "review-vazia",
              json.dumps(end)[:300])
        check("...com os vereditos lidos do artefato",
              end and end[0]["cards"] == {"WEGO-1": "PROVEN", "WEGO-2": "NEEDS-HUMAN"},
              json.dumps(end)[:300])
        log = git_log(root)
        check("os artefatos foram commitados na branch atual, um commit por rodada",
              "proof: WEGO-1 PROVEN" in log and "proof: WEGO-2 NEEDS-HUMAN" in log, log)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=root,
                                capture_output=True, text=True).stdout
        outside = [l for l in status.splitlines() if ".claude/" not in l]
        check("...e a árvore termina limpa (fora do registro do run em .claude/prove/)",
              not outside, status)
        state = json.loads(next((root / ".claude" / "prove").glob("*.estado.json")).read_text())
        check("estado `esperando-dono` porque sobrou um NEEDS-HUMAN",
              state["estado"] == "esperando-dono", state["estado"])
        check("o resumo diz quem ficou pra você", "NEEDS-HUMAN" in p.stdout and "WEGO-2" in p.stdout,
              p.stdout[-600:])
        kinds = [e["evento"] for e in ev]
        check("registro: run_start, rodada_start/rodada_end por rodada, run_end",
              kinds[0] == "run_start" and kinds.count("rodada_start") == 3
              and kinds.count("rodada_end") == 3 and kinds[-1] == "run_end", str(kinds))
        ends = [e for e in ev if e.get("evento") == "rodada_end"]
        check("...e cada rodada_end traz o veredito lido do artefato",
              ends[0]["cards"] == [{"key": "WEGO-1", "veredito": "PROVEN",
                                    "arquivo": "docs/proof/WEGO-1.yaml"}]
              and ends[1]["cards"][0]["veredito"] == "NEEDS-HUMAN" and ends[2]["cards"] == [],
              json.dumps(ends)[:600])
        starts = [e for e in ev if e.get("evento") == "rodada_start"]
        check("...e o rodada_start registra o --skip da vez",
              starts[0]["skip"] == [] and starts[2]["skip"] == ["WEGO-1", "WEGO-2"],
              json.dumps(starts)[:400])


def test_state_is_encerrado_without_needs_human():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven"), ("proof", "WEGO-2", "unproven")])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        state = json.loads(next((root / ".claude" / "prove").glob("*.estado.json")).read_text())
        check("sem NEEDS-HUMAN o estado final é `encerrado`", state["estado"] == "encerrado",
              state["estado"])
        check("...com os cards e o motivo", state["cards"] == {"WEGO-1": "PROVEN", "WEGO-2": "UNPROVEN"}
              and state["motivo"] == "review-vazia", json.dumps(state)[:300])
        check("...e o resumo na tela nomeia o UNPROVEN", "UNPROVEN     1  WEGO-2" in p.stdout,
              p.stdout[-400:])
        # A second run right after: the first run's record in .claude/prove/ is
        # not dirt, otherwise every run after the first would be refused.
        p2, calls2 = run_prove(root, binv, tmp, ["--for", "2h"])
        check("o registro do run anterior não é árvore suja para o próximo",
              p2.returncode == 0 and len(calls2) == len(calls) + 1, p2.stderr[-300:])


def test_rewritten_artifact_and_nonzero_exit_still_count():
    """The truth of a round is the artifact: a file that already existed and was
    rewritten counts, and a `claude` that exits non-zero after writing it too."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        old = root / "docs" / "proof" / "WEGO-1.yaml"
        old.write_text("schema_version: 2\ncard: WEGO-1\nverdict: unproven\n")
        subprocess.run(["git", "add", "-A"], cwd=root, check=True)
        subprocess.run(["git", "commit", "-qm", "prova antiga"], cwd=root, check=True)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        script = Path(binv) / "claude"
        script.write_text(script.read_text().replace(
            "print(json.dumps(", "print(json.dumps(") + "sys.exit(3) if n == 0 else None\n")
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        ev = ledger_of(root)
        ends = [e for e in ev if e.get("evento") == "rodada_end"]
        check("artefato reescrito é lido com o veredito novo, mesmo com exit 3",
              ends and ends[0]["exit_code"] == 3
              and ends[0]["cards"] == [{"key": "WEGO-1", "veredito": "PROVEN",
                                        "arquivo": "docs/proof/WEGO-1.yaml"}],
              json.dumps(ends)[:400])
        check("...e vai para o --skip da rodada seguinte", len(calls) == 2
              and "--skip WEGO-1" in calls[1][1], str(calls))
        check("...e foi commitado", "proof: WEGO-1 PROVEN" in git_log(root), git_log(root)[:200])
        end = [e for e in ev if e.get("evento") == "run_end"]
        check("...sem contar como falha do disjuntor", end and end[0]["motivo"] == "review-vazia",
              json.dumps(end)[:300])


def test_mutation_results_are_not_proof_cards():
    """`cepa mutate` writes <item>.mutants.yaml next to the proofs; it has no
    verdict and must not show up as a card with `?`."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        script = Path(binv) / "claude"
        script.write_text(script.read_text().replace(
            "print(json.dumps(",
            "open('docs/proof/WEGO-1.mutants.yaml', 'w').write('card: WEGO-1\\n') "
            "if n == 0 else None\nprint(json.dumps(", 1))
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        ends = [e for e in ledger_of(root) if e.get("evento") == "rodada_end"]
        check("o .mutants.yaml não vira um segundo card",
              ends and [c["arquivo"] for c in ends[0]["cards"]]
              == ["docs/proof/WEGO-1.yaml"], json.dumps(ends)[:400] + p.stderr[-300:])


def test_until_with_permissions_and_cwd():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        script = Path(binv) / "claude"
        script.write_text(script.read_text().replace(
            "text = ''\n",
            "open(os.path.join(tmp, 'cwd'), 'w').write(os.getcwd())\n"
            "text = ''\n"))
        from datetime import datetime, timedelta
        later = (datetime.now() + timedelta(hours=2)).strftime("%H:%M")
        p, calls = run_prove(root, binv, tmp, ["--until", later, "--with-permissions"])
        check("--until HH:MM abre a janela e dispara", p.returncode == 0 and len(calls) == 1,
              p.stderr[-300:] + str(calls))
        check("--with-permissions tira o --dangerously-skip-permissions",
              calls and "--dangerously-skip-permissions" not in calls[0], str(calls))
        check("a rodada roda com o clone como diretório de trabalho",
              Path((Path(tmp) / "cwd").read_text()).resolve() == root.resolve(),
              (Path(tmp) / "cwd").read_text())


def test_env_marks_the_round_as_unattended():
    """The round must see CEPA_RUN: it is what makes prove-drain skip its
    only confirmation."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        probe = Path(binv) / "claude"
        body = probe.read_text()
        probe.write_text(body.replace(
            "text = ''\n",
            "open(os.path.join(tmp, 'env'), 'w').write(os.environ.get('CEPA_RUN', ''))\n"
            "text = ''\n"))
        run_prove(root, binv, tmp, ["--for", "2h"])
        check("CEPA_RUN=1 no ambiente da rodada",
              (Path(tmp) / "env").read_text() == "1")


# ── 2. the circuit breaker ───────────────────────────────────────────────────

def test_rounds_without_artifact_trip_the_breaker():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("text", "SKIPPED: reserved by other")] * 10)
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        check("três rodadas e para", len(calls) == 3, f"{len(calls)}")
        end = [e for e in ledger_of(root) if e.get("evento") == "run_end"]
        check("run_end por `disjuntor`", end and end[0]["motivo"] == "disjuntor",
              json.dumps(end)[:300])


def test_progress_resets_the_breaker():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("nothing",), ("nothing",),
                                 ("proof", "WEGO-7", "unproven"),
                                 ("nothing",), ("nothing",)])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        # 2 misses, 1 hit (reset), 2 misses, then "Nothing in Review" from the fake.
        check("a prova zera a contagem do disjuntor: 6 rodadas, fim por review vazia",
              len(calls) == 6, f"{len(calls)}")
        end = [e for e in ledger_of(root) if e.get("evento") == "run_end"]
        check("...run_end por `review-vazia`", end and end[0]["motivo"] == "review-vazia",
              json.dumps(end)[:300])


def test_max_caps_the_cards():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", f"WEGO-{i}", "proven") for i in range(9)])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h", "--max", "2"])
        check("--max 2 para depois de dois vereditos", len(calls) == 2, f"{len(calls)}")
        end = [e for e in ledger_of(root) if e.get("evento") == "run_end"]
        check("...run_end por `cap`", end and end[0]["motivo"] == "cap", json.dumps(end)[:300])


# ── 3. the clock and the guards ──────────────────────────────────────────────

def test_window_smaller_than_reserve_fires_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        p, calls = run_prove(root, binv, tmp, ["--for", "10m", "--min-reserve", "25m"])
        check("janela menor que a reserva não dispara rodada", not calls, str(calls))
        end = [e for e in ledger_of(root) if e.get("evento") == "run_end"]
        check("...run_end por `prazo`", end and end[0]["motivo"] == "prazo", json.dumps(end)[:300])


def test_dirty_tree_outside_proofs_is_refused_but_proofs_are_not():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        (root / "docs" / "proof" / "OLD-1.yaml").write_text("card: OLD-1\nverdict: proven\n")
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        check("artefato de prova solto NÃO é árvore suja", p.returncode == 0, p.stderr[-300:])
        (root / "x.txt").write_text("sujo")
        p, calls2 = run_prove(root, binv, tmp, ["--for", "2h"])
        check("arquivo solto fora de docs/proof/ recusa o run", p.returncode == 2
              and "docs/proof" in p.stderr, p.stderr[-300:])
        check("...sem disparar nada", len(calls2) == len(calls), str(calls2))
        p, calls3 = run_prove(root, binv, tmp, ["--for", "2h", "--dirty-ok"])
        check("--dirty-ok contorna a recusa", p.returncode == 0 and len(calls3) == len(calls) + 1,
              p.stderr[-300:])


def test_without_claude_on_path_refuses():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        empty = Path(tmp) / "empty-bin"
        empty.mkdir()
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"],
                             path=f"{empty}:/usr/bin:/bin")
        check("sem `claude` no PATH sai 2 e nomeia o claude",
              p.returncode == 2 and "`claude`" in p.stderr, p.stderr[-300:])
        check("...sem disparar nada", not calls, str(calls))


def test_without_board_flow_yaml_refuses():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        (root / "board-flow.yaml").unlink()
        subprocess.run(["git", "commit", "-qam", "sem quadro"], cwd=root, check=True)
        binv = fake_claude(tmp, [])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"])
        check("sem board-flow.yaml sai 2 e nomeia o arquivo",
              p.returncode == 2 and "board-flow.yaml" in p.stderr, p.stderr[-300:])


def test_dry_run_executes_nothing():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h", "--dry-run", "--scope", "labels = x"])
        check("--dry-run sai 0 sem disparar", p.returncode == 0 and not calls, p.stderr[-300:])
        check("...e o plano mostra o escopo", "labels = x" in p.stdout, p.stdout[-400:])
        check("...e não cria registro", not (root / ".claude" / "prove").exists())


def test_scope_flags_reach_the_round():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h", "--no-scope"])
        check("--no-scope chega na rodada", calls and "--no-scope" in calls[0][1], str(calls))
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h", "--scope", "labels = squad-a"])
        check("--scope chega na rodada, entre aspas",
              calls and '--scope "labels = squad-a"' in calls[0][1], str(calls))


def test_no_commit_leaves_the_artifacts():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
        p, calls = run_prove(root, binv, tmp, ["--for", "2h", "--no-commit"])
        log = git_log(root)
        check("--no-commit não commita", "proof:" not in log, log)
        check("...e o artefato fica no disco", (root / "docs" / "proof" / "WEGO-1.yaml").exists())


# ── 4. the door: `cepa <subcommand>` ─────────────────────────────────────────

def test_cepa_dispatches_to_sibling_scripts():
    p = subprocess.run([str(CEPA), "prove", "--help"], capture_output=True, text=True, timeout=60)
    check("`cepa prove --help` roda o cepa-prove", p.returncode == 0 and "prove-drain" in p.stdout,
          (p.stdout + p.stderr)[-300:])
    p = subprocess.run([str(CEPA), "run", "--help"], capture_output=True, text=True, timeout=60)
    check("`cepa run --help` roda o cepa-run", p.returncode == 0 and "queue" in p.stdout,
          (p.stdout + p.stderr)[-300:])
    p = subprocess.run([str(CEPA), "help"], capture_output=True, text=True, timeout=60)
    check("`cepa help` lista os subcomandos", p.returncode == 0
          and "\n  run  " in p.stdout and "runs the repo's queue" in p.stdout and "prove" in p.stdout and "doctor" in p.stdout,
          (p.stdout + p.stderr)[-500:])
    check("...com a primeira linha de cada docstring",
          "Review" in p.stdout and "time window" in p.stdout, p.stdout[-800:])
    # `help` lists only EXECUTABLE siblings: a copy of the launcher in a temp
    # dir (SCRIPT_DIR follows the script's location) next to one executable and
    # one non-executable `cepa-*`.
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp) / "bin"
        d.mkdir()
        launcher = d / "cepa"
        launcher.write_bytes(CEPA.read_bytes())
        launcher.chmod(0o755)
        (d / "cepa-bar").write_text('#!/bin/sh\n# cepa-bar — listed sibling\n')
        (d / "cepa-bar").chmod(0o755)
        (d / "cepa-foo").write_text('#!/bin/sh\n# cepa-foo — NOT executable\n')
        (d / "cepa-foo").chmod(0o644)
        p = subprocess.run([str(launcher), "help"], capture_output=True, text=True, timeout=60)
        check("`cepa help` lista só os cepa-* executáveis",
              p.returncode == 0 and "bar" in p.stdout and "foo" not in p.stdout,
              (p.stdout + p.stderr)[-300:])
    # Real arguments after the subcommand reach the script WITHOUT the
    # subcommand word (the `shift`): with it, argparse would choke on "prove".
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        env = dict(os.environ, PATH=f"{binv}:{os.environ['PATH']}")
        p = subprocess.run([str(CEPA), "prove", "--repo", str(root), "--for", "1h",
                            "--dry-run", "--scope", "labels = via-porta"],
                           capture_output=True, text=True, env=env, timeout=60)
        check("`cepa prove <args>` entrega os args ao cepa-prove sem a palavra `prove`",
              p.returncode == 0 and "labels = via-porta" in p.stdout
              and "dry-run" in p.stdout, (p.stdout + p.stderr)[-400:])


def test_cepa_still_launches_a_session_for_flags_and_non_scripts():
    """A flag or a word that is not a sibling script is a session launch: the
    arguments reach the real `claude` untouched and no `cepa-*` runs."""
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "claude"
        fake.write_text(f"#!{sys.executable}\nimport sys, json\n"
                        f"open({str(Path(tmp) / 'argv')!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
        fake.chmod(0o755)
        env = dict(os.environ, CEPA_WT_CLAUDE_BIN=str(fake), CEPA_PREFLIGHT="off")
        env.pop("CEPA_PROMPT", None)   # the machine's default prompt would pad the argv
        for args in (["--version"], ["FOO-1"], ["plan the migration"]):
            # cwd outside any git repo: the launcher then "just is claude".
            p = subprocess.run([str(CEPA), *args], capture_output=True, text=True,
                               env=env, cwd=tmp, timeout=60)
            check(f"`cepa {' '.join(args)}` abre sessão, não despacha", p.returncode == 0,
                  (p.stdout + p.stderr)[-300:])
        got = [json.loads(l) for l in (Path(tmp) / "argv").read_text().splitlines()]
        # The launcher prepends its own flags (permission mode); the user's
        # arguments come last and untouched.
        check("...e o claude recebeu os argumentos intactos",
              [g[-1] for g in got] == ["--version", "FOO-1", "plan the migration"],
              str([g[-1:] for g in got]))


def test_cepa_help_flags_and_typos():
    """Discovery of the subcommands (2026-11-04): `--help`/`-h` print the same
    list as `cepa help` plus the launcher's flags; the old aliases `intencao`
    and `modos` are gone from the list (CS-4, 2026-11-25) and each one is
    refused naming the new subcommand; a lone word within two typos of a sibling is refused with the
    nearest name instead of opening a session whose first message is the typo."""
    ref = subprocess.run([str(CEPA), "help"], capture_output=True, text=True, timeout=60).stdout
    for flag in ("--help", "-h"):
        p = subprocess.run([str(CEPA), flag], capture_output=True, text=True, timeout=60)
        check(f"`cepa {flag}` lista os subcomandos como `cepa help`",
              p.returncode == 0 and p.stdout == ref and "\n  run  " in p.stdout, (p.stdout + p.stderr)[-300:])
    check("...e a seção de flags do launcher", "launcher flags:" in ref and "--slice" in ref
          and "--mode" in ref and "--prompt" in ref, ref[-600:])
    check("...e os apelidos antigos saíram da lista", "\n  intencao" not in ref
          and "\n  modos" not in ref and "(= intent)" not in ref and "(= modes)" not in ref
          and "Old subcommand names" not in ref
          and "Deprecated" not in ref and "\n  intent  " in ref and "\n  modes  " in ref, ref)
    for old, new in (("intencao", "intent"), ("modos", "modes")):
        p = subprocess.run([str(CEPA), old], capture_output=True, text=True, timeout=60)
        check(f"`cepa {old}` recusa e diz `{old} is now {new}`",
              p.returncode == 2 and f"{old} is now {new}" in p.stderr, (p.stdout + p.stderr)[-300:])
    # `feed` is 4 edits from `feedback`: only the prefix fast path finds it.
    for typo, near in (("runn", "run"), ("prov", "prove"), ("docto", "doctor"), ("feed", "feedback")):
        p = subprocess.run([str(CEPA), typo], capture_output=True, text=True, timeout=60)
        check(f"`cepa {typo}` recusa e sugere `cepa {near}`",
              p.returncode == 2 and "did you mean" in p.stderr
              and f"cepa {near}" in p.stderr and "cepa help" in p.stderr,
              (p.stdout + p.stderr)[-300:])
    # Short words and words far from any sibling are prompts, not typos: they
    # reach claude (cwd outside a repo, fake claude records argv).
    with tempfile.TemporaryDirectory() as tmp:
        fake = Path(tmp) / "claude"
        fake.write_text(f"#!{sys.executable}\nimport sys, json\n"
                        f"open({str(Path(tmp) / 'argv')!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
        fake.chmod(0o755)
        env = dict(os.environ, CEPA_WT_CLAUDE_BIN=str(fake), CEPA_PREFLIGHT="off")
        env.pop("CEPA_PROMPT", None)
        # `untl foo` is two words: a prompt, never a typo, even with `untl` in it.
        for args in (["go"], ["xyzzyqq"], ["untl", "foo"]):
            p = subprocess.run([str(CEPA), *args], capture_output=True, text=True, env=env, cwd=tmp, timeout=60)
            check(f"`cepa {' '.join(args)}` abre sessão, não é tratado como erro de digitação",
                  p.returncode == 0, (p.stdout + p.stderr)[-300:])
        got = [json.loads(l)[-2:] for l in (Path(tmp) / "argv").read_text().splitlines()]
        check("...e o claude recebeu as palavras",
              [g[-1] for g in got[:2]] == ["go", "xyzzyqq"] and got[2] == ["untl", "foo"], str(got))


def test_mode_menu_points_to_cepa_help():
    """The interactive mode menu (needs a tty) carries the footer that names
    `cepa help`, so whoever never thought of asking for help still sees it."""
    import pty, select
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        env = dict(os.environ, CEPA_PREFLIGHT="off", CEPA_MODE="")
        env.pop("CEPA_MODE_DEFAULT", None)
        pid, fd = pty.fork()
        if pid == 0:
            os.chdir(root)
            os.execve(str(CEPA), [str(CEPA)], env)
        out = b""
        try:
            while b"mode? [" not in out:
                r, _, _ = select.select([fd], [], [], 30)
                if not r:
                    break
                try:
                    chunk = os.read(fd, 4096)
                except OSError:
                    break
                if not chunk:
                    break
                out += chunk
            os.write(fd, b"\n")   # empty Enter gives up: no session opens
            try:
                while True:
                    r, _, _ = select.select([fd], [], [], 5)
                    if not r:
                        break
                    chunk = os.read(fd, 4096)
                    if not chunk:
                        break
                    out += chunk
            except OSError:
                pass
        finally:
            try:
                os.waitpid(pid, 0)
            except ChildProcessError:
                pass
        text = out.decode("utf-8", "replace")
        check("o menu de modo mostra o rodapé `cepa help`",
              "Which mode does this session operate in" in text and "cepa subcommands: cepa help" in text, text[-600:])


# ── herdr: the pane shows `cepa-prove working` and is released (CS-4) ─────────
# docs/spec/herdr-agent-status.md CS-4: herdr (the terminal multiplexer) only sees
# an agent that reports itself, and `cepa-prove` runs `claude -p` with no TUI.

def warm_up(script):
    """Runs a freshly written fake once (`--warmup`, which it skips without logging).
    On macOS the first exec of a new executable goes through a security check that
    costs 0.2-0.4 s at rest (later execs: 0.02 s) and more than 1 s on a busy
    machine: past `cepa-until`'s 1 s herdr timeout the first report was killed
    before being logged, and the suite went red at random (run 2026-11-14-0954)."""
    subprocess.run([str(script), "--warmup"], stdin=subprocess.DEVNULL,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60)


def herdr_env(tmp):
    """A fake `herdr` that appends its argv as one JSON line to a log."""
    herdr = Path(tmp) / "herdr"
    log = Path(tmp) / "herdr.log"
    herdr.write_text(f"#!{sys.executable}\n"
                     "import sys, json\n"
                     "if sys.argv[1:] == ['--warmup']: sys.exit(0)\n"
                     f"open({str(log)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    herdr.chmod(0o755)
    warm_up(herdr)
    return ({"HERDR_ENV": "1", "HERDR_PANE_ID": "w9:p9", "HERDR_BIN_PATH": str(herdr)},
            log)


def herdr_lines(log):
    return ([json.loads(l) for l in log.read_text().splitlines()]
            if log.exists() else [])


def check_prove_released_last(label, lines):
    head = ["pane", "release-agent", "w9:p9", "--source", "cepa-prove",
            "--agent", "cepa-prove", "--seq"]
    ok = bool(lines) and lines[-1][:len(head)] == head and len(lines[-1]) == len(head) + 1
    check(f"herdr ({label}): a última linha é a liberação do painel como cepa-prove",
          ok, str(lines[-3:]))
    if ok:
        seqs = [int(a[a.index("--seq") + 1]) for a in lines]
        check(f"herdr ({label}): --seq estritamente crescente até a liberação",
              all(x < y for x, y in zip(seqs, seqs[1:])), str(seqs))
        check(f"herdr ({label}): uma única liberação",
              sum(a[1] == "release-agent" for a in lines) == 1, str(lines))


def test_herdr_reports_each_round_with_the_cards_handled_and_releases_at_the_end():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven"),
                                 ("proof", "WEGO-2", "needs-human")])
        env, log = herdr_env(tmp)
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"], extra_env=env)
        check("herdr: o run termina 0 com as três rodadas", p.returncode == 0
              and len(calls) == 3, p.stderr[-300:])
        lines = herdr_lines(log)
        head = ["pane", "report-agent", "w9:p9", "--source", "cepa-prove",
                "--agent", "cepa-prove", "--state", "working", "--message"]
        reports = [a for a in lines if a[:len(head)] == head]
        msgs = [a[len(head)] for a in reports]
        check("herdr: um relatório working por rodada", len(reports) == 3, str(lines))
        if len(msgs) == 3:
            check("herdr: a 1ª mensagem diz `round 1`", "round 1" in msgs[0], msgs[0])
            check("herdr: a 2ª diz `round 2` e o card já tratado WEGO-1",
                  "round 2" in msgs[1] and "WEGO-1" in msgs[1], msgs[1])
            check("herdr: a 3ª diz `round 3` com WEGO-1 e WEGO-2",
                  "round 3" in msgs[2] and "WEGO-1" in msgs[2] and "WEGO-2" in msgs[2],
                  msgs[2])
            check("herdr: a 1ª rodada não cita card nenhum",
                  "WEGO" not in msgs[0], msgs[0])
        check("herdr: cepa-prove não manda comando de retomada (nenhum `--`)",
              all("--" not in a for a in lines), str(lines))
        check_prove_released_last("fim da Review", lines)


def test_herdr_pane_is_released_by_the_circuit_breaker_and_the_cap():
    for label, rounds, args in (
            ("disjuntor", [("nothing",)] * 3, ["--for", "2h", "--max-failures", "3"]),
            ("--max", [("proof", "WEGO-1", "proven"), ("proof", "WEGO-2", "proven")],
             ["--for", "2h", "--max", "1"])):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp)
            binv = fake_claude(tmp, rounds)
            env, log = herdr_env(tmp)
            p, calls = run_prove(root, binv, tmp, args, extra_env=env)
            check(f"herdr ({label}): o run termina 0", p.returncode == 0, p.stderr[-300:])
            check_prove_released_last(label, herdr_lines(log))


def test_herdr_pane_is_released_when_the_window_is_smaller_than_the_reserve():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        env, log = herdr_env(tmp)
        p, calls = run_prove(root, binv, tmp, ["--for", "10m"], extra_env=env)
        lines = herdr_lines(log)
        check("herdr (prazo): nenhuma rodada, então só a liberação",
              not calls and len(lines) == 1, str(lines))
        check_prove_released_last("prazo", lines)


def test_herdr_is_not_called_by_refused_starts_dry_run_or_outside_herdr():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [])
        env, log = herdr_env(tmp)
        run_prove(root, binv, tmp, ["--for", "2h", "--dry-run"], extra_env=env)
        check("herdr (--dry-run): nada chamado", not log.exists(), str(herdr_lines(log)))
        (root / "sujo.txt").write_text("x")
        p, _ = run_prove(root, binv, tmp, ["--for", "2h"], extra_env=env)
        check("herdr (árvore suja recusada): nada chamado",
              p.returncode == 2 and not log.exists(), str(herdr_lines(log)))
        (root / "sujo.txt").unlink()
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"],
                             extra_env={k: v for k, v in env.items() if k != "HERDR_ENV"})
        check("herdr (sem HERDR_ENV): nada chamado e o run segue",
              not log.exists() and p.returncode == 0 and len(calls) == 1,
              str(herdr_lines(log)))


def test_herdr_pane_is_released_on_sigterm_and_ctrl_c_mid_round():
    import signal
    import time
    for sig in (signal.SIGTERM, signal.SIGINT):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp)
            binv = fake_claude(tmp, [("wait",)])
            env, log = herdr_env(tmp)
            full = dict(os.environ)
            for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH"):
                full.pop(k, None)
            full.update(env, PATH=f"{binv}:{os.environ['PATH']}", FAKE_TMP=str(tmp),
                        CEPA_RUN_SIGTERM_GRACE="2")
            proc = subprocess.Popen([sys.executable, str(CEPA_PROVE), "--repo", str(root),
                                     "--for", "2h"], env=full, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True)
            pid_file = Path(tmp) / "round.pid"
            try:
                for _ in range(300):
                    if pid_file.exists() and pid_file.read_text().strip():
                        break
                    time.sleep(0.1)
                check(f"herdr ({sig.name}): a rodada começou", pid_file.exists())
                os.kill(proc.pid, sig)
                try:
                    proc.communicate(timeout=30)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.communicate()
            finally:
                (Path(tmp) / "go").write_text("")
                time.sleep(0.5)
            check(f"herdr ({sig.name}): sai com 128 + sinal",
                  proc.returncode == 128 + sig, str(proc.returncode))
            lines = herdr_lines(log)
            check(f"herdr ({sig.name}): a rodada interrompida foi relatada como round 1",
                  any(a[1] == "report-agent" and "round 1" in " ".join(a) for a in lines),
                  str(lines))
            check_prove_released_last(f"{sig.name} no meio da rodada", lines)


def test_herdr_message_counts_the_handled_cards_and_shows_only_the_last_five():
    """With 7 cards handled the sidebar line keeps the count and the 5 most recent
    keys, with a `…` for the ones it dropped."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", f"WEGO-{n}", "needs-human") for n in range(1, 8)])
        env, log = herdr_env(tmp)
        p, calls = run_prove(root, binv, tmp, ["--for", "2h"], extra_env=env)
        reports = [a for a in herdr_lines(log) if a[1] == "report-agent"]
        msgs = [a[a.index("--message") + 1] for a in reports]
        check("herdr (7 cards): oito rodadas relatadas", len(msgs) == 8, str(msgs))
        if len(msgs) == 8:
            check("herdr (7 cards): a 2ª diz `handled 1: WEGO-1`",
                  msgs[1] == "round 2 · handled 1: WEGO-1", msgs[1])
            check("herdr (7 cards): a 8ª conta 7 e mostra só os 5 últimos",
                  msgs[7] == "round 8 · handled 7: …, WEGO-3, WEGO-4, WEGO-5, "
                             "WEGO-6, WEGO-7", msgs[7])


# ── Herdr desktop app (herdr-core): status by OSC 7501 on the terminal ───────
# The desktop app's terminals set `HC_TERMINAL_ID` and no `HERDR_*`; herdr-core reads
# the status from an OSC 7501 sequence the program writes to its terminal.

def run_prove_on_hc(root, binv, tmp, args, hc_id="t9", tty=True):
    """`cepa-prove` as the desktop app runs it. Returns (exit code, stdout text)."""
    import pty
    env = dict(os.environ)
    for k in ("HERDR_ENV", "HERDR_PANE_ID", "HERDR_BIN_PATH", "HC_TERMINAL_ID"):
        env.pop(k, None)
    if hc_id:
        env["HC_TERMINAL_ID"] = hc_id
    env["PATH"] = f"{binv}:{env['PATH']}"
    env["FAKE_TMP"] = str(tmp)
    env["CEPA_RUN_SIGTERM_GRACE"] = "2"
    argv = [sys.executable, str(CEPA_PROVE), "--repo", str(root)] + list(args)
    if not tty:
        r = subprocess.run(argv, capture_output=True, text=True, env=env, timeout=120)
        return r.returncode, r.stdout
    master, slave = pty.openpty()
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=slave,
                            stderr=subprocess.DEVNULL, env=env)
    os.close(slave)
    chunks = []
    while True:
        try:
            data = os.read(master, 65536)
        except OSError:      # the last writer closed the pty
            break
        if not data:
            break
        chunks.append(data)
    os.close(master)
    return proc.wait(timeout=120), b"".join(chunks).decode("utf-8", "replace")


def hc_prove_working(message):
    import base64
    return ("\033]7501;state=working:app=cepa-prove:msg="
            + base64.b64encode(message.encode("utf-8")).decode() + "\033\\")


def test_hc_terminal_shows_cepa_prove_working_per_round_and_is_cleared_at_the_end():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp)
        binv = fake_claude(tmp, [("proof", "WEGO-1", "proven"),
                                 ("proof", "WEGO-2", "needs-human")])
        code, out = run_prove_on_hc(root, binv, tmp, ["--for", "2h"])
        check("hc: o run termina 0", code == 0, out[-300:])
        wanted = [hc_prove_working("round 1"),
                  hc_prove_working("round 2 · handled 1: WEGO-1"),
                  hc_prove_working("round 3 · handled 2: WEGO-1, WEGO-2")]
        pos = [out.find(w) for w in wanted]
        check("hc: um working por rodada, como cepa-prove, na ordem",
              all(x >= 0 for x in pos) and pos == sorted(pos), str(pos))
        clear = "\033]7501;state=clear\033\\"
        titles = re.findall(r"\033\]2;([^\033]*)\033\\", out)
        check("hc: o título do terminal é a rodada em curso e volta vazio no fim",
              titles == ["round 1", "round 2 · handled 1: WEGO-1",
                         "round 3 · handled 2: WEGO-1, WEGO-2", ""], repr(titles))
        check("hc: a última sequência 7501 é o clear, depois das três rodadas",
              out.count("\033]7501;") == 4 and out.rfind("\033]7501;") == out.find(clear),
              str(out.count("\033]7501;")))


def test_hc_status_is_not_written_by_cepa_prove_outside_hc_or_into_a_pipe():
    for label, kw in (("sem HC_TERMINAL_ID", {"hc_id": None}),
                      ("stdout não é terminal", {"tty": False})):
        with tempfile.TemporaryDirectory() as tmp:
            root = build_repo(tmp)
            binv = fake_claude(tmp, [("proof", "WEGO-1", "proven")])
            code, out = run_prove_on_hc(root, binv, tmp, ["--for", "2h"], **kw)
            check(f"hc ({label}): o run termina 0 e nenhuma sequência 7501",
                  code == 0 and "]7501;" not in out and "\033]2;" not in out,
                  repr(out[-200:]))


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        print(f"\n{t.__name__}")
        try:
            t()
        except Exception as e:  # noqa: BLE001
            print(f"FAIL  {t.__name__} levantou {type(e).__name__}: {e}")
            FAILURES.append(t.__name__)
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        sys.exit(1)
    print(f"✓ {len(tests)} teste(s) ok")
