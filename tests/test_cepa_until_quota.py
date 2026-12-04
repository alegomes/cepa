#!/usr/bin/env python3
"""`cepa-until` facing the account's 5h quota.

## Why it exists

On 2026-09-17 the WEGO queue hit the usage ceiling at 01:00, with reset at 3:20 and
window until 06:17. The supervisor stopped there: ~3h of window unused, and WEGO-2291
cut in the middle lost what it had already done. Two rules were born from it, and this
file proves both:

  - hit the ceiling and the reset fits in the window → waits for the reset and resumes the SAME
    item, without blaming the item nor spending its turn;
  - the 5h quota does not hold the next item → waits for the reset BEFORE
    starting, instead of starting an item that will be cut in the middle.

The fake `claude` prints the stream-json `rate_limit_event` in the real format,
copied from an execution of `claude` 2.1.276 on 2026-09-18.

Run: python3 tests/test_cepa_until_quota.py
"""

import importlib.machinery
import importlib.util
import json
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, fake_claude, item, ledger_of, build_repo, run_until, warm_up)

FAILURES = []

# Wait of 1s after the reset, instead of 2min: the case measures the decision, not
# the patience.
MARGIN = {"CEPA_RUN_RESET_MARGIN": "1"}


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def load_module():
    loader = importlib.machinery.SourceFileLoader("cepa_until", str(CEPA_UNTIL))
    spec = importlib.util.spec_from_loader("cepa_until", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


# Code of the fake `claude`: prints a `rate_limit_event` in the real format.
EVENT = (
    "def evento(uso, reset, status='allowed'):\n"
    "    print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {\n"
    "        'status': status, 'resetsAt': reset, 'rateLimitType': 'five_hour',\n"
    "        'isUsingOverage': False, 'unifiedWindows': {\n"
    "            'five_hour': {'utilization': uso, 'resetsAt': reset},\n"
    "            'seven_day': {'utilization': 0.6, 'resetsAt': reset + 400000}}},\n"
    "        'uuid': 'u', 'session_id': 's'}), flush=True)\n"
    "def resultado(texto, erro=False):\n"
    "    print(json.dumps({'type': 'result', 'subtype': 'success',\n"
    "        'is_error': erro, 'result': texto}), flush=True)\n"
    "N = len(open(os.environ['FAKE_CHAMADAS']).read().splitlines())\n"
)

CEILING_TEXT = "You've hit your session limit · resets 3:20am"


def plan_of(root):
    return root / ".claude" / "programs" / "fila" / "plan.yaml"


def status(plan):
    return {it["id"]: it["status"]
            for it in yaml.safe_load(plan.read_text())["items"]}


def run_end(root):
    return [e for e in ledger_of(root) if e.get("evento") == "run_end"][0]


# ── O1: hit the ceiling, waits for the reset ────────────────────────────────

def test_hit_the_ceiling_waits_for_the_reset_and_resumes_the_same_item():
    """The case of the night of 2026-09-17, with the reset at 2s instead of 2h20."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        body = EVENT + (
            "if N == 1:\n"
            "    evento(1.0, int(time.time()) + 2, 'rejected')\n"
            f"    resultado({CEILING_TEXT!r}, True)\n"
            "    sys.exit(1)\n"
            "evento(0.02, int(time.time()) + 18000)\n"
            "if N >= 3:\n"
            "    marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        start = time.monotonic()
        # The 2nd attempt really fails and the 3rd closes. With a ceiling of 2 per item,
        # this only works if the attempt cut by the ceiling did NOT count: otherwise the
        # 2nd's failure would already be the last time and a1 would become `blocked`.
        p, calls = run_until(root, binv, plan_of(root),
                           ["--for", "2h", "--attempts-per-item", "2"],
                           extra_env=MARGIN)
        spent = time.monotonic() - start
        starts = [e["id"] for e in ledger_of(root) if e.get("evento") == "item_start"]
        check("o a1 foi retomado depois do reset",
              starts == ["a1", "a1", "a1", "a2"], str(starts))
        check("...e fechou, não virou `blocked`",
              status(plan_of(root)) == {"a1": "done", "a2": "done"},
              str(status(plan_of(root))))
        check("...o supervisor dormiu até o reset", spent >= 2, f"{spent:.1f}s")
        ev = [e for e in ledger_of(root) if e.get("evento") == "limite_de_uso"]
        check("...o registro diz que esperou", ev and ev[0].get("espera") is True,
              str(ev))
        end = run_end(root)
        check("...e o run acaba pela fila; só a falha real foi contada",
              end["motivo"] == "end-of-queue" and end["sem_progresso"] == 1
              and end["esperas_de_cota"] == 1, str(end))
        check("...o relatório lista a espera",
              "5h quota waits (1)" in p.stdout, p.stdout[-600:])


def test_reset_outside_the_window_stops_instead_of_waiting():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        body = EVENT + (
            "evento(1.0, int(time.time()) + 5 * 3600, 'rejected')\n"
            f"resultado({CEILING_TEXT!r}, True)\n"
            "sys.exit(1)\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        check("uma tentativa só", len(calls) == 1, f"{len(calls)}x")
        end = run_end(root)
        check("...parou com motivo limite-de-uso",
              end["motivo"] == "limite-de-uso", str(end))
        check("...dizendo que o reset não cabe na janela",
              "does not leave the minimum reserve" in (end.get("detalhe") or ""),
              end.get("detalhe"))
        check("...e o item segue pendente",
              status(plan_of(root))["a1"] == "pending")


def test_three_cutoffs_in_a_row_end_the_run():
    """A reset that does not lift the ceiling would make the supervisor wait the whole
    night in cycles. Three cuts in a row without progress end it."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        body = EVENT + (
            "evento(1.0, int(time.time()) + 1, 'rejected')\n"
            f"resultado({CEILING_TEXT!r}, True)\n"
            "sys.exit(1)\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        check("três tentativas e para", len(calls) == 3, f"{len(calls)}x")
        end = run_end(root)
        check("...com o motivo dizendo que o reset não levanta o teto",
              end["motivo"] == "limite-de-uso"
              and "is not lifting" in (end.get("detalhe") or ""), str(end))
        check("...e o item NÃO foi bloqueado pelo teto de tentativas",
              status(plan_of(root))["a1"] == "pending",
              str(status(plan_of(root))))


def test_item_that_closes_between_cutoffs_resets_the_count():
    """On a long night the quota hits several times, with items closing between one
    reset and another. "Three cuts in a row" is without progress BETWEEN them: without
    the reset to zero, the night's 3rd cut would end the window as if the reset did not
    lift the ceiling. Sequence: cut, cut, a1 closes, cut, a2 closes —
    without the reset to zero, the cut of the 4th call is already the 3rd and the run stops there."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        body = EVENT + (
            "if N in (1, 2, 4):\n"
            "    evento(1.0, int(time.time()) + 1, 'rejected')\n"
            f"    resultado({CEILING_TEXT!r}, True)\n"
            "    sys.exit(1)\n"
            "evento(0.02, int(time.time()) + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        check("as 5 chamadas aconteceram", len(calls) == 5, f"{len(calls)}x")
        end = run_end(root)
        check("...o run acaba pela fila, não pelo teto",
              end["motivo"] == "end-of-queue" and end["esperas_de_cota"] == 3,
              str(end))
        check("...e os dois itens fecharam",
              status(plan_of(root)) == {"a1": "done", "a2": "done"},
              str(status(plan_of(root))))


def test_prose_about_the_ceiling_mid_stream_is_not_a_ceiling():
    """In stream-json the text of all turns goes to the log. An agent that
    QUOTES the message in a middle turn is not the exhausted account."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        body = EVENT + (
            "evento(0.3, int(time.time()) + 18000)\n"
            "print(json.dumps({'type': 'assistant', 'message': {'content': [\n"
            f"    {{'type': 'text', 'text': {CEILING_TEXT!r}}}]}}}}))\n"
            "resultado('terminei sem fechar o item')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        end = run_end(root)
        check("a citação não vira teto de uso",
              end["limite_de_uso"] == 0 and end["sem_progresso"] >= 1, str(end))


# ── O2: does not start an item the quota does not hold ──────────────────────

def test_pause_before_the_item_the_quota_cannot_hold():
    """a1 launches at 50%, a2 at 75%: an item costs 25 points. The 75% reading
    is from a2's launch, so it does not yet include a2: the projection for a3
    is 75 + 25 + 25 = 125%, and a3 waits for the reset. Adding the cost only once
    would give 100% and a3 would launch only to be cut in the middle."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
        # The reset is born at the 1st call of the fake `claude`, not at the start of the test:
        # with the clock started before git init and the launch, a slow machine
        # let the reset pass before a3 and the case measured something else.
        reset_guard = Path(tmp) / "reset"
        body = EVENT + (
            f"G = {str(reset_guard)!r}\n"
            "if N == 1: open(G, 'w').write(str(int(time.time()) + 10))\n"
            "R = int(open(G).read())\n"
            "if N == 1: evento(0.5, R)\n"
            "elif N == 2: evento(0.75, R)\n"
            "else: evento(0.05, R + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        ev = ledger_of(root)
        order = [e["evento"] + (":" + e["id"] if "id" in e else "") for e in ev
                 if e["evento"] in ("item_start", "pausa_de_cota")]
        check("a pausa veio antes do a3, e só dele",
              order == ["item_start:a1", "item_start:a2", "pausa_de_cota",
                        "item_start:a3"], str(order))
        a3 = [e for e in ev if e.get("evento") == "item_start" and e["id"] == "a3"]
        check("...o a3 só largou depois do reset",
              a3 and datetime.fromisoformat(a3[0]["quando"]).timestamp()
              >= int(reset_guard.read_text()),
              str(a3))
        pause = [e for e in ev if e["evento"] == "pausa_de_cota"]
        check("...o registro guarda uso e custo medido",
              pause and pause[0]["uso"] == 0.75
              and abs(pause[0]["custo_item"] - 0.25) < 1e-9, str(pause))
        check("...e os três fecharam",
              set(status(plan_of(root)).values()) == {"done"},
              str(status(plan_of(root))))


def test_ample_quota_does_not_pause():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
        body = EVENT + (
            f"R = {int(time.time()) + 18000}\n"
            "evento(0.1 * N, R)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        ev = ledger_of(root)
        check("nenhuma pausa com a cota em 10-30%",
              not [e for e in ev if e["evento"] == "pausa_de_cota"], str(ev))
        check("...e os três rodaram", len(calls) == 3, f"{len(calls)}x")


def test_pause_that_does_not_fit_the_window_starts_anyway():
    """Reset outside the window: stopping would leave the whole window unused (19:45 of
    2026-09-18, 24% of quota and 1h35 left). The cut in the middle is recoverable,
    so the item starts, with a warning and a record."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
        # A single reset, fixed here: computed at each call, two calls in
        # different seconds gave different resets, the item's cost was not
        # computed and the case started measuring something else (seen on 2026-09-18).
        body = EVENT + (
            f"R = {int(time.time()) + 3 * 3600}\n"
            "evento(0.5 if N == 1 else 0.8, R)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        check("o a3 começou assim mesmo", len(calls) == 3, f"{len(calls)}x")
        end = run_end(root)
        check("...o run terminou pela fila, com 1 item apertado",
              end["motivo"] == "end-of-queue" and end["cota_apertada"] == 1,
              str(end))
        tight = [e for e in ledger_of(root) if e.get("evento") == "cota_apertada"]
        check("...o registro nomeia o item e o uso",
              len(tight) == 1 and tight[0]["id"] == "a3"
              and tight[0]["uso"] == 0.8, str(tight))
        check("...a tela avisou antes e listou no fim",
              "starting anyway" in p.stdout
              and "quota tight at the start (1," in p.stdout,
              p.stdout[-600:])
        check("...e o a3 fechou", status(plan_of(root))["a3"] == "done")


def test_without_history_quota_above_90_starts_if_the_reset_does_not_fit():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        body = EVENT + (
            "evento(0.95, int(time.time()) + 3 * 3600)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                           extra_env=MARGIN)
        check("os dois rodaram: sem histórico e acima de 90%, mas o reset "
              "(3h) não cabe na janela (2h)", len(calls) == 2,
              f"{len(calls)}x")
        check("...com o a2 registrado como apertado",
              run_end(root)["cota_apertada"] == 1, str(run_end(root)))


def test_subprocess_runs_in_stream_json():
    """Without stream-json there is no `rate_limit_event`, and the quota rule goes blind."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        binv = fake_claude(tmp, "marca(primeiro_pendente(), status='done')")
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"])
        args = calls[0] if calls else []
        check("o `claude` recebe --output-format stream-json --verbose",
              "stream-json" in args and "--verbose" in args
              and args[args.index("--output-format") + 1] == "stream-json",
              str(args))


# ── reset time as text ──────────────────────────────────────────────────────

def test_reset_time_as_text():
    m = load_module()
    now = datetime(2026, 9, 18, 1, 0)
    check("3:20am à 01:00 é hoje",
          m.reset_time("resets 3:20am", now) == datetime(2026, 9, 18, 3, 20))
    check("8pm às 21:00 é amanhã",
          m.reset_time("resets 8pm", datetime(2026, 9, 18, 21, 0))
          == datetime(2026, 9, 19, 20, 0))
    check("12:30pm é meio-dia e meia",
          m.reset_time("resets 12:30pm", now) == datetime(2026, 9, 18, 12, 30))
    check("reset de 5min atrás é o de agora, não o de amanhã",
          m.reset_time("resets 3:20am", datetime(2026, 9, 18, 3, 25))
          == datetime(2026, 9, 18, 3, 20))
    check("com data na frente (teto semanal) não vira horário",
          m.reset_time("resets Sep 22, 4pm", now) is None)
    check("com fuso entre parênteses vira horário",
          m.reset_time("resets 3:20am (America/Sao_Paulo)", now) is not None)
    check("hora impossível não vira horário",
          m.reset_time("resets 13:00pm", now) is None)


def test_item_cost_only_compares_the_same_window():
    m = load_module()
    check("dois pares na mesma janela: o maior salto",
          abs(m.item_cost([(0.1, 1), (0.3, 1), (0.35, 1)]) - 0.2) < 1e-9)
    check("par que atravessa o reset não conta",
          m.item_cost([(0.9, 1), (0.05, 2)]) is None)
    check("uma leitura só: sem custo", m.item_cost([(0.5, 1)]) is None)


# ── herdr: the pane keeps `working` during a quota pause (CS-2) ─────────────

HERDR_HEAD = ["pane", "report-agent", "w9:p9", "--source", "cepa-until",
              "--agent", "cepa-until", "--state", "working"]


# A margin of 60 s, not MARGIN's 1 s: with 1 s the reset and the resume time share
# the same HH:MM (except across a minute turn), and a message showing the reset
# instead of the resume time would pass. 60 s always moves the minute.
HERDR_MARGIN = 60


def herdr_env(tmp):
    """A fake `herdr` that appends {"t": when, "argv": argv} as JSON to a log.
    Returns (env, log)."""
    herdr = Path(tmp) / "herdr"
    log = Path(tmp) / "herdr.log"
    herdr.write_text(f"#!{sys.executable}\n"
                     "import sys, json, time\n"
                     "if sys.argv[1:] == ['--warmup']: sys.exit(0)\n"
                     f"open({str(log)!r}, 'a').write(json.dumps("
                     "{'t': time.time(), 'argv': sys.argv[1:]}) + '\\n')\n")
    herdr.chmod(0o755)
    warm_up(herdr)
    return ({"CEPA_RUN_RESET_MARGIN": str(HERDR_MARGIN), "HERDR_ENV": "1",
             "HERDR_PANE_ID": "w9:p9", "HERDR_BIN_PATH": str(herdr)}, log)


def herdr_messages(log):
    """[(state-head ok, message, seq, epoch sent)] per report, in order."""
    out = []
    lines = log.read_text().splitlines() if log.exists() else []
    # CS-3: the run ends with one `release-agent` line; it is not a report.
    if lines and json.loads(lines[-1])["argv"][1] == "release-agent":
        lines = lines[:-1]
    for line in lines:
        e = json.loads(line)
        a = e["argv"]
        msg = a[a.index("--message") + 1] if "--message" in a else None
        seq = int(a[a.index("--seq") + 1]) if "--seq" in a else None
        out.append((a[:len(HERDR_HEAD)] == HERDR_HEAD, msg, seq, e["t"]))
    return out


def check_pause_report(label, reports, before, wake_ts, after):
    """`wake_ts` is the resume epoch the supervisor recorded: the pause message must
    carry its HH:MM and be sent BEFORE it, i.e. during the wait, not after."""
    paused_hhmm = datetime.fromtimestamp(wake_ts).strftime("%H:%M")
    msgs = [r[1] for r in reports]
    check(f"herdr ({label}): todo relatório é `working` como cepa-until",
          reports and all(r[0] for r in reports), str(reports))
    pauses = [i for i, m in enumerate(msgs) if m and "paused" in m]
    check(f"herdr ({label}): um relatório de pausa", len(pauses) == 1, str(msgs))
    if len(pauses) != 1:
        return
    i = pauses[0]
    check(f"herdr ({label}): a pausa diz até quando ({paused_hhmm})",
          paused_hhmm in msgs[i], msgs[i])
    check(f"herdr ({label}): a pausa vem depois do relatório de {before!r}",
          i >= 1 and msgs[i - 1] == before, str(msgs))
    check(f"herdr ({label}): ...e antes do relatório de {after!r}",
          i + 1 < len(msgs) and msgs[i + 1] == after, str(msgs))
    sent = reports[i][3]
    check(f"herdr ({label}): a pausa sai durante a espera, antes da retomada",
          sent < wake_ts - 1, f"enviada {sent:.1f}, retomada {wake_ts:.1f}")
    seqs = [r[2] for r in reports]
    check(f"herdr ({label}): --seq estritamente crescente",
          all(x < y for x, y in zip(seqs, seqs[1:])), str(seqs))


def test_herdr_keeps_working_and_says_until_when_during_the_pause_before_an_item():
    """CS-2 of docs/spec/herdr-agent-status.md, the pause `quota_pause` decides
    before a3 (same quota readings as test_pause_before_the_item_the_quota_cannot_hold):
    herdr gets a `working` report saying it is paused and the resume time, between
    a2's report and a3's."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2"), item("a3")])
        reset_guard = Path(tmp) / "reset"
        body = EVENT + (
            f"G = {str(reset_guard)!r}\n"
            "if N == 1: open(G, 'w').write(str(int(time.time()) + 10))\n"
            "R = int(open(G).read())\n"
            "if N == 1: evento(0.5, R)\n"
            "elif N == 2: evento(0.75, R)\n"
            "else: evento(0.05, R + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        env, log = herdr_env(tmp)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"], extra_env=env)
        pause = [e for e in ledger_of(root) if e["evento"] == "pausa_de_cota"]
        check("herdr (antes do item): houve a pausa", len(pause) == 1, str(pause))
        if pause:
            wake = datetime.fromisoformat(pause[0]["acorda"]).timestamp()
            check("herdr (antes do item): retomada = reset + margem",
                  abs(wake - datetime.fromisoformat(pause[0]["reset"]).timestamp()
                      - HERDR_MARGIN) < 1, str(pause))
            check_pause_report("antes do item", herdr_messages(log),
                               "fila: item 2/3 a2", wake, "fila: item 3/3 a3")


