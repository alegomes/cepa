#!/usr/bin/env python3
"""Regression tests for the no-busy-wait hook.

No third-party deps — run with `python3 tests/test_no_busy_wait.py`.
Exits non-zero on the first failure.

Guards the biggest clock cost measured in this harness (2026-08-26): leads
polling the disk for a worker's file, and burn loops standing in for the
`sleep` the harness blocks. Between 19% and 52% of five real runs' wall clock.

The BLOCK cases are verbatim from the transcripts of session/drain-plan-0840,
session/todo-1413 and session/todo-21081818 — if the detector stops catching
one of them, the 150-minutes-per-run leak is back. The RELEASE cases guard the
other direction: quoted text is not shell (WEGO-2087), a real build is not a
wait, and a short sleep is not a stall.
"""

import importlib.util
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "common" / "hooks" / "no-busy-wait.py"


def load():
    spec = importlib.util.spec_from_file_location("no_busy_wait", str(HOOK))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# (label, command) — all verbatim from a real transcript, except where marked
BLOCKS = [
    ("sondagem por arquivo",
     'until [ -f api-rest/src/test/java/com/wego/acesso/api/rest/dto/'
     'CredencialHabilitadaResponse.java ]; do sleep 10; done'),
    ("sondagem por conteudo de build",
     'until grep -q "CredenciaisDoFuncionarioE2ETest" .claude/last-build.json; '
     'do sleep 20; done'),
    ("sondagem por git status",
     'until git status --short | grep -q "CofrePortFalhaGenuina"; do sleep 10; done'),
    ("sondagem de condicao ja verdadeira",
     'until [ -f /dev/null ]; do sleep 5; done; echo aguardando'),
    ("laco de queima como sleep improvisado",
     'for i in $(seq 1 6000); do git log --all --stat >/dev/null 2>&1; done; date'),
    ("laco contado com sleep no corpo",
     'for i in $(seq 1 60); do\n  if [ -f .claude/acceptance/WEGO-2112.yaml ]; '
     'then break; fi\n  sleep 10\ndone'),
    ("sleep longo solto",
     'sleep 60; git status --short | head -12'),
    ("while true", 'while true; do echo x; done'),  # synthetic
]

RELEASES = [
    ("build de verdade", './mvnw -pl bootstrap -am verify'),
    ("build longo com tee", './mvnw clean verify 2>&1 | tail -40'),
    ("texto citado nao e shell",
     'git commit -m "fix: remove o until/sleep do lead"'),
    ("comando dentro de echo",
     'echo "for i in $(seq 1 6000); do git log; done"'),
    ("sleep curto", 'sleep 2 && echo pronto'),
    ("laco pequeno sem sleep", 'for f in *.java; do wc -l "$f"; done'),
    ("until que termina sozinho", 'until git diff --quiet; do break; done'),
    ("leitura normal", "sed -n '1,50p' arquivo.md"),
    ("escape hatch", 'until curl -sf https://ci/status; do sleep 30; done  # espera-ok'),
]


def message_failures():
    """The refusal text itself, not only the decision (fb-20261110-5, 2026-11-22).

    A lead is a subagent: the notification of a worker it launched in the background goes to
    the session at the top, never to the lead. The old text told everyone to END THE TURN and
    wait for the notification, which leaves a lead idle until someone resumes it by hand. The
    proof of 2026-11-22 reverted the text and every other test stayed green; this is the guard.
    """
    import json
    import os
    import subprocess
    import tempfile

    payload = json.dumps({"tool_name": "Bash",
                          "tool_input": {"command": "until [ -f /tmp/x ]; do sleep 10; done"}})
    with tempfile.TemporaryDirectory() as home:
        r = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True,
                           text=True, env={**os.environ, "HOME": home}, timeout=30)
    msg = r.stderr
    out = []
    if r.returncode != 2:
        return [f"MENSAGEM: o hook devia bloquear com exit 2, saiu {r.returncode}"]
    if "run_in_background: false" not in msg:
        out.append("MENSAGEM: não manda o subagente delegar com `run_in_background: false`")
    if "subagente" not in msg or "NÃO chega a você" not in msg:
        out.append("MENSAGEM: não diz ao subagente que a notificação não chega a ele")
    if "REINVOCA você" in msg:
        out.append("MENSAGEM: voltou a prometer que a notificação REINVOCA quem delegou")
    if "ENCERRE O TURNO" in msg and (
            "sessão principal" not in msg
            or msg.index("sessão principal") > msg.index("ENCERRE O TURNO")):
        out.append("MENSAGEM: 'ENCERRE O TURNO' sem estar condicionado à sessão principal")
    return out


LOOP_CMD = "until grep -q X /tmp/f; do sleep 5; done"
WHILE_CMD = "while ! grep -q DONE /tmp/f; do sleep 5; done"


