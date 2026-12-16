#!/usr/bin/env python3
"""`tests/run-all.sh --quick` and the session variables it removes.

Why (BACKLOG "Agentes fecham item sem rodar os testes do repo inteiro"): in an
unattended run, agents closed items without the repo-wide checks, and the
supervisor's full suite (62 to 87 min) went red afterwards. `--quick` runs the
files that carry the marker line `# repo-wide check` (the tests that read the
real repo as a whole: an edit anywhere can turn them red and each takes seconds)
plus the files matching the terms. And the runner removes from the environment
what an agent session adds (CEPA_RUN, CLAUDECODE, CLAUDE_SESSION_ID...), so the
agent's result equals the supervisor's, whose build has none of them.

Each case copies the runner into a scratch repo with fake `test_*.py` files.
Run with `python3 tests/test_run_all_quick.py`.
"""
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MARK = "# repo-wide" + " check"   # never a line start in THIS file

failures = 0


def check(name, cond, detail=""):
    global failures
    if cond:
        print(f"ok   {name}")
    else:
        failures += 1
        print(f"FAIL {name}")
        if detail:
            print(detail)


PASS = "import sys\nsys.exit(0)\n"


def scratch(files):
    """A repo with the runner and `files` ({name: body}) under tests/."""
    d = Path(tempfile.mkdtemp(prefix="runall-quick-"))
    (d / "tests").mkdir()
    for n in ("run-all.sh", "_run_with_timeout.py"):
        shutil.copy(ROOT / "tests" / n, d / "tests" / n)
    for n, body in files.items():
        (d / "tests" / n).write_text(body, encoding="utf-8")
    return d


def run(d, *args, env=None):
    e = {k: v for k, v in os.environ.items()
         if k not in ("COLUMNS", "LINES")}
    e.update(env or {})
    r = subprocess.run(["bash", str(d / "tests" / "run-all.sh"), *args],
                       cwd=d, env=e, capture_output=True, text=True)
    return r.returncode, r.stdout + r.stderr


def marked(body=PASS):
    return "#!/usr/bin/env python3\n" + MARK + "\n" + body


# ── selection ───────────────────────────────────────────────────────────────
d = scratch({"test_marked.py": marked(), "test_other.py": PASS,
             "test_third.py": PASS})
rc, out = run(d, "--quick")
check("--quick sem termos roda só o marcado", rc == 0
      and "tests/test_marked.py" in out and "test_other" not in out
      and "test_third" not in out and "arquivos rodados: 1 de" in out, out)

rc, out = run(d, "--quick", "third")
check("--quick com termo roda os marcados mais os que casam", rc == 0
      and "test_marked.py" in out and "test_third.py" in out
      and "test_other" not in out and "arquivos rodados: 2 de" in out, out)

rc, out = run(d, "--quick", "marked")
check("termo que casa um arquivo já marcado não o roda duas vezes", rc == 0
      and "arquivos rodados: 1 de" in out, out)

rc, out = run(d, "--quick", "nada-casa-isto")
check("termo que não casa nada é exit 2", rc == 2 and "nada-casa-isto" in out, out)

rc, out = run(d, "--quick", "third", "nada-casa-isto")
check("um termo sem arquivo entre termos válidos também é exit 2",
      rc == 2 and "nada-casa-isto" in out and "tests/test_third.py" not in out, out)

rc, out = run(d, "third")
check("sem --quick o filtro segue como era", rc == 0
      and "test_marked" not in out and "arquivos rodados: 1 de" in out, out)
shutil.rmtree(d)

# the marker is anchored at the line start
d = scratch({"test_indent.py": "#!/usr/bin/env python3\n    " + MARK + "\n" + PASS,
             "test_prose.py": "#!/usr/bin/env python3\nx = '" + MARK + "'\n" + PASS})
rc, out = run(d, "--quick")
check("marcador só vale no começo da linha", rc == 2, out)
check("...e sem arquivo marcado a mensagem diz o marcador", MARK in out, out)
shutil.rmtree(d)

# ── no marked file is an error, never green ─────────────────────────────────
d = scratch({"test_a.py": PASS})
rc, out = run(d, "--quick")
check("nenhum arquivo marcado é exit 2, não verde", rc == 2
      and "tudo verde" not in out, out)
rc, out = run(d, "--quick", "test_a")
check("...mesmo com um termo que casa", rc == 2 and "tudo verde" not in out, out)
shutil.rmtree(d)

# ── a red marked file fails the quick run ───────────────────────────────────
d = scratch({"test_red.py": marked("import sys\nprint('FAIL x')\nsys.exit(1)\n")})
rc, out = run(d, "--quick")
check("arquivo marcado vermelho derruba o --quick", rc == 1
      and "tests/test_red.py" in out, out)
shutil.rmtree(d)

# ── the session variables do not reach the tests ────────────────────────────
STRIPPED = ["CEPA_RUN", "CEPA_UNTIL_RUN", "CEPA_AUTONOMOUS_RUN_ID",
            "CLAUDE_AUTONOMOUS_RUN_ID", "CLAUDECODE", "CLAUDE_PROJECT_DIR",
            "CLAUDE_SESSION_ID", "CLAUDE_EFFORT", "CLAUDE_PID",
            "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
            "CLAUDE_CODE_CHILD_NOTES_DIR", "CLAUDE_CODE_ENTRYPOINT",
            "CLAUDE_CODE_EXECPATH", "CLAUDE_CODE_MESSAGING_SOCKET",
            "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_CODE_SESSION_ATTENDED",
            "CLAUDE_CODE_STARTER_READS_FOLDER_SETTINGS",
            "CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS"]
KEPT = ["CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CONFIG_DIR", "ANTHROPIC_API_KEY"]
probe = ("import os, sys\n"
         f"seen = [v for v in {STRIPPED!r} if v in os.environ]\n"
         f"lost = [v for v in {KEPT!r} if v not in os.environ]\n"
         "print('SEEN', seen, 'LOST', lost)\n"
         "sys.exit(1 if seen or lost else 0)\n")
env = {v: "x" for v in STRIPPED + KEPT}
d = scratch({"test_env.py": marked(probe)})
rc, out = run(d, env=env)
check("run-all tira as variáveis de sessão do agente", rc == 0, out)
rc, out = run(d, "--quick", env=env)
check("--quick também", rc == 0, out)
shutil.rmtree(d)

# ── the real test_state_deposits is marked, and the runner takes it ─────────
# test_state_deposits scans `common/` of the repo it sits in, so the scratch repo
# gets a copy of `common/` next to the real file: if the marker leaves the real
# file, or the runner stops selecting it, this goes red.
d = scratch({})
shutil.copytree(ROOT / "common", d / "common",
                ignore=shutil.ignore_patterns("__pycache__"))
shutil.copy(ROOT / "tests" / "test_state_deposits.py", d / "tests")
for helper in (ROOT / "tests").iterdir():     # sitecustomize, _isolated_telemetry...
    if helper.is_file() and not helper.name.startswith("test_") \
            and not (d / "tests" / helper.name).exists():
        shutil.copy(helper, d / "tests")
(d / "tests" / "test_unmarked.py").write_text(PASS, encoding="utf-8")
rc, out = run(d, "--quick")
check("o test_state_deposits real é selecionado pelo --quick e passa",
      rc == 0 and "tests/test_state_deposits.py" in out
      and "test_unmarked" not in out, out)
shutil.rmtree(d)

sys.exit(1 if failures else 0)
