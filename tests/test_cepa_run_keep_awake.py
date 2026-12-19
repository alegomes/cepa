#!/usr/bin/env python3
"""cepa-run — keeps the Mac awake and warns on battery (fb-20261217-3).

In run cepa/2026-12-16-0639 the Mac slept on battery: the full build took
13502 s of wall clock for 5088 s counted. Contract guarded here:

  - with `caffeinate` on the PATH, the run calls it as `caffeinate -i -w <pid>`,
    where <pid> is the supervisor's own pid (the one `run_start` records), so
    caffeinate ends with the run;
  - with `pmset -g batt` saying 'Battery Power', the screen carries the warning
    and the record has an `energia` event with `bateria: true`;
  - on 'AC Power' there is no warning, and `bateria` is false;
  - no `caffeinate` and no `pmset` (any system but macOS): the run goes on and
    the record says `acordado: false`, `bateria: null`.

No third-party deps beyond PyYAML — run with `python3 tests/test_cepa_run_keep_awake.py`.
"""

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import FAILURES, check, fake_claude, item, ledger_of, build_repo, run_until  # noqa: E402
from test_cepa_until_run_branch import WORKS, plan_of, status  # noqa: E402

WARNING = "the Mac is on battery"

BATTERY = """Now drawing from 'Battery Power'
 -InternalBattery-0 (id=1234)\t81%; discharging; 4:10 remaining present: true"""
AC = """Now drawing from 'AC Power'
 -InternalBattery-0 (id=1234)\t100%; charged; 0:00 remaining present: true"""


def fake_tools(binv, tmp, power):
    calls = Path(tmp) / "caffeinate-calls"
    caf = binv / "caffeinate"
    caf.write_text(f"#!{sys.executable}\n"
                   "import json, sys\n"
                   f"open({str(calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n")
    caf.chmod(0o755)
    pm = binv / "pmset"
    pm.write_text(f"#!{sys.executable}\n"
                  "import sys\n"
                  "assert sys.argv[1:] == ['-g', 'batt'], sys.argv\n"
                  f"print({power!r})\n")
    pm.chmod(0o755)
    return calls


def launch(tmp, power=None):
    root = build_repo(tmp, [item("a1")])
    binv = fake_claude(tmp, WORKS)
    calls = fake_tools(binv, tmp, power) if power else None
    extra = None
    if power is None:
        # A PATH with no caffeinate nor pmset: the fake claude, git and python.
        bare = Path(tmp) / "bare"
        bare.mkdir()
        for d in os.environ["PATH"].split(":"):
            if (Path(d) / "git").exists():
                (bare / "git").symlink_to(Path(d) / "git")
                break
        extra = {"PATH": f"{bare}:{Path(sys.executable).parent}"}
    p, claude_calls = run_until(root, binv, plan_of(root), ["--for", "2h"], extra_env=extra)
    return root, p, claude_calls, calls


def energy(root):
    return [e for e in ledger_of(root) if e["evento"] == "energia"]


def caffeinate_calls(calls):
    for _ in range(50):  # the fake runs detached from the supervisor
        if calls.exists() and calls.read_text().strip():
            break
        time.sleep(0.1)
    return [json.loads(l) for l in calls.read_text().splitlines()] if calls.exists() else []


def test_on_battery_keeps_awake_with_the_supervisor_pid_and_warns():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, claude_calls, calls = launch(tmp, BATTERY)
        start = [e for e in ledger_of(root) if e["evento"] == "run_start"][0]
        check("caffeinate -i -w <pid do supervisor>",
              caffeinate_calls(calls) == [["-i", "-w", str(start["pid"])]],
              f"{caffeinate_calls(calls)} pid={start['pid']}")
        check("a tela avisa que está na bateria", WARNING in p.stdout, p.stdout[:1500])
        ev = energy(root)
        check("o registro grava bateria: true",
              len(ev) == 1 and ev[0]["bateria"] is True and ev[0]["acordado"] is True, str(ev))
        check("o item roda mesmo assim",
              len(claude_calls) == 1 and status(root, "a1")["status"] == "done",
              p.stdout[-800:])


def test_on_ac_keeps_awake_without_warning():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, _, calls = launch(tmp, AC)
        check("na tomada também segura o Mac acordado", len(caffeinate_calls(calls)) == 1,
              str(caffeinate_calls(calls)))
        check("na tomada não há aviso", WARNING not in p.stdout, p.stdout[:1500])
        ev = energy(root)
        check("o registro grava bateria: false", len(ev) == 1 and ev[0]["bateria"] is False,
              str(ev))


def test_without_the_tools_the_run_goes_on():
    with tempfile.TemporaryDirectory() as tmp:
        root, p, claude_calls, _ = launch(tmp, None)
        ev = energy(root)
        check("sem caffeinate nem pmset: acordado false, bateria null",
              len(ev) == 1 and ev[0]["acordado"] is False and ev[0]["bateria"] is None,
              f"{ev} {p.stderr[-800:]}")
        check("sem as ferramentas o item roda",
              len(claude_calls) == 1 and status(root, "a1")["status"] == "done",
              p.stdout[-800:] + p.stderr[-800:])


def main():
    print("cepa-run — mantém o Mac acordado e avisa na bateria\n")
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(f"{name}:")
            fn()
    print()
    if FAILURES:
        print(f"✗ {len(FAILURES)} falha(s): {', '.join(FAILURES)}")
        return 1
    print("✓ tudo verde")
    return 0


if __name__ == "__main__":
    sys.exit(main())