def test_herdr_keeps_working_and_says_until_when_after_hitting_the_ceiling():
    """CS-2, the other 5h quota pause: the item was cut by the usage ceiling and the
    supervisor waits for the reset to resume the SAME item. herdr gets the pause,
    with the resume time, between the cut attempt's report and the retry's."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        # The announced reset is 55 s in the PAST: with the 60 s margin the resume is
        # 5 s ahead, so the test waits 5 s instead of 62 and the reset and resume
        # HH:MM still differ. The supervisor only requires the resume to be ahead.
        body = EVENT + (
            "if N == 1:\n"
            f"    evento(1.0, int(time.time()) - {HERDR_MARGIN - 5}, 'rejected')\n"
            f"    resultado({CEILING_TEXT!r}, True)\n"
            "    sys.exit(1)\n"
            "evento(0.02, int(time.time()) + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        env, log = herdr_env(tmp)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"], extra_env=env)
        cut = [e for e in ledger_of(root) if e["evento"] == "limite_de_uso"]
        check("herdr (teto): houve a espera", cut and cut[0].get("espera") is True,
              str(cut))
        if cut and cut[0].get("reset_em"):
            wake = (datetime.fromisoformat(cut[0]["reset_em"]).timestamp()
                    + HERDR_MARGIN)
            check_pause_report("teto", herdr_messages(log),
                               "fila: item 1/1 a1", wake, "fila: item 1/1 a1")


# ── the cap of ONE model is not the account's ──────────────────────────────

# Real event and text of 2026-11-17 (run until-todas-as-filas/2026-11-17-1056):
# the Fable sub-limit rejected, the week itself at 90% and still allowed.
MODEL_EVENT = (
    "def evento_modelo(reset):\n"
    "    print(json.dumps({'type': 'rate_limit_event', 'rate_limit_info': {\n"
    "        'status': 'rejected', 'resetsAt': reset,\n"
    "        'rateLimitType': 'seven_day_overage_included', 'isUsingOverage': False,\n"
    "        'unifiedWindows': {\n"
    "            'seven_day': {'utilization': 0.9, 'resetsAt': reset,\n"
    "                          'status': 'allowed_warning'},\n"
    "            'seven_day_overage_included': {'utilization': 1, 'resetsAt': reset,\n"
    "                                           'status': 'rejected'}}},\n"
    "        'uuid': 'u', 'session_id': 's'}), flush=True)\n"
)
FABLE_TEXT = ("You've hit your Fable limit · resets 4pm (America/Sao_Paulo). "
              "Switch to another model, or manage usage credits at "
              "claude.ai/settings/usage")

# First call: the Fable cap with the reset 1h away. Afterwards: closes the item
# only when it runs with `--model opus`.
FABLE_BODY = EVENT + MODEL_EVENT + (
    "if N == 1:\n"
    "    evento_modelo(int(time.time()) + 3600)\n"
    f"    resultado({FABLE_TEXT!r}, True)\n"
    "    sys.exit(1)\n"
    "evento(0.02, int(time.time()) + 18000)\n"
    "if '--model' in ARGS and ARGS[ARGS.index('--model') + 1] == 'opus':\n"
    "    marca(primeiro_pendente(), status='done')\n")


def test_model_cap_switches_to_the_fallback_model_without_waiting():
    """2026-11-17: "You've hit your Fable limit" and the run slept until 16:02 with
    9% of the week free for the other models. A model's own cap switches the
    item sessions to `--fallback-model` (default opus) and resumes at once."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1"), item("a2")])
        binv = fake_claude(tmp, FABLE_BODY)
        start = time.monotonic()
        p, calls = run_until(root, binv, plan_of(root),
                             ["--for", "2h", "--attempts-per-item", "1"],
                             extra_env=MARGIN)
        spent = time.monotonic() - start
        check("não dormiu até o reset de 1h", spent < 60, f"{spent:.1f}s")
        models = [c[c.index("--model") + 1] if "--model" in c else None
                  for c in calls]
        check("1ª sessão no modelo padrão, as seguintes com --model opus",
              models == [None, "opus", "opus"], str(models))
        check("a1 e a2 fecham done; a tentativa cortada não gastou a vez do a1",
              status(plan_of(root)) == {"a1": "done", "a2": "done"},
              str(status(plan_of(root))))
        ev = [e for e in ledger_of(root) if e.get("evento") == "limite_de_modelo"]
        check("o registro diz qual modelo bateu e para qual trocou",
              ev and ev[0].get("modelo") == "Fable"
              and ev[0].get("troca_para") == "opus", str(ev))
        check("a tela nomeia o limite do Fable, não o da conta",
              "FABLE USAGE CAP" in p.stdout and "ACCOUNT USAGE CAP" not in p.stdout,
              p.stdout[-800:])


