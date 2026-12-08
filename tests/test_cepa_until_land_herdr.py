#!/usr/bin/env python3
"""`cepa-run land --yes` reports its steps to the Herdr desktop app
(docs/spec/land-reporta-ao-herdr.md).

CS-1: in a terminal of the Herdr desktop app (a pseudo-terminal with
`HC_TERMINAL_ID`), the landing writes status `state=working` (OSC 7501) and the
titles (OSC 2) `<queue>: landing, merge`, `<queue>: landing, full build` and
`<queue>: landing, push`, in that order, each before the `[n/3]` line of its step;
in the cepa repo also `<queue>: landing, install`, after the push and before the
install. A landing started by the armed main run or by `cepa-run decide` keeps
their reporting and writes none of these.

Every case runs a real `cepa-until` night against a fake repo, then the landing
in a pty, and reads the bytes the command wrote to that terminal.
"""

import base64
import os
import re
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_cepa_until import (  # noqa: E402
    CEPA_UNTIL, FAILURES, check, item, build_repo)
from test_cepa_until_decide import on_tty  # noqa: E402
from test_cepa_until_land import night, with_origin  # noqa: E402
from test_cepa_until_land_install import (  # noqa: E402
    as_cepa_repo, night as cepa_night)

# One escape sequence of either kind, or one `[n/3]` step line, in the order the
# terminal received them. The step is not anchored to the line start: the title
# and the status of a step are written on the line its `[n/3]` then prints on.
EVENT = re.compile(r"\x1b\]7501;([^\x1b]*)\x1b\\|\x1b\]2;([^\x1b]*)\x1b\\"
                   r"|\[(\d)/3\] ")


def events(out):
    """The output as a list of ('status', payload), ('title', text), ('step', n)."""
    got = []
    for m in EVENT.finditer(out):
        if m.group(1) is not None:
            got.append(("status", m.group(1)))
        elif m.group(2) is not None:
            got.append(("title", m.group(2)))
        else:
            got.append(("step", m.group(3)))
    return got


def working(message):
    return ("status", "state=working:app=cepa-until:msg="
            + base64.b64encode(message.encode()).decode())


def land_on_hc_terminal(root, run_id):
    env = dict(os.environ)
    env.setdefault("CEPA_WORKTREE_HOME", str(root.parent / "worktrees"))
    env["HC_TERMINAL_ID"] = "t7"
    return on_tty([sys.executable, str(CEPA_UNTIL), "land", f"fila/{run_id}",
                   "--repo", str(root), "--yes"], str(root), env=env)


def before(seq, first, second):
    return first in seq and second in seq and seq.index(first) < seq.index(second)


def test_cs1_green_landing_names_each_step_before_its_line():
    with tempfile.TemporaryDirectory() as tmp:
        root = build_repo(tmp, [item("a1")])
        with_origin(root)
        run_id, _, _ = night(root)
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-1: o pouso sai 0", code == 0, out)
        ev = events(out)
        titles = [x for k, x in ev if k == "title"]
        check("CS-1: os títulos são merge, full build, push, nesta ordem",
              titles[:3] == ["fila: landing, merge", "fila: landing, full build",
                             "fila: landing, push"], str(titles))
        check("CS-1: fora do repo do cepa, sem título de install",
              "fila: landing, install" not in titles, str(titles))
        for step, n in (("merge", "1"), ("full build", "2"), ("push", "3")):
            message = f"fila: landing, {step}"
            check(f"CS-1: título `{message}` antes da linha [{n}/3]",
                  before(ev, ("title", message), ("step", n)), str(ev))
            check(f"CS-1: status working de `{message}` antes da linha [{n}/3]",
                  before(ev, working(message), ("step", n)), str(ev))
            if n != "1":
                prev = str(int(n) - 1)
                check(f"CS-1: título `{message}` depois da linha [{prev}/3]",
                      before(ev, ("step", prev), ("title", message)), str(ev))


def test_cs1_cepa_repo_also_names_the_install():
    with tempfile.TemporaryDirectory() as tmp:
        root = as_cepa_repo(build_repo(tmp, [item("a1")]))
        with_origin(root)
        run_id, _, _ = cepa_night(root)
        code, out = land_on_hc_terminal(root, run_id)
        check("CS-1: o pouso no repo do cepa sai 0", code == 0, out)
        ev = events(out)
        message = "fila: landing, install"
        check("CS-1: título `fila: landing, install` depois da linha [3/3]",
              before(ev, ("step", "3"), ("title", message)), str(ev))
        check("CS-1: com status working",
              before(ev, ("step", "3"), working(message)), str(ev))
        titles = [x for k, x in ev if k == "title"]
        check("CS-1: install é o quarto título",
              titles[:4] == ["fila: landing, merge", "fila: landing, full build",
                             "fila: landing, push", message], str(titles))


def test_cs1_landing_inside_the_run_or_decide_keeps_their_reporting():
    """A landing the armed main run (`--auto-land`) or `cepa-run decide` started
    writes none of the landing's titles: those two report on their own."""
    from test_cepa_until_land_steps import cepa_until_module
    mod = cepa_until_module()
    written = []
    mod._hc_write = written.append
    mod.land_step_report("fila", "merge")
    check("fora da run e do decide, escreve título e status", len(written) == 2,
          str(written))
    for flag in ("_herdr_armed", "_hc_asking"):
        written.clear()
        setattr(mod, flag, True)
        mod.land_step_report("fila", "merge")
        setattr(mod, flag, False)
        check(f"com {flag}, não escreve nada", written == [], str(written))


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
    if FAILURES:
        print(f"\n{len(FAILURES)} falha(s)")
        sys.exit(1)
    print(f"\nok: {len(tests)} testes")


if __name__ == "__main__":
    main()