def monitor_failures():
    """The Monitor tool is the supported way to wait (fb-20261122-3, 2026-11-27).

    Measured: a Monitor call also fires the Bash-matcher hooks with a payload identical to
    a real Bash call, in parallel with (and ~30ms before) the Monitor-matcher hook, sharing
    its tool_use_id. The Monitor-matcher run leaves a marker; the Bash-shaped run waits a
    short grace for it before blocking.
    """
    import json
    import os
    import subprocess
    import tempfile
    import time

    out = []

    def env_for(d, grace="0.3"):
        return {**os.environ, "CEPA_MONITOR_MARK_DIR": d, "CEPA_MONITOR_GRACE": grace}

    def payload(tool, command, tid):
        inp = {"command": command, "description": "x"}
        if tool == "Monitor":
            inp["timeout_ms"] = 60000
        p = {"tool_name": tool, "tool_input": inp}
        if tid is not None:
            p["tool_use_id"] = tid
        return json.dumps(p)

    def run(pl, env):
        return subprocess.run([sys.executable, str(HOOK)], input=pl, capture_output=True,
                              text=True, env=env, timeout=30)

    # a. Monitor payload passes and writes the marker
    with tempfile.TemporaryDirectory() as d:
        r = run(payload("Monitor", LOOP_CMD, "toolu_A1"), env_for(d))
        if r.returncode != 0:
            out.append(f"MONITOR a: Monitor com until+sleep devia sair 0, saiu {r.returncode}")
        if not os.path.exists(os.path.join(d, "toolu_A1")):
            out.append("MONITOR a: o Monitor nao gravou o marcador")

    # b. real race order: Bash-shaped process first, Monitor-matcher ~80ms later
    with tempfile.TemporaryDirectory() as d:
        env = env_for(d, grace="3")
        t0 = time.monotonic()
        bash_proc = subprocess.Popen([sys.executable, str(HOOK)], stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     text=True, env=env)
        bash_proc.stdin.write(payload("Bash", LOOP_CMD, "toolu_B1"))
        bash_proc.stdin.close()
        time.sleep(0.08)
        rm = run(payload("Monitor", LOOP_CMD, "toolu_B1"), env)
        rc = bash_proc.wait(timeout=30)
        err = bash_proc.stderr.read()
        if rm.returncode != 0 or rc != 0:
            out.append(f"MONITOR b: corrida Bash-primeiro devia liberar (monitor={rm.returncode}, "
                       f"bash={rc}) {err[:80]!r}")
        if os.path.exists(os.path.join(d, "toolu_B1")):
            out.append("MONITOR b: o marcador devia ser consumido")
        if time.monotonic() - t0 > 2.5:
            out.append("MONITOR b: demorou demais para liberar")

    # c. real Bash, no marker -> blocked (also Bash with no tool_use_id)
    with tempfile.TemporaryDirectory() as d:
        r = run(payload("Bash", WHILE_CMD, "toolu_C1"), env_for(d, grace="0.2"))
        if r.returncode != 2:
            out.append(f"MONITOR c: Bash while+sleep sem marcador devia sair 2, saiu {r.returncode}")
        r = run(payload("Bash", WHILE_CMD, None), env_for(d, grace="0.2"))
        if r.returncode != 2:
            out.append(f"MONITOR c: Bash sem tool_use_id devia sair 2, saiu {r.returncode}")
        if "laço" not in r.stderr or "Monitor" not in r.stderr:
            out.append("MONITOR c: a mensagem de bloqueio deve citar o Monitor")

    # d. marker for A does not release B (and is left in place)
    with tempfile.TemporaryDirectory() as d:
        run(payload("Monitor", LOOP_CMD, "toolu_A2"), env_for(d))
        r = run(payload("Bash", LOOP_CMD, "toolu_B2"), env_for(d, grace="0.2"))
        if r.returncode != 2:
            out.append(f"MONITOR d: marcador de A liberou B (saiu {r.returncode})")

    # allowed Bash command pays no wait even with a long grace
    with tempfile.TemporaryDirectory() as d:
        t0 = time.monotonic()
        r = run(payload("Bash", "echo oi", "toolu_E1"), env_for(d, grace="30"))
        if r.returncode != 0 or time.monotonic() - t0 > 5:
            out.append("MONITOR: comando liberado nao devia esperar o marcador")

    # unit: id sanitising keeps markers inside the dir; old markers are pruned
    mod = load()
    if mod._safe_id("../../etc/passwd") != "etcpasswd":
        out.append(f"MONITOR: _safe_id nao sanitiza: {mod._safe_id('../../etc/passwd')!r}")
    with tempfile.TemporaryDirectory() as d:
        old = os.path.join(d, "velho")
        open(old, "w").close()
        os.utime(old, (time.time() - 7200, time.time() - 7200))
        mod.prune_markers(d)
        if os.path.exists(old):
            out.append("MONITOR: marcador com mais de 1h devia ser podado")

    # e. plugin.json registers the hook under both matchers
    plugin = json.loads((REPO / "common" / ".claude-plugin" / "plugin.json").read_text())
    for matcher in ("Bash", "Monitor"):
        cmds = [h["command"] for e in plugin["hooks"]["PreToolUse"] if e["matcher"] == matcher
                for h in e["hooks"]]
        if not any("no-busy-wait.py" in c for c in cmds):
            out.append(f"MONITOR e: no-busy-wait nao esta registrado no matcher {matcher}")
    return out


def main():
    mod = load()
    failures = message_failures() + monitor_failures()

    for label, cmd in BLOCKS:
        if mod.blocks(cmd) is None:
            failures.append(f"DEVIA BLOQUEAR ({label}): {cmd[:70]!r}")

    for label, cmd in RELEASES:
        r = mod.blocks(cmd)
        if r is not None:
            failures.append(f"DEVIA LIBERAR ({label}): {cmd[:70]!r} — pegou {r[0]}")

    if failures:
        for f in failures:
            print("FAIL:", f, file=sys.stderr)
        print(f"\n{len(failures)} falha(s) de {len(BLOCKS) + len(RELEASES)} casos",
              file=sys.stderr)
        return 1

    print(f"ok — {len(BLOCKS)} bloqueios e {len(RELEASES)} liberações conferidos, "
          "o texto do bloqueio manda o subagente esperar no mesmo turno, "
          "e o Monitor passa")
    return 0


if __name__ == "__main__":
    sys.exit(main())