def test_model_cap_with_fallback_off_waits_and_names_the_model():
    """`--fallback-model off` keeps the old behavior (wait for the reset), and the
    screen still says which cap it was."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        body = EVENT + MODEL_EVENT + (
            "if N == 1:\n"
            "    evento_modelo(int(time.time()) + 2)\n"
            f"    resultado({FABLE_TEXT!r}, True)\n"
            "    sys.exit(1)\n"
            "evento(0.02, int(time.time()) + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        start = time.monotonic()
        p, calls = run_until(root, binv, plan_of(root),
                             ["--for", "2h", "--fallback-model", "off"],
                             extra_env=MARGIN)
        spent = time.monotonic() - start
        check("off: esperou o reset", spent >= 2, f"{spent:.1f}s")
        check("off: nenhuma sessão com --model",
              all("--model" not in c for c in calls), str(calls))
        check("off: a tela diz FABLE USAGE CAP", "FABLE USAGE CAP" in p.stdout,
              p.stdout[-800:])


def test_fallback_model_capped_too_waits_for_the_reset():
    """The fallback model hitting its own cap does not switch again: it waits."""
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        body = EVENT + MODEL_EVENT + (
            "if N == 1:\n"
            "    evento_modelo(int(time.time()) + 2)\n"
            f"    resultado({FABLE_TEXT!r}, True)\n"
            "    sys.exit(1)\n"
            "if N == 2:\n"
            "    evento_modelo(int(time.time()) + 2)\n"
            "    resultado(\"You've hit your Opus limit · resets 4pm\", True)\n"
            "    sys.exit(1)\n"
            "evento(0.02, int(time.time()) + 18000)\n"
            "marca(primeiro_pendente(), status='done')\n")
        binv = fake_claude(tmp, body)
        p, calls = run_until(root, binv, plan_of(root), ["--for", "2h"],
                             extra_env=MARGIN)
        trocas = [e for e in ledger_of(root) if e.get("evento") == "limite_de_modelo"]
        esperas = [e for e in ledger_of(root) if e.get("evento") == "limite_de_uso"]
        check("trocou uma vez só", len(trocas) == 1, str(trocas))
        check("o limite do Opus virou espera", len(esperas) == 1, str(esperas))
        check("a1 fechou depois", status(plan_of(root)) == {"a1": "done"},
              str(status(plan_of(root))))


def test_model_limit_reads_the_model_name():
    mod = load_module()
    res = lambda t: json.dumps({"type": "result", "result": t})  # noqa: E731
    check("Fable", mod.model_limit(res(FABLE_TEXT)) == "Fable")
    check("session é da conta", mod.model_limit(res(CEILING_TEXT)) is None)
    check("weekly é da conta",
          mod.model_limit(res("You've hit your weekly limit · resets Nov 20")) is None)
    check("sem limite", mod.model_limit(res("all good")) is None)


# ── weekly_limit: one case per signal ──────────────────────────────────────

def test_weekly_limit_signals():
    import json
    from datetime import timedelta
    m = load_module()
    now = datetime.now()
    plain = "limit reached \u00b7 resets 9pm"

    def event(status, kind):
        return json.dumps({"type": "rate_limit_event", "rate_limit_info": {
            "status": status, "rateLimitType": kind, "resetsAt": 1}})

    def result(text):
        return json.dumps({"type": "result", "subtype": "success",
                           "is_error": False, "result": text})

    check("reset 6h adiante, sem palavra nem data: semanal",
          m.weekly_limit(plain, "9pm", now + timedelta(hours=6)) is True)
    check("reset 1h adiante: não é semanal",
          m.weekly_limit(plain, "9pm", now + timedelta(hours=1)) is False)
    check("reset 4h59 adiante (fronteira): não é semanal",
          m.weekly_limit(plain, "9pm", now + timedelta(hours=4, minutes=59)) is False)
    check("palavra weekly sozinha: semanal",
          m.weekly_limit("You've hit your weekly limit \u00b7 resets 4pm", "4pm",
                         now + timedelta(hours=1)) is True)
    check("reset com data sozinho: semanal",
          m.weekly_limit("limit reached \u00b7 resets Nov 30, 4pm", "Nov 30, 4pm",
                         None) is True)
    check("limite sem reset nem palavra: não é semanal",
          m.weekly_limit("You've hit your usage limit", None, None) is False)
    soon = now + timedelta(hours=1)
    check("rate_limit_event rejected seven_day: semanal",
          m.weekly_limit(event("rejected", "seven_day"), None, soon) is True)
    check("rate_limit_event rejected five_hour: não é semanal",
          m.weekly_limit(event("rejected", "five_hour"), None, soon) is False)
    check("rate_limit_event allowed seven_day: não é semanal",
          m.weekly_limit(event("allowed", "seven_day"), None, soon) is False)
    check("prosa com 'weekly' longe da frase de limite: não é semanal",
          m.weekly_limit(result("the weekly report is done. limit reached \u00b7 resets 3pm"),
                         "3pm", soon) is False)
    check("palavra weekly ANTES da frase de limite: semanal",
          m.weekly_limit("Weekly limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("7-day ANTES da frase de limite: semanal",
          m.weekly_limit("7-day limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("weekly na mesma linha, mas a mais de 24 caracteres da frase: não é semanal",
          m.weekly_limit("weekly report saved to disk and then more words here "
                         "limit reached \u00b7 resets 4pm", "4pm", soon) is False)
    check("weekly summary antes de 'session limit': não é semanal",
          m.weekly_limit("Your weekly summary is ready, you've hit your session limit "
                         "\u00b7 resets 4pm", "4pm", soon) is False)
    check("weekly sozinho na linha antes da frase de limite: semanal",
          m.weekly_limit("weekly\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("Weekly com \\r\\n e indenta\u00e7\u00e3o antes da frase de limite: semanal",
          m.weekly_limit("Weekly\r\n  limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("7-day sozinho na linha antes da frase de limite: semanal",
          m.weekly_limit("7-day\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("seven-day sozinho na linha antes da frase de limite: semanal",
          m.weekly_limit("seven-day\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("weekly: com dois-pontos e quebra de linha antes da frase de limite: semanal",
          m.weekly_limit("weekly:\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("weekly \u2014 com travess\u00e3o e quebra de linha antes da frase de limite: semanal",
          m.weekly_limit("weekly \u2014\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("weekly \u2013 com meia-risca e quebra de linha antes da frase de limite: semanal",
          m.weekly_limit("weekly \u2013\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("weekly - com h\u00edfen e quebra de linha antes da frase de limite: semanal",
          m.weekly_limit("weekly -\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("Seven day (com espa\u00e7o) sozinho na linha antes da frase de limite: semanal",
          m.weekly_limit("Seven day\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("7 day (com espa\u00e7o) sozinho na linha antes da frase de limite: semanal",
          m.weekly_limit("7 day\nlimit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("7 day (com espa\u00e7o) na mesma linha da frase de limite: semanal",
          m.weekly_limit("7 day limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("seven day (com espa\u00e7o) na mesma linha da frase de limite: semanal",
          m.weekly_limit("seven day limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    check("seven-day na mesma linha da frase de limite: semanal",
          m.weekly_limit("seven-day limit reached \u00b7 resets 4pm", "4pm", soon) is True)
    for form in ("seven day", "seven-day", "7 day", "7-day"):
        check(f"'{form}' dentro da frase \"You've hit your ... limit\": semanal",
              m.weekly_limit(f"You've hit your {form} limit \u00b7 resets 4pm", "4pm",
                             soon) is True)
    check("weekly na linha anterior mas n\u00e3o adjacente: n\u00e3o \u00e9 semanal",
          m.weekly_limit("weekly report\nlimit reached \u00b7 resets 4pm", "4pm",
                         soon) is False)
    check("weekly. com fim de frase entre a palavra e a frase de limite: n\u00e3o \u00e9 semanal",
          m.weekly_limit("weekly.\nlimit reached \u00b7 resets 4pm", "4pm", soon) is False)


def main():
    print("cepa-until — cota de 5h da conta\n")
    for given_name, fn in sorted(globals().items()):
        if given_name.startswith("test_") and callable(fn):
            print(f"{given_name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
