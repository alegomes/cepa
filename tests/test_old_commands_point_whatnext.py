#!/usr/bin/env python3
"""proximo-passo-sem-fila CS-12: the old commands point at /common:whatnext at the dead end.

- `cepa-intent state` in the `empty` state (no session intent, not a cepa-until run)
  carries `/common:whatnext` in its sentence; the run branch is unchanged on purpose.
- `common/commands/next.md` says "rode /common:whatnext" in the finished-queue
  paragraph and in the absent-queue block (bounded to those passages), and the
  absent-queue block keeps the rule against manufacturing an order.
- `common/commands/whereami.md` quotes the program's `empty` sentence without drifting.

No third-party deps - run with `python3 tests/test_old_commands_point_whatnext.py`.
"""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from _isolated_telemetry import isolate
isolate()

REPO = Path(__file__).resolve().parent.parent
PLUGIN_ROOT = REPO / "common"
CMDS = PLUGIN_ROOT / "commands"
BIN = PLUGIN_ROOT / "bin" / "cepa-intent"
WHATNEXT = "/common:whatnext"
SENTENCE = "Diga o propósito e eu proponho o plano"

FAILURES = []


def check(name, cond, detail=""):
    if cond:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name}  {detail}")
        FAILURES.append(name)


def state(cwd, run=None):
    env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(PLUGIN_ROOT),
           "CLAUDE_CODE_SESSION_ID": "sess-A"}
    env.pop("CEPA_RUN", None)
    env.pop("CEPA_UNTIL_RUN", None)
    if run:
        env["CEPA_RUN"] = run
    return subprocess.run(["python3", str(BIN), "state"], cwd=cwd, env=env,
                          capture_output=True, text=True, timeout=60)


def passage(txt, start, end):
    i = txt.find(start)
    if i < 0:
        return ""
    j = txt.find(end, i)
    return txt[i:j if j >= 0 else len(txt)]


def main():
    with tempfile.TemporaryDirectory() as t:
        r = Path(t) / "vazio"
        r.mkdir()
        subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
        out = state(r)
        lines = out.stdout.splitlines()
        check("empty: sai 0", out.returncode == 0, out.stderr)
        check("empty: 1ª linha é o estado", bool(lines) and lines[0] == "state: empty", out.stdout)
        check("empty: a frase cita /common:whatnext",
              any(SENTENCE in l and WHATNEXT in l for l in lines), out.stdout)
        check("empty: não cria o arquivo", not (r / ".claude" / "session-intent").exists())
        out = state(r, run="2026-12-04-2123")
        check("rodada: ainda delega ao /common:next", "/common:next" in out.stdout, out.stdout)
        check("rodada: não menciona /common:whatnext", WHATNEXT not in out.stdout, out.stdout)

    nxt = (CMDS / "next.md").read_text(encoding="utf-8")
    fin = passage(nxt, "If everything is `done` and no human debt is open", "\n\n")
    check("next.md: parágrafo da fila terminada existe", bool(fin))
    check("next.md: fila terminada cita /common:whatnext", WHATNEXT in fin, fin)
    check("next.md: fila terminada não indica /common:queue", "/common:queue" not in fin, fin)
    absent = passage(nxt, "**No plan file anywhere", "\n### ")
    check("next.md: bloco da fila ausente existe", bool(absent))
    check("next.md: fila ausente cita /common:whatnext", WHATNEXT in absent, absent)
    check("next.md: fila ausente mantém a regra de não fabricar ordem",
          "Don't manufacture" in absent, absent)

    wai = (CMDS / "whereami.md").read_text(encoding="utf-8")
    i = wai.find("**`empty`**")
    seg = " ".join(wai[i:i + 500].split()) if i >= 0 else ""
    check("whereami.md: a frase do empty cita /common:whatnext",
          SENTENCE in seg and WHATNEXT in seg, seg)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s)")
        return 1
    print("all ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
